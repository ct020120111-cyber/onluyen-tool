"""Discord API routes, public isolated `/a/<token>` endpoints, and desktop widget routes."""

from __future__ import annotations

import hmac
import io
import secrets
import threading
import time
import zipfile
from pathlib import Path
from typing import Any

from onluyen.ai.filters import clean
from onluyen.auth.passwords import verify_password
from onluyen.auth.users import DEFAULT_ADMIN_USERNAME
from onluyen.core.submit import end_account_for_submit, submit_now
from onluyen.discord.channels import auto_map_guild_channels, listen_channels
from onluyen.discord.components import format_qa_for_discord
from onluyen.web.security import (
    host_is_external,
    is_remote_client,
    require_admin,
    require_auth_user,
    tailscale_dns_name,
)

_PUBLIC_TOKEN_LOCK = threading.RLock()
_PUBLIC_ACTION_LAST: dict[str, float] = {}


def account_public_token(ctx: Any, number: int) -> str:
    """Return or mint a persistent URL-safe public token for an account slot."""
    key = str(int(number))
    with _PUBLIC_TOKEN_LOCK:
        tokens = dict(ctx.config.get("public_tokens") or {})
        token = str(tokens.get(key) or "")
        if len(token) < 20:
            token = secrets.token_urlsafe(24)
            tokens[key] = token
            ctx.config.update({"public_tokens": tokens})
        return token


def account_by_public_token(ctx: Any, token: str) -> Any:
    """Look up an AccountSession by constant-time comparison against stored public tokens."""
    tok = str(token or "").strip()
    if len(tok) < 16:
        return None
    tokens = ctx.config.get("public_tokens") or {}
    for key, val in tokens.items():
        if isinstance(val, str) and hmac.compare_digest(val, tok):
            try:
                return ctx.registry.get(int(key))
            except (TypeError, ValueError):
                return None
    return None


def _public_account_state(account: Any) -> dict[str, Any]:
    snap = account.snapshot()
    qmap = snap.get("question_map") or {}
    total = int(snap.get("total_questions") or 0)
    done = int(snap.get("completed_questions") or 0)
    remaining = max(0, total - done) if total else int(qmap.get("remaining") or 0)
    return {
        "ok": True,
        "id": account.number,
        "name": clean(snap.get("display_name") or "") or f"Tài khoản #{account.number}",
        "state": snap.get("state") or "stopped",
        "completed": done,
        "total": total,
        "remaining": remaining,
        "current": snap.get("current_question") or "",
        "section": snap.get("current_section") or "",
        "map": {
            "total": int(qmap.get("total") or 0),
            "done": int(qmap.get("done") or 0),
            "remaining": int(qmap.get("remaining") or 0),
            "current": int(qmap.get("current") or 0),
            "items": list(qmap.get("items") or [])[:150],
        },
        "logs": list(snap.get("logs") or [])[-20:],
        "updated": time.strftime("%H:%M:%S"),
    }


