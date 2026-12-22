"""Application wiring, lifecycle startup/shutdown, CLI flags, and `--doctor` diagnostics."""

from __future__ import annotations

import argparse
import os
import signal
import sys
import threading
from typing import Any, Sequence

from onluyen import APP_VERSION
from onluyen.ai.whisper_local import is_local_whisper_supported
from onluyen.auth.db import check_db_integrity, init_and_migrate_auth_db, open_auth_db
from onluyen.auth.users import AuthService
from onluyen.config import ConfigStore
from onluyen.core.account_worker import AccountRegistry, ThreadSupervisor
from onluyen.core.browser import is_browser_automation_supported
from onluyen.discord import (
    ChannelMessenger,
    DiscordActionExecutor,
    DiscordAuthNotifier,
    DiscordCommandQueue,
    DiscordGatewayService,
    DiscordKeyVault,
    DiscordRestClient,
    DiscordStateStore,
    DiscordSyncWorker,
    SnapshotLoop,
    get_bot_token,
    is_discord_disabled,
)
from onluyen.update import UpdateManager, rollback_to_previous
from onluyen.utils.logging_setup import log_event, setup_logging
from onluyen.utils.net import local_ipv4_addresses
from onluyen.utils.paths import AppPaths, detect_platform, get_paths
from onluyen.web.security import is_web_hosted_mode
from onluyen.web.server import AppContext, DashboardServer


def build_app_context(
    paths: AppPaths | None = None,
    enable_discord: bool = True,
    update_manager: Any = None,
) -> AppContext:
    """Wire config, auth SQLite DB, registry, workers, Discord services, and SSE context."""
    resolved_paths = paths or get_paths()
    resolved_paths.ensure_dirs()
    setup_logging(paths=resolved_paths)

    config = ConfigStore(paths=resolved_paths)
    auth_service = AuthService(config=config, paths=resolved_paths)
    auth_service.ensure_initialized()

    from onluyen.auth.github_key_vault import GitHubKeyVault, KeyVaultSyncLoop, MultiKeyVault

    discord_state_store = DiscordStateStore(paths=resolved_paths)
    discord_client = DiscordRestClient(config=config)
    discord_messenger = ChannelMessenger(client=discord_client, state_store=discord_state_store)
    discord_key_vault = DiscordKeyVault(client=discord_client, messenger=discord_messenger)
    github_key_vault = GitHubKeyVault(config=config)
    multi_key_vault = MultiKeyVault(discord_vault=discord_key_vault, github_vault=github_key_vault)
    discord_auth_notifier = DiscordAuthNotifier(messenger=discord_messenger)
    auth_service.set_discord_notifier(discord_auth_notifier.notify)
    auth_service.set_key_vault(multi_key_vault)

    holder: dict[str, AppContext] = {}

    def _on_account_sync(account: Any, immediate: bool = False) -> None:
        ctx_ref = holder.get("ctx")
        if ctx_ref is not None:
            ctx_ref.notify_state_change()
            if ctx_ref.discord_sync is not None:
                ctx_ref.discord_sync.schedule(account, immediate=immediate)

    registry = AccountRegistry(config=config, on_sync=_on_account_sync)
    discord_sync = DiscordSyncWorker(registry=registry, messenger=discord_messenger, config=config)
    discord_queue = DiscordCommandQueue(paths=resolved_paths)

    def _noop_native(*_a: Any, **_k: Any) -> None:
        return None

    supervisor = ThreadSupervisor(
        registry=registry,
        notify_discord=discord_sync.notify,
        notify_native=_noop_native,
        schedule_sync=_on_account_sync,
    )
    discord_executor = DiscordActionExecutor(
        registry=registry,
        supervisor=supervisor,
        auth_service=auth_service,
        client=discord_client,
        messenger=discord_messenger,
        state_store=discord_state_store,
        sync_worker=discord_sync,
        command_queue=discord_queue,
    )
    discord_auth_notifier.set_key_menu_callback(discord_executor.upsert_tool_account_message)
    discord_gateway = (
        DiscordGatewayService(executor=discord_executor, key_vault=multi_key_vault)
        if enable_discord and not is_discord_disabled()
        else None
    )
    key_vault_sync_loop = KeyVaultSyncLoop(
        key_vault=multi_key_vault,
        auth_service=auth_service,
        interval_seconds=45.0,
        discord_client=discord_client,
        discord_gateway=discord_gateway,
    )
    snapshot_loop = SnapshotLoop(registry=registry, auth_service=auth_service, client=discord_client, config=config)
    updater = update_manager if update_manager is not None else UpdateManager(config=config, paths=resolved_paths, current_version=APP_VERSION)
    updater.confirm_boot_healthy()

    ctx = AppContext(
        paths=resolved_paths,
        config=config,
        auth_service=auth_service,
        registry=registry,
        supervisor=supervisor,
        version=APP_VERSION,
        discord_state_store=discord_state_store,
        discord_client=discord_client,
        discord_messenger=discord_messenger,
        discord_sync=discord_sync,
        discord_executor=discord_executor,
        discord_gateway=discord_gateway,
        update_manager=updater,
    )
    holder["ctx"] = ctx
    ctx._snapshot_loop = snapshot_loop  # type: ignore[attr-defined]
    ctx._key_vault_sync_loop = key_vault_sync_loop  # type: ignore[attr-defined]
    ctx._discord_auth_notifier = discord_auth_notifier  # type: ignore[attr-defined]
    ctx.discord_key_vault = multi_key_vault  # type: ignore[attr-defined]
    ctx.github_key_vault = github_key_vault  # type: ignore[attr-defined]
    return ctx


