"""REST JSON endpoints for health, auth, licenses, accounts, settings, and updates."""

from __future__ import annotations

import hmac
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from onluyen.ai.filters import clean
from onluyen.auth.device import get_device_info
from onluyen.auth.google_oauth import (
    DEFAULT_REDIRECT_URI,
    build_google_authorize_url,
    consume_ext_ticket,
    create_oauth_state,
)
from onluyen.auth.licenses import user_license_status
from onluyen.auth.users import DEFAULT_ADMIN_USERNAME
from onluyen.config import SESSION_TTL_SECONDS, ConfigStore
from onluyen.core.account_worker import (
    clear_account_hold,
    clear_question_history_file,
    set_account_hold,
    start_screen_recording,
    stop_screen_recording,
)
from onluyen.core.browser import is_browser_automation_supported
from onluyen.core.question_map import extract_options_block, extract_options_from_state
from onluyen.core.submit import end_account_for_submit, submit_account, submit_now
from onluyen.discord.channels import (
    CHANNEL_CATEGORIES,
    get_bot_token,
    get_bot_token_source,
    normalize_bot_token,
    resolve_discord_channel,
)
from onluyen.export.xlsx import build_accounts_snapshot_xlsx
from onluyen.utils.atomic import atomic_write_text
from onluyen.utils.logging_setup import log_event
from onluyen.utils.net import NetError, local_ipv4_addresses
from onluyen.web.security import (
    client_context,
    client_rate_key,
    current_user,
    host_is_external,
    is_mobile_request,
    is_remote_client,
    is_web_hosted_mode,
    require_admin,
    require_auth_user,
    require_licensed_user,
)

_COOKIE_ATTRS = "Path=/; Max-Age=%d; SameSite=Lax; HttpOnly" % SESSION_TTL_SECONDS


def _clean_credentials_map(raw: Any) -> dict[str, dict[str, str]]:
    if not isinstance(raw, dict):
        raise ValueError("Danh sách tài khoản đăng nhập không hợp lệ.")
    out: dict[str, dict[str, str]] = {}
    for key, val in raw.items():
        try:
            aid = int(key)
        except (TypeError, ValueError) as exc:
            raise ValueError("Số thứ tự tài khoản không hợp lệ.") from exc
        if not 1 <= aid <= 10000 or not isinstance(val, dict):
            raise ValueError("Thông tin tài khoản không hợp lệ.")
        u = str(val.get("username") or "").strip()[:120]
        p = str(val.get("password") or "")[:200]
        if u or p:
            out[str(aid)] = {"username": u, "password": p}
    return out