def _public_account_action(ctx: Any, token: str, action: str) -> tuple[int, dict[str, Any]]:
    account = account_by_public_token(ctx, token)
    if account is None:
        return 404, {"ok": False, "message": "Link không hợp lệ hoặc đã bị thu hồi."}
    act = str(action or "").strip().lower()
    allowed = {"qa", "end", "submit", "confirm", "start", "stop", "restart"}
    if act not in allowed:
        return 400, {"ok": False, "message": "Thao tác không hợp lệ."}
    if act == "qa":
        return 200, {"ok": True, "qa": format_qa_for_discord(account), "message": "Đã tải Hỏi & Đáp."}
    with _PUBLIC_TOKEN_LOCK:
        now = time.monotonic()
        if now - _PUBLIC_ACTION_LAST.get(token, 0.0) < 2.0:
            return 429, {"ok": False, "message": "Chờ 2 giây trước khi bấm lại."}
        _PUBLIC_ACTION_LAST[token] = now

    if act == "confirm" and ctx.discord_executor is not None:
        ok, msg, _ = ctx.discord_executor.confirm_request(account_id=account.number, confirmed_by="Web/Public Link")
        return (200 if ok else 409), {"ok": ok, "message": msg}
    if act == "end":
        notify = ctx.discord_sync.notify if ctx.discord_sync else (lambda *_a, **_k: None)
        ok, reason = end_account_for_submit(account, notify_discord=notify, paths=ctx.paths)
        return (200 if ok else 409), {"ok": ok, "message": f"Đã mở KẾT THÚC: {reason}" if ok else reason}
    if act == "submit":
        notify = ctx.discord_sync.notify if ctx.discord_sync else (lambda *_a, **_k: None)
        ok, reason = submit_now(account, notify_discord=notify, paths=ctx.paths)
        return (200 if ok else 409), {"ok": ok, "message": "Đã xác minh nộp bài." if ok else reason}

    creds = (ctx.config.get("account_credentials") or {}).get(str(account.number)) or {}
    payload = {
        "id": account.number,
        "username": creds.get("username") or "",
        "password": creds.get("password") or "",
        "display_name": clean(account.display_name or ""),
        "ai_mode": ctx.config.get("ai_mode") or "web",
        "provider": ctx.config.get("provider") or "gemini",
        "submit_mode": ctx.config.get("submit_mode") or "manual",
    }
    if act == "stop":
        ok = ctx.supervisor.stop_account(account)
        return 200, {"ok": ok, "message": "Đã dừng." if ok else "Đang dừng."}
    if act == "restart":
        ok, msg = ctx.supervisor.restart_account(account, payload)
        return (200 if ok else 409), {"ok": ok, "message": msg}
    ok, msg = ctx.supervisor.start_account(account, payload)
    return (200 if ok else 409), {"ok": ok, "message": msg}


def _ensure_widget_pairing_key(config: Any) -> str:
    key = str(config.get_secret("widget_pairing_key") or "").strip()
    if not key:
        key = "olw_" + secrets.token_urlsafe(24)
        config.set_secret("widget_pairing_key", key)
    return key


def _is_valid_widget_request(handler: Any, ctx: Any) -> bool:
    """Strictly allow loopback callers with valid pairing key (or transition legacy key)."""
    if is_remote_client(handler) or host_is_external(handler):
        return False
    supplied = str(handler.headers.get("X-Widget-Key") or "").strip()
    if not supplied:
        return False
    pair_key = _ensure_widget_pairing_key(ctx.config)
    if hmac.compare_digest(supplied, pair_key):
        return True
    if bool(ctx.config.get("widget_allow_legacy_key", True)) and hmac.compare_digest(supplied, "onluyen-widget"):
        return True
    return False


def _widget_download_zip_bytes() -> bytes:
    ext_dir = Path(__file__).resolve().parents[2] / "extensions" / "widget"
    if not ext_dir.is_dir():
        ext_dir = Path(__file__).resolve().parents[2] / "extension"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        if ext_dir.is_dir():
            for item in sorted(ext_dir.rglob("*")):
                if not item.is_file():
                    continue
                rel = item.relative_to(ext_dir).as_posix()
                zi = zipfile.ZipInfo("extension/" + rel, date_time=(2026, 12, 16, 0, 0, 0))
                zi.compress_type = zipfile.ZIP_DEFLATED
                zf.writestr(zi, item.read_bytes())
    return buf.getvalue()


def _widget_state(ctx: Any) -> dict[str, Any]:
    accounts = []
    for a in ctx.registry.list_accounts():
        snap = a.snapshot()
        qmap = snap.get("question_map") or {}
        total = int(snap.get("total_questions") or 0)
        done = int(snap.get("completed_questions") or 0)
        state = str(snap.get("state") or "stopped")
        accounts.append(
            {
                "id": a.number,
                "name": clean(snap.get("display_name") or "") or f"Tài khoản #{a.number}",
                "state": state,
                "completed": done,
                "total": total,
                "percent": round(done * 100.0 / total, 1) if total else 0,
                "can_submit": state in ("ready_to_submit", "submission_unconfirmed"),
                "remaining": int(qmap.get("remaining") or 0),
                "current": snap.get("current_question") or "",
                "section": snap.get("current_section") or "",
                "score": snap.get("score") or {},
            }
        )
    return {"ok": True, "accounts": accounts, "updated": time.strftime("%H:%M:%S")}