def run_doctor(paths: AppPaths | None = None) -> int:
    """Run local environment diagnostics (`--doctor`) and return 0 if core checks pass."""
    p = paths or get_paths()
    p.ensure_dirs()
    plat = detect_platform()
    py_ok = sys.version_info >= (3, 10)
    db_ok = False
    db_err = ""
    try:
        init_and_migrate_auth_db(p, backup=False)
        conn = open_auth_db(p)
        try:
            db_ok = check_db_integrity(conn)
        finally:
            conn.close()
    except Exception as exc:
        db_err = f"{type(exc).__name__}: {exc}"

    cfg = ConfigStore(paths=p)
    browser_ok, browser_msg, browser_exe = is_browser_automation_supported()
    whisper_ok, whisper_msg = is_local_whisper_supported()
    bot_tok_ok = bool(get_bot_token(cfg))

    lines = [
        f"OnLuyen Tool v{APP_VERSION} Diagnostics",
        f"- Python: {sys.version.split()[0]} ({'OK' if py_ok else 'ERROR: require >= 3.10'})",
        f"- Platform: os={plat.os_name} termux={plat.is_termux} display={plat.has_display}",
        f"- Data dir: {p.root}",
        f"- Auth SQLite integrity: {'OK' if db_ok else f'ERROR ({db_err})'}",
        f"- Config recovery needed: {'WARN (recovered from backup/defaults)' if cfg.corrupt_settings_recovered else 'OK'}",
        f"- Browser executable: {browser_exe or 'NOT FOUND'} ({'OK' if browser_ok else browser_msg})",
        f"- Discord Bot Token: {'CONFIGURED' if bot_tok_ok else 'NOT SET (optional)'}",
        f"- Local Whisper STT: {'SUPPORTED' if whisper_ok else 'DISABLED'} ({whisper_msg})",
    ]
    print("\n".join(lines))
    return 0 if (py_ok and db_ok) else 1


