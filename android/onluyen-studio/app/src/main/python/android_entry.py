"""Android Chaquopy entrypoint for OnLuyen Studio Server."""

from __future__ import annotations

import json
import os
import threading
import time
import traceback
from typing import Any

_LOCK = threading.Lock()
_RUNNING_STATE: dict[str, Any] = {
    "server": None,
    "ctx": None,
    "port": 0,
    "error": "",
    "stage": "init",
    "started": False,
}


def _append_boot_log(home_dir: str, line: str) -> None:
    try:
        log_dir = os.path.join(home_dir, "logs")
        os.makedirs(log_dir, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(os.path.join(log_dir, "android_boot.log"), "a", encoding="utf-8", errors="replace") as fh:
            fh.write(f"[{stamp}] {line}\n")
    except Exception:
        pass


def start_server(home_dir: str, preferred_port: int = 8765) -> dict[str, Any]:
    """Start OnLuyen Studio HTTP/SSE & Discord services idempotently on 127.0.0.1."""
    with _LOCK:
        if _RUNNING_STATE["started"] and _RUNNING_STATE["server"] is not None:
            return {
                "ok": True,
                "port": int(_RUNNING_STATE["port"]),
                "already_running": True,
                "stage": "ready",
            }

        os.environ["ONLUYEN_HOME"] = home_dir
        os.environ["ONLUYEN_NO_VENV"] = "1"
        os.environ["ONLUYEN_ANDROID"] = "1"
        os.environ.setdefault("ONLUYEN_LOCAL_AUTH_ONLY", "0")
        ota_root = os.path.join(home_dir, "ota")
        ota_current = os.path.join(ota_root, "current")
        os.environ["ONLUYEN_OTA_DIR"] = ota_current
        _RUNNING_STATE["stage"] = "certifi"
        _append_boot_log(home_dir, f"start_server home={home_dir} port={preferred_port}")

        import shutil
        import sys

        ota_active = os.path.isdir(os.path.join(ota_current, "onluyen"))
        if ota_active and ota_current not in sys.path:
            sys.path.insert(0, ota_current)
            _append_boot_log(home_dir, f"OTA active: sys.path[0]={ota_current}")

        try:
            import certifi

            ca_path = certifi.where()
            if ca_path:
                os.environ.setdefault("SSL_CERT_FILE", ca_path)
                os.environ.setdefault("REQUESTS_CA_BUNDLE", ca_path)
        except Exception as exc:
            _append_boot_log(home_dir, f"certifi skipped: {type(exc).__name__}: {exc}")

        try:
            _RUNNING_STATE["stage"] = "imports"
            try:
                from onluyen.app import build_app_context
                from onluyen.discord import SnapshotLoop, is_discord_disabled
                from onluyen.utils.logging_setup import log_event
                from onluyen.web.server import DashboardServer
            except Exception as ota_exc:
                if not ota_active:
                    raise
                _append_boot_log(home_dir, f"OTA import failed, rolling back: {type(ota_exc).__name__}: {ota_exc}")
                if ota_current in sys.path:
                    sys.path.remove(ota_current)
                for mod_name in [k for k in list(sys.modules) if k == "onluyen" or k.startswith("onluyen.")]:
                    sys.modules.pop(mod_name, None)
                bad_dir = os.path.join(ota_root, "bad_last")
                shutil.rmtree(bad_dir, ignore_errors=True)
                try:
                    os.replace(ota_current, bad_dir)
                except OSError:
                    shutil.rmtree(ota_current, ignore_errors=True)
                from onluyen.app import build_app_context
                from onluyen.discord import SnapshotLoop, is_discord_disabled
                from onluyen.utils.logging_setup import log_event
                from onluyen.web.server import DashboardServer

            _RUNNING_STATE["stage"] = "build_context"
            enable_discord = not is_discord_disabled()
            ctx = build_app_context(enable_discord=enable_discord)

            _RUNNING_STATE["stage"] = "bind_http"
            server: DashboardServer | None = None
            try:
                server = DashboardServer("127.0.0.1", int(preferred_port), ctx)
            except OSError:
                server = DashboardServer("127.0.0.1", 0, ctx)

            server.start(daemon=True)

            _RUNNING_STATE["stage"] = "discord"
            kv_loop = getattr(ctx, "_key_vault_sync_loop", None)
            if kv_loop is not None:
                kv_loop.start()
            if enable_discord:
                ctx.discord_sync.start()
                if ctx.discord_gateway is not None:
                    ctx.discord_gateway.start()
                snap_loop: SnapshotLoop | None = getattr(ctx, "_snapshot_loop", None)
                if snap_loop is not None:
                    snap_loop.start()

            log_event("SERVER", f"Android server listening on 127.0.0.1:{server.port}", paths=ctx.paths)
            _append_boot_log(home_dir, f"OK listening on 127.0.0.1:{server.port}")
            _RUNNING_STATE.update(
                {
                    "server": server,
                    "ctx": ctx,
                    "port": int(server.port),
                    "error": "",
                    "stage": "ready",
                    "started": True,
                }
            )
            return {"ok": True, "port": int(server.port), "stage": "ready"}
        except BaseException as exc:
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            stage = str(_RUNNING_STATE.get("stage") or "unknown")
            tb = traceback.format_exc(limit=10).strip()
            msg = f"[{stage}] {type(exc).__name__}: {exc}"
            if tb:
                msg = f"{msg}\n{tb[-1500:]}"
            _append_boot_log(home_dir, f"FAIL {msg}")
            _RUNNING_STATE["error"] = msg
            return {"ok": False, "port": 0, "stage": stage, "error": msg}


def start_server_json(home_dir: str, preferred_port: int = 8765) -> str:
    """JSON wrapper for Chaquopy Kotlin callers (avoids PyObject dict attribute lookup bug)."""
    return json.dumps(start_server(home_dir, preferred_port), ensure_ascii=False)


def get_server_port() -> int:
    return int(_RUNNING_STATE.get("port") or 0)


def get_last_error() -> str:
    return str(_RUNNING_STATE.get("error") or "")


def configure_android_env(home_dir: str, android_id: str = "", app_version_code: int = 0) -> str:
    """Expose stable Android device identifier and APK build versionCode to Python before startup."""
    clean_aid = "".join(ch for ch in str(android_id or "").strip() if ch.isalnum() or ch in ("_", "-"))
    if clean_aid:
        os.environ["ONLUYEN_ANDROID_ID"] = clean_aid
    if int(app_version_code or 0) > 0:
        os.environ["ONLUYEN_ANDROID_VERSION_CODE"] = str(int(app_version_code))
    _append_boot_log(
        home_dir,
        f"android_env has_aid={bool(clean_aid)} version_code={int(app_version_code or 0)}",
    )
    return json.dumps(
        {
            "ok": True,
            "has_android_id": bool(clean_aid),
            "version_code": int(app_version_code or 0),
        },
        ensure_ascii=False,
    )


def configure_webview_bridge(home_dir: str, bridge_url: str = "", bridge_token: str = "") -> str:
    """Expose embedded Android WebView bridge credentials so workers run without Termux."""
    clean_url = str(bridge_url or "").strip().rstrip("/")
    clean_tok = str(bridge_token or "").strip()
    if clean_url and clean_tok:
        os.environ["ONLUYEN_WEBVIEW_BRIDGE_URL"] = clean_url
        os.environ["ONLUYEN_WEBVIEW_BRIDGE_TOKEN"] = clean_tok
    _append_boot_log(home_dir, f"webview_bridge url={clean_url} has_token={bool(clean_tok)}")
    return json.dumps({"ok": bool(clean_url and clean_tok), "url": clean_url}, ensure_ascii=False)


def configure_x11_bridge(
    home_dir: str,
    display: str = ":0",
    installed: bool = True,
    termux_installed: bool = False,
    connected: bool = False,
    runtime_dir: str = "",
    xkb_root: str = "",
) -> str:
    """Expose Termux:X11 bridge environment variables to the embedded Python runtime."""
    os.environ["DISPLAY"] = display or ":0"
    os.environ["TERMUX_X11_INSTALLED"] = "1" if installed else "0"
    os.environ["TERMUX_X11_TERMUX"] = "1" if termux_installed else "0"
    os.environ["TERMUX_X11_CONNECTED"] = "1" if connected else "0"
    if runtime_dir:
        os.environ["TMPDIR"] = runtime_dir
        os.environ["XDG_RUNTIME_DIR"] = runtime_dir
    if xkb_root:
        os.environ["XKB_CONFIG_ROOT"] = xkb_root
    _append_boot_log(
        home_dir,
        f"x11_bridge display={os.environ['DISPLAY']} installed={installed} connected={connected} runtime={runtime_dir}",
    )
    return json.dumps(
        {
            "ok": True,
            "display": os.environ["DISPLAY"],
            "installed": bool(installed),
            "termux_installed": bool(termux_installed),
            "connected": bool(connected),
            "runtime_dir": runtime_dir,
        },
        ensure_ascii=False,
    )


def stop_server() -> None:
    with _LOCK:
        ctx = _RUNNING_STATE.get("ctx")
        server = _RUNNING_STATE.get("server")
        if ctx is not None:
            try:
                kv_loop = getattr(ctx, "_key_vault_sync_loop", None)
                if kv_loop is not None:
                    kv_loop.stop(timeout=1.5)
            except Exception:
                pass
            try:
                if ctx.discord_gateway is not None:
                    ctx.discord_gateway.stop(timeout=2.0)
            except Exception:
                pass
            try:
                if ctx.discord_sync is not None:
                    ctx.discord_sync.stop(timeout=1.5)
            except Exception:
                pass
        if server is not None:
            try:
                server.shutdown(timeout=3.0)
            except Exception:
                pass
        _RUNNING_STATE.update({"server": None, "ctx": None, "port": 0, "started": False})
        time.sleep(0.05)