def handle_discord_or_public_get(handler: Any, ctx: Any, path_only: str, qs: dict[str, list[str]]) -> bool:
    if path_only.startswith("/api/a/") and path_only.endswith("/state"):
        parts = path_only.split("/")
        tok = parts[3] if len(parts) > 3 else ""
        acc = account_by_public_token(ctx, tok)
        if acc is None:
            handler._json(404, {"ok": False, "message": "Link không hợp lệ hoặc đã bị thu hồi."})
        else:
            handler._json(200, _public_account_state(acc))
        return True

    if host_is_external(handler):
        return False

    if path_only == "/api/widget/state":
        if not _is_valid_widget_request(handler, ctx):
            handler._json(403, {"ok": False, "message": "Widget key invalid or non-local caller."})
            return True
        ctx.last_widget_seen_at = time.time()
        handler._json(200, _widget_state(ctx))
        return True

    if path_only == "/api/widget/status":
        user = require_auth_user(handler, ctx.auth_service, handler._json, qs=qs)
        if not user:
            return True
        is_adm = bool(user.get("is_admin"))
        handler._json(
            200,
            {
                "ok": True,
                "pairing_key": _ensure_widget_pairing_key(ctx.config) if is_adm else "",
                "allow_legacy_key": bool(ctx.config.get("widget_allow_legacy_key", True)),
                "connected": bool(ctx.last_widget_seen_at and (time.time() - ctx.last_widget_seen_at) < 20.0),
                "last_seen_at": float(ctx.last_widget_seen_at or 0.0),
            },
        )
        return True

    if path_only == "/api/widget/download-zip":
        raw_zip = _widget_download_zip_bytes()
        handler._send(
            200,
            raw_zip,
            "application/zip",
            extra_headers=[
                ("Content-Disposition", 'attachment; filename="OnLuyen-Studio-Widget-1.1.0.zip"'),
                ("Cache-Control", "no-store"),
            ],
        )
        return True

    if path_only == "/api/public-link":
        if not require_admin(handler, ctx.auth_service, handler._json, qs=qs, message="Chỉ admin mới tạo được link công khai."):
            return True
        try:
            num = int((qs.get("id") or ["0"])[0])
        except (TypeError, ValueError):
            num = 0
        if ctx.registry.get(num) is None:
            handler._json(400, {"ok": False, "message": "Tài khoản không hợp lệ."})
            return True
        tok = account_public_token(ctx, num)
        base = str(ctx.config.get("dashboard_public_url") or "").strip().rstrip("/")
        if not base:
            host = str(handler.headers.get("X-Forwarded-Host") or handler.headers.get("Host") or "").split(",")[0].strip()
            if host.split(":")[0].lower() in ("127.0.0.1", "localhost", "::1", ""):
                t_name = tailscale_dns_name()
                base = f"https://{t_name}" if t_name else ""
            if not base and host:
                proto = str(handler.headers.get("X-Forwarded-Proto") or "http").split(",")[0].strip() or "http"
                base = f"{proto}://{host}"
        handler._json(
            200,
            {
                "ok": True,
                "path": "/a/" + tok,
                "url": (base + "/a/" + tok) if base else ("/a/" + tok),
                "note": "Nếu URL là 127.0.0.1, hãy đặt dashboard_public_url hoặc mở từ link Tailscale.",
            },
        )
        return True

    if path_only == "/api/discord/state":
        if not require_admin(handler, ctx.auth_service, handler._json, qs=qs, message="Chỉ tài khoản admin mới được xem mục Discord Webhook."):
            return True
        st = ctx.discord_state_store.load() if ctx.discord_state_store else {"requests": []}
        snaps = [a.snapshot() for a in ctx.registry.list_accounts()]
        done_accounts = [s for s in snaps if s.get("state") in ("ready_to_end", "ready_to_submit", "finished", "submitted")]
        reqs = list(st.get("requests") or [])
        lambai_reqs = [r for r in reqs if r.get("type") == "do_homework"]
        bot_status = (
            ctx.discord_gateway.status_snapshot()
            if getattr(ctx, "discord_gateway", None) is not None and hasattr(ctx.discord_gateway, "status_snapshot")
            else {"state": "idle"}
        )
        handler._json(
            200,
            {
                "ok": True,
                "done_accounts": done_accounts,
                "lambai_requests": lambai_reqs,
                "requests": reqs,
                "admin_mention": str(ctx.config.get("discord_admin_mention") or "@rukya_ria"),
                "bot_status": bot_status,
            },
        )
        return True

    return False