def _resolve_bind(args: argparse.Namespace, config: ConfigStore) -> tuple[str, int, str]:
    plat = detect_platform()
    web_hosted = is_web_hosted_mode()
    lan_enabled = bool(config.get("lan_access_enabled") and config.get_secret("lan_access_pin"))
    default_host = "0.0.0.0" if (web_hosted or plat.is_termux or lan_enabled) else "127.0.0.1"
    host = args.host or os.environ.get("HOST") or default_host
    port = int(args.port if args.port is not None else (os.environ.get("PORT") or 8765))
    label = "TERMUX MODE" if plat.is_termux else ("WEB HOST MODE" if web_hosted else "LOCAL MODE")
    return host, port, label


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="onluyen", description="OnLuyen Studio Pro Control Server")
    parser.add_argument("--host", default=None, help="Bind address (default auto: 127.0.0.1 local, 0.0.0.0 LAN/Termux)")
    parser.add_argument("--port", type=int, default=None, help="TCP port to listen on (default 8765)")
    parser.add_argument("--no-discord", action="store_true", help="Disable Discord gateway & snapshot loops")
    parser.add_argument("--doctor", action="store_true", help="Print environment diagnostics and exit")
    parser.add_argument("--rollback", action="store_true", help="Restore previous version backup from releases/ and exit")
    parser.add_argument("--check-update", action="store_true", help="Check remote manifest for updates and exit")
    parser.add_argument("--self-test", action="store_true", help="Run internal health and DB/scoring self-test and exit")
    parser.add_argument("--parse-test", action="store_true", help="Run answer parsing self-test and exit")
    parser.add_argument("--version", action="store_true", help="Print version and exit")
    return parser.parse_args(list(argv) if argv is not None else None)


def _run_parse_test() -> int:
    from onluyen.ai.filters import parse_tf
    from onluyen.core.scoring import score_question_entry

    tf = parse_tf("a: Đúng\nb: Sai\nc: True\nd: False")
    sc = score_question_entry({"kind": "truefalse", "tf_correct_items": 3, "verified": True})
    assert tf == {"a": "Đúng", "b": "Sai", "c": "Đúng", "d": "Sai"}
    assert sc.get("points") == 0.5
    print(f"[PARSE-TEST] OK v{APP_VERSION}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if args.version:
        print(f"OnLuyen Studio v{APP_VERSION}")
        return 0
    if args.doctor or args.self_test:
        rc = run_doctor()
        if args.self_test and rc == 0:
            return _run_parse_test()
        return rc
    if args.parse_test:
        return _run_parse_test()
    if args.rollback:
        ok, msg = rollback_to_previous(reason="cli_rollback", paths=get_paths())
        print(msg)
        return 0 if ok else 1
    if args.check_update:
        p = get_paths()
        res = UpdateManager(paths=p, current_version=APP_VERSION).check_for_update()
        print(res.get("message") or res)
        return 0 if res.get("ok") else 1

    enable_discord = not args.no_discord and not is_discord_disabled()
    ctx = build_app_context(enable_discord=enable_discord)
    bind_host, bind_port, mode_label = _resolve_bind(args, ctx.config)
    server = DashboardServer(bind_host, bind_port, ctx)

    print(f"[BOOT] Dashboard tool v{APP_VERSION} ({mode_label}): http://127.0.0.1:{server.port}/", flush=True)
    print(f"[BOOT] Data dir: {ctx.paths.root}", flush=True)
    for ip in local_ipv4_addresses():
        print(f"  http://{ip}:{server.port}/", flush=True)

    key_vault_sync_loop: Any = getattr(ctx, "_key_vault_sync_loop", None)
    if key_vault_sync_loop is not None:
        key_vault_sync_loop.start()
    snapshot_loop: SnapshotLoop = getattr(ctx, "_snapshot_loop")
    if enable_discord:
        ctx.discord_sync.start()
        if ctx.discord_gateway is not None:
            ctx.discord_gateway.start()
        snapshot_loop.start()

    stop_requested = threading.Event()

    def _on_signal(*_a: Any) -> None:
        stop_requested.set()
        threading.Thread(target=server.shutdown, name="signal-shutdown", daemon=True).start()

    for sig_name in ("SIGTERM", "SIGINT"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _on_signal)
            except (ValueError, OSError):
                pass

    log_event("SERVER", f"Listening on {bind_host}:{server.port} ({mode_label})", paths=ctx.paths)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        log_event("SERVER", "Shutting down OnLuyen Studio", paths=ctx.paths)
        if key_vault_sync_loop is not None:
            key_vault_sync_loop.stop(timeout=2.0)
        if ctx.discord_gateway is not None:
            ctx.discord_gateway.stop(timeout=3.0)
        if ctx.discord_sync is not None:
            ctx.discord_sync.stop(timeout=2.0)
        snapshot_loop.stop(timeout=2.0)
        ctx.supervisor.shutdown_all(close_browser=False, timeout=10.0)
        server.shutdown(timeout=3.0)
    return 0