def _clean_names_map(raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise ValueError("Danh sách tên hiển thị không hợp lệ.")
    out: dict[str, str] = {}
    for key, val in raw.items():
        try:
            aid = int(key)
        except (TypeError, ValueError) as exc:
            raise ValueError("Số tài khoản không hợp lệ.") from exc
        if not 1 <= aid <= 10000:
            raise ValueError("Số tài khoản không hợp lệ.")
        nm = clean(str(val or ""))[:80]
        if nm:
            out[str(aid)] = nm
    return out


def _validate_webhook_url(val: Any) -> str:
    txt = str(val or "").strip()
    if not txt:
        return ""
    if not re.match(r"^https://discord(?:app)?\.com/api/webhooks/\d+/\S+$", txt, re.I):
        raise ValueError("Webhook URL phải là https://discord.com/api/webhooks/...")
    return txt


def _build_settings_view(ctx: Any, is_admin: bool, port: int) -> dict[str, Any]:
    cfg: ConfigStore = ctx.config
    browser_ok, browser_msg, _ = is_browser_automation_supported()
    res: dict[str, Any] = {
        "gemini_configured": bool(cfg.read_api_key_file("gemini")),
        "openai_configured": bool(cfg.read_api_key_file("openai")),
        "gemini_model": cfg._read_model_file(cfg.paths.model_file, "gemini-2.0-flash"),
        "openai_model": cfg._read_model_file(cfg.paths.openai_model_file, "gpt-4o-mini"),
        "ai_mode": cfg.get("ai_mode", "web"),
        "provider": cfg.get("provider", "gemini"),
        "submit_mode": cfg.get("submit_mode", "manual"),
        "theme": cfg.get("theme", "light"),
        "fx_mode": cfg.get("fx_mode", "auto"),
        "compact_mode": bool(cfg.get("compact_mode", False)),
        "account_hold_seconds": cfg.get("account_hold_seconds") or {},
        "account_names": cfg.get("account_names") or {},
        "account_count": int(cfg.get("account_count") or 3),
        "default_hold_seconds": int(cfg.get("default_hold_seconds") or 60),
        "question_pause_seconds": float(cfg.get("question_pause_seconds") or 3.0),
        "theme_colors": cfg.get("theme_colors"),
        "lan_access_enabled": bool(cfg.get("lan_access_enabled", False)),
        "lan_pin_configured": bool(cfg.get_secret("lan_access_pin")),
        "local_ips": local_ipv4_addresses(),
        "port": port,
        "browser_supported": browser_ok,
        "browser_message": browser_msg,
    }
    if is_admin:
        res.update(
            {
                "discord_configured": bool(cfg.get("discord_webhook_url")),
                "discord_configured_2": bool(cfg.get("discord_webhook_url_2")),
                "discord_bot_configured": bool(get_bot_token(cfg)),
                "discord_bot_token_source": get_bot_token_source(cfg),
                "discord_bot_status": (
                    ctx.discord_gateway.status_snapshot()
                    if getattr(ctx, "discord_gateway", None) is not None and hasattr(ctx.discord_gateway, "status_snapshot")
                    else {"state": "idle", "token_source": get_bot_token_source(cfg)}
                ),
                "discord_channel_id": str(cfg.get("discord_channel_id") or ""),
                "discord_channels": dict(cfg.get("discord_channels") or {}),
                "discord_admin_mention": str(cfg.get("discord_admin_mention") or "@rukya_ria"),
                "discord_notify_enabled": bool(cfg.get("discord_notify_enabled", False)),
                "dashboard_public_url": str(cfg.get("dashboard_public_url") or ""),
                "github_vault_repo": str(cfg.get("github_key_vault_repo") or "ct020120111-cyber/onluyen-key-vault"),
                "github_vault_proxy_url": str(cfg.get("github_key_vault_proxy_url") or "https://onluyen-key-vault-proxy.onluyen-vault.workers.dev"),
                "github_vault_admin_secret_configured": bool(os.environ.get("ONLUYEN_KEY_VAULT_ADMIN_SECRET") or cfg.get_secret("github_key_vault_admin_secret")),
                "github_vault_configured": True,
                "xlsx_mask_recovery_password": bool(cfg.get("xlsx_mask_recovery_password", False)),
            }
        )
    return res


def handle_api_get(handler: Any, ctx: Any, path_only: str, qs: dict[str, list[str]]) -> bool:
    if path_only in ("/healthz", "/health"):
        handler._json(200, {"ok": True, "mode": "web" if is_web_hosted_mode() else "local", "data_dir": str(ctx.paths.root), "version": ctx.version})
        return True

    if host_is_external(handler):
        return False

    ua = handler.headers.get("User-Agent", "")
    is_mob = is_mobile_request(ua)
    port = handler.server.server_port

    if path_only == "/api/health":
        handler._json(200, {"ok": True, "status": "healthy", "version": ctx.version})
        return True

    if path_only == "/api/version":
        handler._json(200, {"ok": True, "version": ctx.version, "schema_version": 2})
        return True

    if path_only == "/api/access-info":
        browser_ok, browser_msg, _ = is_browser_automation_supported()
        handler._json(
            200,
            {
                "remote": is_remote_client(handler),
                "web_hosted": is_web_hosted_mode(),
                "is_mobile": is_mob,
                "lan_enabled": bool(ctx.config.get("lan_access_enabled")),
                "pin_configured": bool(ctx.config.get_secret("lan_access_pin")),
                "port": port,
                "local_ips": local_ipv4_addresses(),
                "browser_supported": browser_ok,
                "browser_message": browser_msg,
            },
        )
        return True

    if path_only == "/api/auth/me":
        user = current_user(handler, ctx.auth_service, qs=qs)
        handler._json(200, {"authenticated": bool(user), "user": user, "is_mobile": is_mob})
        return True

    if path_only == "/api/auth/google/url":
        source = str((qs.get("source") or ["web"])[0] or "web").strip()[:32]
        ticket = str((qs.get("ticket") or [""])[0] or "").strip()[:96]
        host_hdr = str(handler.headers.get("Host") or "").strip()
        return_origin = f"http://{host_hdr}" if host_hdr else ""
        redirect_uri = os.environ.get("ONLUYEN_GOOGLE_REDIRECT_URI", "").strip() or DEFAULT_REDIRECT_URI
        state = create_oauth_state(
            source=source,
            ticket=ticket,
            redirect_uri=redirect_uri,
            return_origin=return_origin,
        )
        auth_url = build_google_authorize_url(state, redirect_uri=redirect_uri, config=ctx.config)
        handler._json(200, {"ok": True, "url": auth_url, "state": state, "redirect_uri": redirect_uri})
        return True

    if path_only == "/api/auth/google/poll":
        ticket = str((qs.get("ticket") or [""])[0] or "").strip()
        rec = consume_ext_ticket(ticket)
        if not rec:
            handler._json(200, {"ok": True, "ready": False})
            return True
        handler._json(200, {"ok": True, "ready": True, "token": rec["token"], "user": rec["user"]})
        return True

    if path_only == "/api/update/status":
        if not require_licensed_user(handler, ctx.auth_service, handler._json, qs=qs):
            return True
        st = ctx.get_update_status() if hasattr(ctx, "get_update_status") else {"current_version": ctx.version, "checking": False, "has_update": False}
        handler._json(200, {"ok": True, **st})
        return True

    if path_only == "/api/state":
        if not require_licensed_user(handler, ctx.auth_service, handler._json, qs=qs):
            return True
        handler._json(200, {"accounts": [a.snapshot() for a in ctx.registry.list_accounts()]})
        return True

    if path_only == "/api/credentials":
        if not require_licensed_user(handler, ctx.auth_service, handler._json, qs=qs):
            return True
        handler._json(
            200,
            {
                "credentials": ctx.config.get("account_credentials") or {},
                "account_names": ctx.config.get("account_names") or {},
                "initialized": bool(ctx.config.get("account_credentials_initialized")),
                "account_count": int(ctx.config.get("account_count") or 3),
            },
        )
        return True

    if path_only.startswith("/api/questions/"):
        if not require_licensed_user(handler, ctx.auth_service, handler._json, qs=qs):
            return True
        try:
            num = int(path_only.rsplit("/", 1)[-1])
        except ValueError:
            handler._json(400, {"ok": False, "message": "Invalid account."})
            return True
        acc = ctx.registry.get(num)
        if acc is None:
            handler._json(404, {"ok": False, "message": "Account not found."})
            return True
        with acc.lock:
            questions = [dict(item) for item in acc.question_history]
        for item in questions:
            if not item.get("options"):
                item["options"] = extract_options_block(item.get("question") or "") or extract_options_from_state({"text": item.get("question") or ""})
        handler._json(200, {"id": num, "questions": questions})
        return True

    if path_only == "/api/settings":
        user = require_auth_user(handler, ctx.auth_service, handler._json, qs=qs)
        if not user:
            return True
        handler._json(200, _build_settings_view(ctx, bool(user.get("is_admin")), port))
        return True

    if path_only == "/api/settings/export":
        if not require_admin(handler, ctx.auth_service, handler._json, qs=qs, message="Chỉ Admin mới được xuất cấu hình."):
            return True
        want_secrets = str((qs.get("include_secrets") or ["0"])[0]).strip().lower() in ("1", "true", "yes")
        if want_secrets:
            pin = str(handler.headers.get("X-Admin-Pin") or (qs.get("pin") or [""])[0] or "")
            if not pin or not ctx.auth_service.verify_admin_pin(pin):
                handler._json(403, {"ok": False, "message": "Cần xác nhận đúng mã PIN Admin để xuất kèm bí mật."})
                return True
        handler._json(200, ctx.config.export_settings(include_secrets=want_secrets))
        return True

    if path_only == "/api/admin/keys":
        if not require_admin(handler, ctx.auth_service, handler._json, qs=qs, message="Chỉ tài khoản admin mới được xem cấu hình khóa."):
            return True
        kv_obj = getattr(ctx, "discord_key_vault", None)
        if kv_obj is not None and hasattr(kv_obj, "pull_key_requests_into_auth"):
            try:
                now_kr = time.time()
                if now_kr - float(getattr(ctx, "_last_kr_pull_at", 0.0)) >= 8.0:
                    setattr(ctx, "_last_kr_pull_at", now_kr)
                    kv_obj.pull_key_requests_into_auth(
                        ctx.auth_service,
                        notify_discord=getattr(ctx.auth_service, "_notify_discord", None),
                    )
            except Exception:
                pass
        dyn = ctx.auth_service.get_dynamic_key()
        db = ctx.auth_service.load_auth()
        users_out = []
        for uk, urec in (db.get("users") or {}).items():
            if uk == DEFAULT_ADMIN_USERNAME.casefold():
                continue
            users_out.append(
                {
                    "username": urec.get("username") or uk,
                    "status": urec.get("status") or "active",
                    "last_login_at_str": urec.get("last_login_at_str") or "",
                    "license": user_license_status(urec, "", db),
                }
            )
        handler._json(
            200,
            {
                "ok": True,
                "dynamic": dyn,
                "secret": str(ctx.config.get_secret("dynamic_key_secret") or ""),
                "rotate_seconds": int(ctx.config.get("dynamic_rotate_seconds") or 300),
                "dynamic_grant_seconds": int(ctx.config.get("dynamic_grant_seconds") or 86400),
                "vip_keys": list(ctx.config.get("vip_keys") or []),
                "vip_grant_seconds": int(ctx.config.get("vip_grant_seconds") or 0),
                "key_requests": list(db.get("key_requests") or []),
                "device_change_requests": list(db.get("device_change_requests") or []),
                "issued_keys": list((db.get("issued_keys") or {}).values()),
                "users": users_out,
            },
        )
        return True

    if path_only == "/api/admin/export-excel":
        if not require_admin(handler, ctx.auth_service, handler._json, qs=qs, message="Chỉ Admin mới được xuất Excel danh sách tài khoản."):
            return True
        from onluyen.discord.snapshot import merge_quizpeek_users_for_export

        auth_db = merge_quizpeek_users_for_export(ctx.auth_service.load_auth(), ctx.auth_service)
        xlsx_bytes = build_accounts_snapshot_xlsx(auth_db, ctx.registry.list_accounts(), config=ctx.config)
        fname = f"OnLuyen_QuizPeek_danh_sach_{time.strftime('%Y%m%d_%H%M%S')}.xlsx"
        handler._send(
            200,
            xlsx_bytes,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            extra_headers=[("Content-Disposition", f'attachment; filename="{fname}"')],
        )
        return True

    return False


def _handle_auth_and_support_post(handler: Any, ctx: Any, path_only: str, payload: dict[str, Any]) -> bool:
    dev_id, ua, is_mob = client_context(handler, payload)
    if path_only == "/api/verify-access":
        rk = client_rate_key(handler, "pin")
        allowed, wait_sec = ctx.auth_service.pin_limiter.check_allowed(rk)
        if not allowed:
            handler._json(
                429,
                {"ok": False, "message": f"Nhập sai PIN quá nhiều lần. Thử lại sau {wait_sec} giây."},
                extra_headers=[("Retry-After", str(wait_sec))],
            )
            return True
        pin = str(ctx.config.get_secret("lan_access_pin") or "")
        supplied = payload.get("pin")
        if (
            not is_remote_client(handler)
            or not ctx.config.get("lan_access_enabled")
            or not pin
            or not isinstance(supplied, str)
            or not hmac.compare_digest(supplied, pin)
        ):
            blocked, blk_sec = ctx.auth_service.pin_limiter.record_failure(rk)
            if blocked:
                handler._json(
                    429,
                    {"ok": False, "message": f"Sai mã PIN nhiều lần. Khóa tạm {blk_sec} giây."},
                    extra_headers=[("Retry-After", str(blk_sec))],
                )
            else:
                handler._json(403, {"ok": False, "message": "Mã PIN sai hoặc truy cập điện thoại chưa được bật."})
            return True
        ctx.auth_service.pin_limiter.record_success(rk)
        handler._json(200, {"ok": True})
        return True

    if path_only == "/api/auth/register":
        ok, msg, user = ctx.auth_service.register_user(
            str(payload.get("username") or ""),
            str(payload.get("password") or ""),
            dev_id,
            ua,
            is_mob,
            email=str(payload.get("email") or ""),
        )
        if not ok or not user:
            handler._json(400, {"ok": False, "message": msg})
            return True
        cookie = f"onluyen_session={user['token']}; {_COOKIE_ATTRS}"
        handler._json(200, {"ok": True, "message": msg, "token": user["token"], "user": user}, extra_headers=[("Set-Cookie", cookie)])
        return True

    if path_only == "/api/auth/login":
        rk = client_rate_key(handler, "login")
        allowed, wait_sec = ctx.auth_service.login_limiter.check_allowed(rk)
        if not allowed:
            handler._json(
                429,
                {"ok": False, "message": f"Bạn đã thử đăng nhập sai quá nhiều lần. Đợi {wait_sec} giây."},
                extra_headers=[("Retry-After", str(wait_sec))],
            )
            return True
        ok, msg, user = ctx.auth_service.login_user(
            str(payload.get("username") or ""),
            str(payload.get("password") or ""),
            dev_id,
            ua,
            is_mob,
            rate_key=rk,
        )
        if not ok or not user:
            blocked, retry_s = ctx.auth_service.login_limiter.check_allowed(rk)
            status_code = 429 if not blocked else 401
            hdrs = [("Retry-After", str(retry_s))] if status_code == 429 else []
            handler._json(status_code, {"ok": False, "message": msg}, extra_headers=hdrs)
            return True
        cookie = f"onluyen_session={user['token']}; {_COOKIE_ATTRS}"
        handler._json(200, {"ok": True, "message": msg, "token": user["token"], "user": user}, extra_headers=[("Set-Cookie", cookie)])
        return True

    if path_only == "/api/auth/logout":
        from onluyen.web.security import extract_auth_token

        tok = extract_auth_token(handler)
        if tok:
            ctx.auth_service.logout_user(tok, dev_id, ua, is_mob)
        handler._json(200, {"ok": True}, extra_headers=[("Set-Cookie", "onluyen_session=; Path=/; Max-Age=0; SameSite=Lax; HttpOnly")])
        return True

    if path_only == "/api/auth/unlock-admin":
        user = require_auth_user(handler, ctx.auth_service, handler._json, payload=payload)
        if not user:
            return True
        ok, msg = ctx.auth_service.unlock_session_admin(user["token"], str(payload.get("pin") or ""))
        handler._json(200 if ok else 403, {"ok": ok, "message": msg})
        return True

    if path_only in ("/api/license/activate", "/api/license/request", "/api/license/request-device-change"):
        user = require_auth_user(handler, ctx.auth_service, handler._json, payload=payload)
        if not user:
            return True
        if path_only == "/api/license/activate":
            ok, msg, lic = ctx.auth_service.activate_license_key(user["token"], str(payload.get("key") or ""), dev_id, ua, is_mob)
            handler._json(200 if ok else 400, {"ok": ok, "message": msg, "license": lic})
        elif path_only == "/api/license/request":
            ok, msg, entry = ctx.auth_service.request_license_key(user["token"], dev_id, ua, is_mob)
            handler._json(200 if ok else 400, {"ok": ok, "message": msg, "entry": entry})
        else:
            ok, msg, entry = ctx.auth_service.request_device_change(user["token"], dev_id, ua, is_mob)
            handler._json(200 if ok else 400, {"ok": ok, "message": msg, "entry": entry})
        return True

    if path_only == "/api/support":
        user = current_user(handler, ctx.auth_service, payload=payload)
        msg_text = clean(str(payload.get("message") or ""))
        if len(msg_text) < 3 or len(msg_text) > 1500:
            handler._json(400, {"ok": False, "message": "Vui lòng nhập nội dung từ 3 đến 1500 ký tự."})
            return True
        uname = (user.get("username") if user else "") or clean(str(payload.get("username") or "")) or "Khách trên Web"
        source_ctx = clean(str(payload.get("source") or "support_widget"))[:80]
        dev = get_device_info(dev_id, ua, is_mob, paths=ctx.paths)
        sent_discord = False
        send_err = ""
        if ctx.discord_client is not None:
            tok = ctx.discord_client.token()
            ch_id = resolve_discord_channel("hotro", ctx.config)
            if tok and ch_id:
                mention = str(ctx.config.get("discord_admin_mention") or "@rukya_ria")
                embed = {
                    "content": f"{mention} Có yêu cầu hỗ trợ mới từ **`{uname[:80]}`**",
                    "embeds": [
                        {
                            "title": "🆘 Yêu Cầu Hỗ Trợ / Báo Lỗi Mới",
                            "description": msg_text[:1500],
                            "color": 0xEF4444 if source_ctx == "deleted_key_gate" else 0x3B82F6,
                            "fields": [
                                {"name": "👤 Tài khoản", "value": f"`{uname[:120]}`", "inline": True},
                                {"name": "📍 Nguồn gửi", "value": source_ctx, "inline": True},
                                {"name": "🕒 Thời gian", "value": time.strftime("%H:%M:%S %d/%m/%Y"), "inline": True},
                                {"name": "💻 Thiết bị", "value": f"`{dev.get('hostname', '?')} | ID: {dev_id or dev.get('device_id', '?')}`", "inline": False},
                            ],
                            "footer": {"text": "OnLuyen Support · Phản hồi qua Discord Admin"},
                        }
                    ],
                }
                try:
                    resp = ctx.discord_client.request("POST", f"/channels/{ch_id}/messages", embed, bot_token=tok)
                    sent_discord = isinstance(resp, dict) and bool(resp)
                    if not sent_discord:
                        send_err = "NO_RESPONSE"
                except NetError as exc:
                    sent_discord = False
                    send_err = f"HTTP_{exc.status or 0}" if exc.status else "NET_ERROR"
                except (OSError, ValueError) as exc:
                    sent_discord = False
                    send_err = type(exc).__name__
        if ctx.discord_state_store is not None:
            st = ctx.discord_state_store.load()
            tickets = st.setdefault("support_tickets", [])
            tickets.append({"username": uname, "message": msg_text, "source": source_ctx, "time": time.strftime("%H:%M:%S %d/%m/%Y"), "sent_discord": sent_discord})
            del tickets[:-50]
            ctx.discord_state_store.save(st)
        log_event("SUPPORT", f"User support message user={uname} sent_discord={sent_discord}", paths=ctx.paths)
        reply = (
            "Đã gửi yêu cầu hỗ trợ của bạn tới Admin trên Discord!"
            if sent_discord
            else f"Đã ghi nhận yêu cầu hỗ trợ ({send_err or 'chưa gắn kênh hotro'}). Bạn cũng có thể bấm vào nhóm Discord để nhắn trực tiếp."
        )
        handler._json(200, {"ok": True, "message": reply})
        return True

    return False


def _handle_admin_keys_and_updates_post(handler: Any, ctx: Any, path_only: str, payload: dict[str, Any]) -> bool:
    if path_only in ("/api/update/check", "/api/update/apply"):
        if not require_auth_user(handler, ctx.auth_service, handler._json, payload=payload):
            return True
        if path_only == "/api/update/check":
            res = ctx.check_update() if hasattr(ctx, "check_update") else {"ok": False, "message": "Module cập nhật đang sẵn sàng từ Stage 4.", "current_version": ctx.version}
            handler._json(200 if res.get("ok") else 502, {k: v for k, v in res.items() if k != "remote_text"})
            return True
        ok_u, msg_u, info_u = ctx.apply_update(force=bool(payload.get("force", True))) if hasattr(ctx, "apply_update") else (False, "Tính năng cập nhật đang hoàn thiện.", {})
        res_u = {k: v for k, v in (info_u or {}).items() if k != "remote_text"}
        handler._json(200 if ok_u else 400, {"ok": ok_u, "message": msg_u, **res_u})
        return True

    if path_only not in ("/api/admin/delete-key", "/api/admin/create-key", "/api/admin/approve-device", "/api/admin/keys"):
        return False

    user = require_admin(handler, ctx.auth_service, handler._json, payload=payload)
    if not user:
        return True

    if path_only == "/api/admin/delete-key":
        ok, msg, res = ctx.auth_service.admin_delete_license(
            target=str(payload.get("username") or payload.get("target") or ""),
            reason=str(payload.get("reason") or ""),
            deleted_by=str(user.get("username") or "Admin"),
        )
        handler._json(200 if ok else 400, {"ok": ok, "message": msg, "result": res})
        return True

    if path_only == "/api/admin/create-key":
        ok, msg, entry = ctx.auth_service.create_key_for_request(
            str(payload.get("req_id") or ""), payload.get("hours", 24), str(payload.get("username") or "")
        )
        handler._json(200 if ok else 400, {"ok": ok, "message": msg, "entry": entry})
        return True

    if path_only == "/api/admin/approve-device":
        ok, msg, entry = ctx.auth_service.approve_device_change(
            req_id=payload.get("req_id"), username=str(payload.get("username") or ""), approved_by=str(user.get("username") or "admin")
        )
        handler._json(200 if ok else 400, {"ok": ok, "message": msg, "entry": entry})
        return True

    import secrets as _sec

    changes: dict[str, Any] = {}
    try:
        if payload.get("rotate_secret"):
            changes["dynamic_key_secret"] = "DYN-" + _sec.token_hex(8).upper()
        elif "secret" in payload:
            sec = str(payload.get("secret") or "").strip()
            if len(sec) < 4 or len(sec) > 120:
                raise ValueError("Khóa gốc xoay vòng phải từ 4 đến 120 ký tự.")
            changes["dynamic_key_secret"] = sec
        if "rotate_seconds" in payload:
            rs = int(payload["rotate_seconds"])
            if not 15 <= rs <= 86400:
                raise ValueError("Chu kỳ đổi khóa phải từ 15 đến 86400 giây.")
            changes["dynamic_rotate_seconds"] = rs
        if "dynamic_grant_seconds" in payload:
            dg = int(payload["dynamic_grant_seconds"])
            if not 60 <= dg <= 31536000:
                raise ValueError("Thời hạn cấp khóa động phải từ 60 đến 31536000 giây.")
            changes["dynamic_grant_seconds"] = dg
        if "vip_grant_seconds" in payload:
            vg = int(payload["vip_grant_seconds"])
            if not 0 <= vg <= 315360000:
                raise ValueError("Thời hạn khóa [VIP] phải từ 0 trở lên (0 = vĩnh viễn).")
            changes["vip_grant_seconds"] = vg
        if "vip_keys" in payload:
            raw_vip = payload["vip_keys"]
            if not isinstance(raw_vip, list):
                raise ValueError("Danh sách khóa VIP không hợp lệ.")
            vip_list = []
            for item in raw_vip:
                k = str(item or "").strip()
                if k and len(k) <= 120 and k not in vip_list:
                    vip_list.append(k)
            changes["vip_keys"] = vip_list
        if changes:
            ctx.config.update(changes)
    except (TypeError, ValueError) as exc:
        handler._json(400, {"ok": False, "message": str(exc)})
        return True

    handler._json(
        200,
        {
            "ok": True,
            "dynamic": ctx.auth_service.get_dynamic_key(),
            "secret": str(ctx.config.get_secret("dynamic_key_secret") or ""),
            "rotate_seconds": int(ctx.config.get("dynamic_rotate_seconds") or 300),
            "dynamic_grant_seconds": int(ctx.config.get("dynamic_grant_seconds") or 86400),
            "vip_keys": list(ctx.config.get("vip_keys") or []),
            "vip_grant_seconds": int(ctx.config.get("vip_grant_seconds") or 0),
        },
    )
    return True


def _apply_settings_post(handler: Any, ctx: Any, payload: dict[str, Any], is_admin: bool) -> None:
    cfg: ConfigStore = ctx.config
    changes: dict[str, Any] = {}
    key_updates: dict[str, str] = {}
    model_updates: dict[str, str] = {}
    try:
        for field, provider in (("gemini_api_key", "gemini"), ("openai_api_key", "openai")):
            val = payload.get(field)
            clear = bool(payload.get("clear_" + field)) or bool(payload.get("replace_saved_keys") and field in payload)
            if val is not None:
                if not isinstance(val, str) or len(val) > 512 or "\n" in val or "\r" in val:
                    handler._json(400, {"ok": False, "message": "API key không hợp lệ."})
                    return
                val = val.strip()
            if val:
                key_updates[provider] = val
            elif clear:
                key_updates[provider] = ""
        for field, path in (("gemini_model", cfg.paths.model_file), ("openai_model", cfg.paths.openai_model_file)):
            val = payload.get(field)
            if val is not None:
                if not isinstance(val, str) or not re.fullmatch(r"[A-Za-z0-9._/-]{1,100}", val.strip()):
                    handler._json(400, {"ok": False, "message": "Tên model không hợp lệ."})
                    return
                model_updates[str(path)] = val.strip()
        if "default_hold_seconds" in payload:
            hold = int(payload["default_hold_seconds"])
            if not 1 <= hold <= 86400:
                raise ValueError("Thời gian treo phải từ 1 đến 86400 giây.")
            changes["default_hold_seconds"] = hold
        if "question_pause_seconds" in payload:
            pause = float(payload["question_pause_seconds"])
            if not 0 <= pause <= 30:
                raise ValueError("Thời gian nghỉ giữa câu phải từ 0 đến 30 giây.")
            changes["question_pause_seconds"] = pause
        for field, allowed in (("ai_mode", ("web", "api")), ("provider", ("gemini", "chatgpt")), ("submit_mode", ("manual", "auto")), ("theme", ("light", "dark")), ("fx_mode", ("auto", "full", "lite", "off"))):
            if field in payload:
                if payload[field] not in allowed:
                    raise ValueError(f"Thiết lập {field} không hợp lệ.")
                changes[field] = payload[field]
        if "compact_mode" in payload:
            if not isinstance(payload["compact_mode"], bool):
                raise ValueError("Thiết lập thu gọn không hợp lệ.")
            changes["compact_mode"] = payload["compact_mode"]
        if "account_hold_seconds" in payload:
            vals = payload["account_hold_seconds"]
            if not isinstance(vals, dict) or len(vals) > 100:
                raise ValueError("Thời gian treo từng tài khoản không hợp lệ.")
            clean_vals = {}
            for k, raw_s in vals.items():
                aid, secs = int(k), int(raw_s)
                if not 1 <= aid <= 10000 or not 1 <= secs <= 86400:
                    raise ValueError("Thời gian treo mỗi tài khoản phải từ 1 đến 86400 giây.")
                clean_vals[str(aid)] = secs
            changes["account_hold_seconds"] = clean_vals
        if "account_count" in payload:
            ac = int(payload["account_count"])
            if not 0 <= ac <= 100:
                raise ValueError("Số tài khoản phải từ 0 đến 100.")
            changes["account_count"] = ac
        if "account_credentials" in payload:
            cleaned_c = _clean_credentials_map(payload["account_credentials"])
            changes["account_credentials"] = cleaned_c
            changes["account_credentials_initialized"] = True
            c_cnt = max((int(k) for k in cleaned_c), default=3)
            cur_cnt = int(changes.get("account_count", cfg.get("account_count") or 3))
            changes["account_count"] = max(3, cur_cnt, c_cnt)
        if "account_names" in payload:
            changes["account_names"] = _clean_names_map(payload["account_names"])
        if is_admin:
            if "discord_notify_enabled" in payload:
                changes["discord_notify_enabled"] = bool(payload["discord_notify_enabled"])
            if "xlsx_mask_recovery_password" in payload:
                changes["xlsx_mask_recovery_password"] = bool(payload["xlsx_mask_recovery_password"])
            for wfield in ("discord_webhook_url", "discord_webhook_url_2", "discord_control_webhook_url", "discord_accounts_webhook_url"):
                if payload.get("clear_" + wfield):
                    changes[wfield] = ""
                elif wfield in payload:
                    wval = _validate_webhook_url(payload[wfield])
                    if wval or payload.get("replace_saved_keys"):
                        changes[wfield] = wval
            token_changed = False
            if payload.get("clear_discord_bot_token"):
                changes["discord_bot_token"] = ""
                token_changed = True
            elif "discord_bot_token" in payload:
                bt = normalize_bot_token(payload.get("discord_bot_token"))
                if bt or payload.get("replace_saved_keys"):
                    if bt and (len(bt) > 200 or "\n" in bt or "\r" in bt or bt.count(".") != 2):
                        raise ValueError("Discord Bot Token không đúng định dạng (phải gồm 3 phần ngăn cách bởi dấu chấm '.').")
                    changes["discord_bot_token"] = bt
                    token_changed = True
            if "discord_channel_id" in payload:
                cid = str(payload.get("discord_channel_id") or "").strip()
                if cid and not re.fullmatch(r"\d{15,25}", cid):
                    raise ValueError("Discord Channel ID phải là dãy số ID hợp lệ.")
                changes["discord_channel_id"] = cid
            if "discord_channels" in payload:
                raw_dc = payload["discord_channels"]
                if not isinstance(raw_dc, dict):
                    raise ValueError("Danh sách kênh Discord Bot không hợp lệ.")
                cur_dc = dict(cfg.get("discord_channels") or {})
                for k_cat in CHANNEL_CATEGORIES:
                    if k_cat in raw_dc:
                        v_cid = str(raw_dc.get(k_cat) or "").strip()
                        if v_cid and not re.fullmatch(r"\d{15,25}", v_cid):
                            raise ValueError(f"Channel ID cho mục {k_cat} phải là dãy số hợp lệ.")
                        cur_dc[k_cat] = v_cid
                changes["discord_channels"] = cur_dc
            if "discord_admin_mention" in payload:
                changes["discord_admin_mention"] = (str(payload.get("discord_admin_mention") or "").strip() or "@rukya_ria")[:80]
            if "dashboard_public_url" in payload:
                pub = str(payload.get("dashboard_public_url") or "").strip().rstrip("/")
                if pub and (len(pub) > 300 or "\n" in pub or "\r" in pub or not re.match(r"^https?://\S+$", pub, re.I)):
                    raise ValueError("Link Dashboard không hợp lệ.")
                changes["dashboard_public_url"] = pub
            if "github_vault_repo" in payload:
                ghr = str(payload.get("github_vault_repo") or "").strip().strip("/")
                if ghr and (len(ghr) > 120 or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", ghr)):
                    raise ValueError("Repo kho key GitHub không đúng định dạng owner/repo.")
                changes["github_key_vault_repo"] = ghr or "ct020120111-cyber/onluyen-key-vault"
            if "github_vault_token" in payload:
                ght = str(payload.get("github_vault_token") or "").strip()
                if ght or payload.get("replace_saved_keys"):
                    if len(ght) > 250 or "\n" in ght or "\r" in ght:
                        raise ValueError("Token kho key GitHub không hợp lệ.")
                    cfg.set_secret("github_key_vault_token", ght)
            if "github_vault_proxy_url" in payload:
                gpu = str(payload.get("github_vault_proxy_url") or "").strip().rstrip("/")
                if gpu and (len(gpu) > 300 or "\n" in gpu or "\r" in gpu or not re.match(r"^https?://\S+$", gpu, re.I)):
                    raise ValueError("URL Proxy kho key không hợp lệ.")
                changes["github_key_vault_proxy_url"] = gpu
            if "github_vault_admin_secret" in payload:
                gas = str(payload.get("github_vault_admin_secret") or "").strip()
                if gas or payload.get("replace_saved_keys"):
                    if len(gas) > 250 or "\n" in gas or "\r" in gas:
                        raise ValueError("Admin secret của Proxy kho key không hợp lệ.")
                    cfg.set_secret("github_key_vault_admin_secret", gas)
        if "lan_access_enabled" in payload:
            changes["lan_access_enabled"] = bool(payload["lan_access_enabled"])
        if "lan_access_pin" in payload:
            pin = payload["lan_access_pin"]
            if not isinstance(pin, str):
                raise ValueError("Mã PIN không hợp lệ.")
            if pin:
                if not 8 <= len(pin) <= 64 or any(c.isspace() for c in pin):
                    raise ValueError("Mã PIN phải có 8–64 ký tự và không chứa khoảng trắng.")
                changes["lan_access_pin"] = pin
            elif payload.get("replace_saved_keys"):
                changes["lan_access_pin"] = ""
        if changes.get("lan_access_enabled", cfg.get("lan_access_enabled")) and not (
            changes.get("lan_access_pin", cfg.get_secret("lan_access_pin"))
        ):
            raise ValueError("Cần đặt mã PIN từ 8 đến 64 ký tự để mở truy cập điện thoại.")
        if "theme_colors" in payload:
            palettes = payload["theme_colors"]
            fields = ("page_bg", "surface", "text", "border", "button_bg", "button_text", "accent", "accent_text")
            if not isinstance(palettes, dict):
                raise ValueError("Bảng màu không hợp lệ.")
            clean_pal = {}
            for th in ("light", "dark"):
                pal = palettes.get(th)
                if not isinstance(pal, dict):
                    raise ValueError("Bảng màu sáng/tối chưa đầy đủ.")
                clean_pal[th] = {}
                for cname in fields:
                    col = pal.get(cname)
                    if not isinstance(col, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", col):
                        raise ValueError(f"Màu {cname} không hợp lệ.")
                    clean_pal[th][cname] = col.upper()
            changes["theme_colors"] = clean_pal
        if payload.get("replace_saved_keys"):
            for field, provider in (("gemini_api_key", "gemini"), ("openai_api_key", "openai")):
                if field not in payload:
                    key_updates[provider] = ""
            if "account_credentials" not in payload:
                changes["account_credentials"] = {}
                changes["account_credentials_initialized"] = True

        for provider, val in key_updates.items():
            cfg.save_api_key_file(provider, val)
        from pathlib import Path as _Path

        for p_str, val in model_updates.items():
            atomic_write_text(_Path(p_str), val)
        if changes:
            cfg.update(changes)
        if is_admin and token_changed:
            if getattr(ctx, "discord_client", None) is not None and hasattr(ctx.discord_client, "clear_token_cache"):
                ctx.discord_client.clear_token_cache()
            if getattr(ctx, "discord_gateway", None) is not None and hasattr(ctx.discord_gateway, "request_reconnect"):
                ctx.discord_gateway.request_reconnect()
        if "account_names" in changes:
            for acc in ctx.registry.list_accounts():
                with acc.lock:
                    acc.display_name = changes["account_names"].get(str(acc.number), "")
    except (TypeError, ValueError) as exc:
        handler._json(400, {"ok": False, "message": str(exc)})
        return
    handler._json(200, {"ok": True, **_build_settings_view(ctx, is_admin, handler.server.server_port)})


def _handle_account_ops_post(handler: Any, ctx: Any, path_only: str, payload: dict[str, Any]) -> bool:
    ops_paths = {
        "/api/delete-accounts", "/api/questions/clear", "/api/add-account", "/api/credentials",
        "/api/account-names", "/api/submit-mode-all", "/api/hold", "/api/resume",
        "/api/record-start", "/api/record-stop", "/api/hold-all", "/api/resume-all",
        "/api/record-start-all", "/api/record-stop-all", "/api/start", "/api/stop",
        "/api/clear-log", "/api/stop-all", "/api/restart", "/api/restart-all",
        "/api/end-account", "/api/end-ready-all", "/api/submit-one", "/api/submit-selected",
    }
    if path_only not in ops_paths:
        return False

    if not require_licensed_user(handler, ctx.auth_service, handler._json, payload=payload):
        return True

    notify = ctx.discord_sync.notify if ctx.discord_sync else (lambda *_a, **_k: None)

    if path_only == "/api/delete-accounts":
        empty_only = bool(payload.get("empty_only"))
        raw_ids = payload.get("ids")
        ids = None
        if raw_ids is not None:
            try:
                ids = {int(x) for x in raw_ids}
            except (TypeError, ValueError):
                handler._json(400, {"ok": False, "message": "Danh sách tài khoản cần xóa không hợp lệ."})
                return True
        if not empty_only and not ids:
            handler._json(400, {"ok": False, "message": "Hãy chọn tài khoản cần xóa."})
            return True
        deleted = ctx.registry.delete_accounts(list(ids) if ids is not None else None, empty_only=empty_only)
        handler._json(200 if deleted or empty_only else 409, {"ok": bool(deleted) or empty_only, "deleted_ids": deleted})
        return True

    if path_only == "/api/questions/clear":
        clear_all = bool(payload.get("clear_all"))
        aid = payload.get("account_id")
        try:
            aid_val = None if clear_all else int(aid)
        except (TypeError, ValueError):
            handler._json(400, {"ok": False, "message": "Tài khoản không hợp lệ."})
            return True
        clear_question_history_file(account_id=aid_val, clear_all=clear_all, registry=ctx.registry, paths=ctx.paths)
        handler._json(200, {"ok": True})
        return True

    if path_only == "/api/add-account":
        acc = ctx.registry.add_account()
        cnt = len(ctx.registry.list_accounts())
        ctx.config.update({"account_count": max(int(ctx.config.get("account_count") or 3), cnt)})
        handler._json(200, {"ok": True, "id": acc.number})
        return True

    if path_only == "/api/credentials":
        try:
            current = dict(ctx.config.get("account_credentials") or {})
            if "credentials" in payload:
                cleaned = _clean_credentials_map(payload.get("credentials") or {})
            else:
                cleaned = dict(current)
                for key in payload.get("delete_ids") or []:
                    aid = int(key)
                    if not 1 <= aid <= 10000:
                        raise ValueError("Số tài khoản không hợp lệ.")
                    cleaned.pop(str(aid), None)
                cleaned.update(_clean_credentials_map(payload.get("updates") or {}))
            max_id = max((int(k) for k in cleaned), default=0)
            new_cnt = max(int(ctx.config.get("account_count") or 0), max_id, len(ctx.registry.list_accounts()))
            ctx.config.update({"account_credentials": cleaned, "account_credentials_initialized": True, "account_count": new_cnt})
            for k_str, rec in cleaned.items():
                acc = ctx.registry.get(int(k_str))
                if acc is not None:
                    with acc.lock:
                        acc.username = str(rec.get("username") or "").strip()
        except (TypeError, ValueError) as exc:
            handler._json(400, {"ok": False, "message": str(exc)})
            return True
        handler._json(200, {"ok": True, "account_count": int(ctx.config.get("account_count") or 3)})
        return True

    if path_only == "/api/account-names":
        try:
            current = dict(ctx.config.get("account_names") or {})
            if "names" in payload:
                cleaned = _clean_names_map(payload.get("names") or {})
            else:
                cleaned = dict(current)
                for key in payload.get("delete_ids") or []:
                    aid = int(key)
                    if not 1 <= aid <= 10000:
                        raise ValueError("Số tài khoản không hợp lệ.")
                    cleaned.pop(str(aid), None)
                cleaned.update(_clean_names_map(payload.get("updates") or {}))
            ctx.config.update({"account_names": cleaned})
            for acc in ctx.registry.list_accounts():
                with acc.lock:
                    acc.display_name = cleaned.get(str(acc.number), "")
        except (TypeError, ValueError) as exc:
            handler._json(400, {"ok": False, "message": str(exc)})
            return True
        handler._json(200, {"ok": True, "account_names": ctx.config.get("account_names") or {}})
        return True

    if path_only == "/api/submit-mode-all":
        mode = payload.get("mode")
        if mode not in ("auto", "manual"):
            handler._json(400, {"ok": False, "message": "Chọn chế độ tự nộp hoặc chờ chọn."})
            return True
        accounts = ctx.registry.list_accounts()
        auto_ready = []
        for acc in accounts:
            with acc.lock:
                changed = acc.submit_mode != mode
                acc.submit_mode = mode
                ready = mode == "auto" and acc.state == "ready_to_submit" and not acc.submit_lock.locked()
            if changed and acc.worker and acc.worker.is_alive():
                acc.add_log(f"[SUBMIT] Chế độ nộp đã đổi thành {mode}.")
            if ready:
                auto_ready.append(acc)
        for acc in auto_ready:
            threading.Thread(target=submit_account, args=(acc,), kwargs={"notify_discord": notify, "paths": ctx.paths}, daemon=True).start()
        handler._json(200, {"ok": True, "mode": mode, "accounts": len(accounts)})
        return True

    if path_only == "/api/hold-all":
        accounts = [a for a in ctx.registry.list_accounts() if a.worker and a.worker.is_alive() and not a.stop_event.is_set()]
        results = []
        for acc in accounts:
            ok, msg = set_account_hold(acc, payload.get("seconds"))
            results.append({"id": acc.number, "ok": ok, "message": msg})
        all_ok = bool(results) and all(x["ok"] for x in results)
        handler._json(200 if all_ok else 409, {"ok": all_ok, "results": results, "message": f"Đã treo {sum(x['ok'] for x in results)} tài khoản đang chạy." if results else "Không có tài khoản nào đang chạy."})
        return True

    if path_only == "/api/resume-all":
        accs = ctx.registry.list_accounts()
        res = [{"id": a.number, "ok": ok, "message": m} for a in accs for ok, m in [clear_account_hold(a)]]
        handler._json(200, {"ok": True, "results": res})
        return True

    if path_only in ("/api/record-start-all", "/api/record-stop-all"):
        all_accs = ctx.registry.list_accounts()
        if path_only == "/api/record-start-all":
            targets = [a for a in all_accs if a.cdp is not None]
            fn = start_screen_recording
        else:
            targets = [a for a in all_accs if a.recording or (a.recording_thread and a.recording_thread.is_alive())]
            fn = stop_screen_recording
        results = [{"id": a.number, "ok": ok, "message": msg, "recording_file": a.recording_file} for a in targets for ok, msg in [fn(a)]]
        all_ok = bool(results) and all(x["ok"] for x in results)
        msg = f"Đã gửi lệnh cho {len(results)} tài khoản." if results else ("Không có cửa sổ OnLuyen đang mở để quay." if path_only == "/api/record-start-all" else "Không có bản quay đang chạy.")
        handler._json(200 if all_ok else 409, {"ok": all_ok, "results": results, "message": msg})
        return True

    if path_only == "/api/stop-all":
        outcomes = [ctx.supervisor.stop_account(acc) for acc in ctx.registry.list_accounts()]
        handler._json(200, {"ok": all(outcomes)})
        return True

    if path_only == "/api/restart-all":
        req = payload.get("accounts")
        if not isinstance(req, list):
            handler._json(400, {"ok": False, "message": "Invalid account list."})
            return True
        by_id = {item.get("id"): item for item in req if isinstance(item, dict)}
        outcomes = []
        for acc in ctx.registry.list_accounts():
            item = by_id.get(acc.number)
            if item is None:
                outcomes.append(False)
            else:
                outcomes.append(ctx.supervisor.restart_account(acc, item)[0])
        handler._json(200, {"ok": all(outcomes)})
        return True

    if path_only == "/api/end-ready-all":
        ready = [a for a in ctx.registry.list_accounts() if a.state == "ready_to_end"]
        results = []
        for acc in ready:
            ok, reason = end_account_for_submit(acc, notify_discord=notify, paths=ctx.paths)
            results.append({"id": acc.number, "ok": ok, "state": acc.state, "reason": reason})
        handler._json(200, {"ok": bool(results) and all(x["ok"] for x in results), "results": results})
        return True

    if path_only == "/api/submit-selected":
        ids = payload.get("ids")
        if not isinstance(ids, list) or len(ids) > 100:
            handler._json(400, {"ok": False, "message": "Invalid account list."})
            return True
        accs = []
        for num in dict.fromkeys(ids):
            try:
                acc = ctx.registry.get(int(num))
            except (TypeError, ValueError):
                acc = None
            if acc is not None and acc.state in ("ready_to_submit", "submission_unconfirmed"):
                accs.append(acc)
        with ThreadPoolExecutor(max_workers=min(8, max(1, len(accs)))) as pool:
            outcomes = list(pool.map(lambda a: submit_now(a, notify_discord=notify, paths=ctx.paths), accs))
        results = [{"id": a.number, "ok": r[0], "reason": r[1], "state": a.state, "screenshot": a.submitted_screenshot} for a, r in zip(accs, outcomes)]
        handler._json(200, {"ok": bool(results) and all(x["ok"] for x in results), "results": results})
        return True

    # Single-account operations
    try:
        acc = ctx.registry.get(int(payload.get("id")))
    except (TypeError, ValueError):
        acc = None
    if acc is None:
        handler._json(400, {"ok": False, "message": "Invalid account."})
        return True

    if path_only in ("/api/hold", "/api/resume", "/api/record-start", "/api/record-stop"):
        if path_only == "/api/hold":
            ok, message = set_account_hold(acc, payload.get("seconds"))
        elif path_only == "/api/resume":
            ok, message = clear_account_hold(acc)
        elif path_only == "/api/record-start":
            ok, message = start_screen_recording(acc)
        else:
            ok, message = stop_screen_recording(acc)
        handler._json(200 if ok else 409, {"ok": ok, "id": acc.number, "message": message, "recording_file": acc.recording_file})
        return True
    if path_only == "/api/start":
        ok, message = ctx.supervisor.start_account(acc, payload)
        handler._json(200 if ok else 400, {"ok": ok, "message": message})
        return True
    if path_only == "/api/restart":
        ok, message = ctx.supervisor.restart_account(acc, payload)
        handler._json(200 if ok else 400, {"ok": ok, "message": message})
        return True
    if path_only == "/api/stop":
        ok = ctx.supervisor.stop_account(acc)
        handler._json(200 if ok else 202, {"ok": ok, "message": "Stopped." if ok else "Stop is still completing."})
        return True
    if path_only == "/api/clear-log":
        acc.clear_logs()
        handler._json(200, {"ok": True})
        return True
    if path_only == "/api/end-account":
        ok, reason = end_account_for_submit(acc, notify_discord=notify, paths=ctx.paths)
        handler._json(200 if ok else 409, {"ok": ok, "id": acc.number, "state": acc.state, "reason": reason})
        return True
    if path_only == "/api/submit-one":
        ok, reason = submit_now(acc, notify_discord=notify, paths=ctx.paths)
        handler._json(200 if ok else 409, {"ok": ok, "id": acc.number, "state": acc.state, "reason": reason, "screenshot": acc.submitted_screenshot})
        return True
    return False


def handle_api_post(handler: Any, ctx: Any, path_only: str, payload: dict[str, Any]) -> bool:
    if host_is_external(handler):
        return False
    if _handle_auth_and_support_post(handler, ctx, path_only, payload):
        return True
    if _handle_admin_keys_and_updates_post(handler, ctx, path_only, payload):
        return True
    if path_only == "/api/settings":
        user = require_auth_user(handler, ctx.auth_service, handler._json, payload=payload)
        if not user:
            return True
        _apply_settings_post(handler, ctx, payload, bool(user.get("is_admin")))
        return True
    if _handle_account_ops_post(handler, ctx, path_only, payload):
        return True
    return False