def handle_discord_or_public_post(handler: Any, ctx: Any, path_only: str, payload: dict[str, Any]) -> bool:
    if path_only.startswith("/api/a/") and path_only.endswith("/action"):
        parts = path_only.split("/")
        tok = parts[3] if len(parts) > 3 else ""
        code, res = _public_account_action(ctx, tok, str(payload.get("action") or ""))
        handler._json(code, res)
        return True

    if host_is_external(handler):
        return False

    if path_only == "/api/widget/submit":
        if not _is_valid_widget_request(handler, ctx):
            handler._json(403, {"ok": False, "message": "Widget key invalid or non-local caller."})
            return True
        ctx.last_widget_seen_at = time.time()
        try:
            aid = int(payload.get("id") or 0)
        except (TypeError, ValueError):
            aid = 0
        acc = ctx.registry.get(aid)
        if acc is None:
            handler._json(400, {"ok": False, "message": "Tài khoản không hợp lệ."})
            return True
        if acc.state not in ("ready_to_submit", "submission_unconfirmed", "ready_to_end"):
            handler._json(409, {"ok": False, "message": "Tài khoản chưa sẵn sàng để nộp."})
            return True
        notify = ctx.discord_sync.notify if ctx.discord_sync else (lambda *_a, **_k: None)
        threading.Thread(target=submit_now, args=(acc,), kwargs={"notify_discord": notify, "paths": ctx.paths}, daemon=True).start()
        handler._json(202, {"ok": True, "message": "Đang nộp bài..."})
        return True

    if path_only == "/api/widget/rotate-key":
        if not require_admin(handler, ctx.auth_service, handler._json, payload=payload):
            return True
        new_key = "olw_" + secrets.token_urlsafe(24)
        ctx.config.set_secret("widget_pairing_key", new_key)
        handler._json(200, {"ok": True, "pairing_key": new_key})
        return True

    if path_only == "/api/widget/config":
        if not require_admin(handler, ctx.auth_service, handler._json, payload=payload):
            return True
        allow = bool(payload.get("allow_legacy_key", True))
        ctx.config.update({"widget_allow_legacy_key": allow})
        handler._json(200, {"ok": True, "allow_legacy_key": allow})
        return True

    if path_only in ("/api/discord/create-key-action", "/api/discord/approve-device-action"):
        db = ctx.auth_service.load_auth()
        adm = db["users"].get(DEFAULT_ADMIN_USERNAME.casefold())
        if not adm or not verify_password(str(payload.get("admin_password") or ""), adm.get("password_hash")):
            handler._json(403, {"ok": False, "message": "Mật khẩu admin không chính xác."})
            return True
        if path_only == "/api/discord/create-key-action":
            ok, msg, entry = ctx.auth_service.create_key_for_request(
                str(payload.get("req_id") or ""), payload.get("hours", 24), str(payload.get("username") or "")
            )
        else:
            ok, msg, entry = ctx.auth_service.approve_device_change(req_id=str(payload.get("req_id") or ""), approved_by="admin (Discord)")
        handler._json(200 if ok else 400, {"ok": ok, "message": msg, "entry": entry})
        return True

    if path_only == "/api/discord/ping-submit":
        try:
            aid = int(payload.get("account_id") or 0)
        except (TypeError, ValueError):
            aid = 0
        if ctx.discord_executor is None:
            handler._json(503, {"ok": False, "message": "Discord module chưa sẵn sàng."})
            return True
        ok, msg, entry = ctx.discord_executor.handle_ping_submit(
            aid, str(payload.get("pinged_by") or "Web"), str(payload.get("source") or "web")
        )
        handler._json(200 if ok else 400, {"ok": ok, "message": msg, "entry": entry})
        return True

    admin_paths = (
        "/api/admin/send-excel",
        "/api/discord-standardize",
        "/api/discord-automap",
        "/api/discord/lambai",
        "/api/discord/confirm",
        "/api/discord/sync-keys",
        "/api/discord/sync-bot-config",
        "/api/discord/reconnect",
        "/api/discord-test",
    )
    if path_only not in admin_paths:
        return False

    if not require_admin(handler, ctx.auth_service, handler._json, payload=payload):
        return True

    if path_only == "/api/admin/send-excel":
        if ctx.discord_executor is None:
            handler._json(400, {"ok": False, "message": "Discord Bot chưa khởi tạo."})
            return True
        ok, info = ctx.discord_executor._send_excel_snapshot()
        handler._json(200 if ok else 400, {"ok": ok, "message": info})
        return True

    if path_only == "/api/discord-standardize":
        cids = list(dict.fromkeys(listen_channels(ctx.config)))
        if not cids or not ctx.discord_messenger:
            handler._json(400, {"ok": False, "message": "Chưa cấu hình kênh Discord Bot nào."})
            return True
        reports = [ctx.discord_messenger.standardize_channel(cid)[1] for cid in cids]
        handler._json(200, {"ok": True, "message": " | ".join(reports)})
        return True

    if path_only == "/api/discord-automap":
        if not ctx.discord_client:
            handler._json(400, {"ok": False, "message": "Discord client chưa sẵn sàng."})
            return True
        ok, msg, cfg_m = auto_map_guild_channels(ctx.discord_client, ctx.config, force=bool(payload.get("force", True)))
        handler._json(200 if ok else 400, {"ok": ok, "message": msg, "discord_channels": cfg_m})
        return True

    if path_only == "/api/discord/lambai":
        if not ctx.discord_executor:
            handler._json(503, {"ok": False, "message": "Discord module chưa sẵn sàng."})
            return True
        ok, msg, entries = ctx.discord_executor.handle_lambai(
            str(payload.get("command") or payload.get("query") or ""),
            str(payload.get("requested_by") or "Admin Web"),
            str(payload.get("source") or "web"),
        )
        handler._json(200 if ok else 400, {"ok": ok, "message": msg, "entries": entries})
        return True

    if path_only == "/api/discord/confirm":
        if not ctx.discord_executor:
            handler._json(503, {"ok": False, "message": "Discord module chưa sẵn sàng."})
            return True
        ok, msg, updated = ctx.discord_executor.confirm_request(
            request_id=payload.get("request_id"),
            account_id=payload.get("account_id"),
            confirmed_by=str(payload.get("confirmed_by") or "@rukya_ria"),
        )
        handler._json(200 if ok else 400, {"ok": ok, "message": msg, "updated": updated})
        return True

    if path_only == "/api/discord/sync-bot-config":
        import re as _re
        from onluyen.auth.github_key_vault import apply_bot_config_to_local
        from onluyen.discord.channels import CHANNEL_CATEGORIES, normalize_bot_token

        gh = getattr(ctx, "github_key_vault", None)
        if gh is None:
            handler._json(503, {"ok": False, "message": "Kho đồng bộ GitHub chưa sẵn sàng."})
            return True

        mode = str(payload.get("mode") or "push").strip().lower()
        gw = getattr(ctx, "discord_gateway", None)
        if mode == "pull":
            ok_p, rem_cfg, p_msg = gh.pull_bot_config()
            if not ok_p:
                handler._json(400, {"ok": False, "message": p_msg})
                return True
            if not rem_cfg:
                handler._json(200, {"ok": True, "applied": False, "message": "Chưa có cấu hình Bot trên kho riêng tư."})
                return True
            applied = apply_bot_config_to_local(
                ctx.config, rem_cfg, discord_client=ctx.discord_client, discord_gateway=gw, force=True
            )
            st = gw.status_snapshot() if gw is not None and hasattr(gw, "status_snapshot") else {}
            handler._json(200, {"ok": True, "applied": applied, "message": "Đã kéo cấu hình Bot Discord mới nhất từ kho riêng tư!", "bot_status": st})
            return True

        raw_bt = payload.get("discord_bot_token")
        changes: dict[str, Any] = {}
        token_changed = False
        if raw_bt is not None and str(raw_bt).strip():
            bt = normalize_bot_token(raw_bt)
            if len(bt) > 200 or "\n" in bt or "\r" in bt or bt.count(".") != 2:
                handler._json(400, {"ok": False, "message": "Discord Bot Token không đúng định dạng (gồm 3 phần ngăn cách bởi dấu '.')."})
                return True
            changes["discord_bot_token"] = bt
            token_changed = True
        if "discord_channel_id" in payload:
            cid = str(payload.get("discord_channel_id") or "").strip()
            if cid and not _re.fullmatch(r"\d{15,25}", cid):
                handler._json(400, {"ok": False, "message": "Discord Channel ID không hợp lệ."})
                return True
            changes["discord_channel_id"] = cid
        if isinstance(payload.get("discord_channels"), dict):
            cur_dc = dict(ctx.config.get("discord_channels") or {})
            for k_cat in CHANNEL_CATEGORIES:
                if k_cat in payload["discord_channels"]:
                    v_cid = str(payload["discord_channels"].get(k_cat) or "").strip()
                    if v_cid and not _re.fullmatch(r"\d{15,25}", v_cid):
                        handler._json(400, {"ok": False, "message": f"Channel ID mục {k_cat} không hợp lệ."})
                        return True
                    cur_dc[k_cat] = v_cid
            changes["discord_channels"] = cur_dc
        if "discord_admin_mention" in payload:
            changes["discord_admin_mention"] = (str(payload.get("discord_admin_mention") or "").strip() or "@rukya_ria")[:80]
        if "discord_notify_enabled" in payload:
            changes["discord_notify_enabled"] = bool(payload["discord_notify_enabled"])
        if "github_vault_admin_secret" in payload and str(payload.get("github_vault_admin_secret") or "").strip():
            changes["github_key_vault_admin_secret"] = str(payload["github_vault_admin_secret"]).strip()
        if "github_vault_proxy_url" in payload and str(payload.get("github_vault_proxy_url") or "").strip():
            changes["github_key_vault_proxy_url"] = str(payload["github_vault_proxy_url"]).strip().rstrip("/")

        now_ts = time.time()
        changes["discord_bot_config_updated_at"] = now_ts
        ctx.config.update(changes)
        if token_changed:
            if getattr(ctx, "discord_client", None) is not None and hasattr(ctx.discord_client, "clear_token_cache"):
                ctx.discord_client.clear_token_cache()
            if gw is not None and hasattr(gw, "request_reconnect"):
                gw.request_reconnect()

        active_tok = normalize_bot_token(ctx.config.get_secret("discord_bot_token") or "")
        ok_push, push_msg = gh.push_bot_config(
            {
                "updated_at": now_ts,
                "updated_by": "admin",
                "bot_token": active_tok if active_tok.count(".") == 2 else "",
                "channel_id": str(ctx.config.get("discord_channel_id") or ""),
                "channels": dict(ctx.config.get("discord_channels") or {}),
                "admin_mention": str(ctx.config.get("discord_admin_mention") or "@rukya_ria"),
                "notify_enabled": bool(ctx.config.get("discord_notify_enabled", True)),
            }
        )
        st = gw.status_snapshot() if gw is not None and hasattr(gw, "status_snapshot") else {}
        handler._json(200 if ok_push else 400, {"ok": ok_push, "message": push_msg, "bot_status": st})
        return True

    if path_only == "/api/discord/sync-keys":
        kv = getattr(ctx, "discord_key_vault", None)
        if kv is None:
            handler._json(503, {"ok": False, "message": "Kho key Discord chưa sẵn sàng."})
            return True
        ok, applied, msg = kv.sync_into_auth_service(
            ctx.auth_service,
            push_all_local=bool(payload.get("push_all", True)),
        )
        handler._json(200 if ok else 400, {"ok": ok, "applied": applied, "message": msg})
        return True

    if path_only == "/api/discord/reconnect":
        if getattr(ctx, "discord_client", None) is not None and hasattr(ctx.discord_client, "clear_token_cache"):
            ctx.discord_client.clear_token_cache()
        gw = getattr(ctx, "discord_gateway", None)
        if gw is None or not hasattr(gw, "request_reconnect"):
            handler._json(400, {"ok": False, "message": "Discord Gateway chưa khởi tạo."})
            return True
        gw.request_reconnect()
        handler._json(200, {"ok": True, "message": "Đang kết nối lại Bot Discord…", "bot_status": gw.status_snapshot()})
        return True

    if path_only == "/api/discord-test":
        if not ctx.discord_executor:
            handler._json(400, {"ok": False, "message": "Discord Bot chưa sẵn sàng."})
            return True
        ok, msg = ctx.discord_executor._send_test_message()
        gw = getattr(ctx, "discord_gateway", None)
        if ok and gw is not None and hasattr(gw, "status_snapshot") and gw.status_snapshot().get("state") != "connected":
            gw.request_reconnect()
        st = gw.status_snapshot() if gw is not None and hasattr(gw, "status_snapshot") else {}
        handler._json(200 if ok else 400, {"ok": ok, "message": msg, "bot_status": st})
        return True

    return False
