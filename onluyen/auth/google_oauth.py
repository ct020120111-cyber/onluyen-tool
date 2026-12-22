"""Google OAuth 2.0 loopback authentication for OnLuyen Dashboard, Extensions, EXE, and Android APK."""

from __future__ import annotations

import os
import re
import secrets
import threading
import time
import urllib.parse
from typing import Any

from onluyen.config import SESSION_TTL_SECONDS, ConfigStore, get_config
from onluyen.utils.logging_setup import log_event
from onluyen.utils.net import NetError, http_get_json, http_request
from onluyen.utils.redact import register_secret

from .device import get_device_info
from .licenses import restore_user_license_from_registry, resume_paused_license_if_new_device, user_license_status
from .passwords import hash_password, token_digest

GOOGLE_AUTH_URI = "https://accounts.google.com/o/oauth2/auth"
GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URI = "https://www.googleapis.com/oauth2/v3/userinfo"
DEFAULT_REDIRECT_URI = "http://127.0.0.1:8765/auth/google/callback"

_OAUTH_XOR_KEY = bytes(
    [0x4E, 0x91, 0x2C, 0x7A, 0xB3, 0x15, 0x67, 0xD2, 0x39, 0x84, 0xF1, 0x0B, 0x5E, 0xA6, 0xC2, 0x18]
)
_OAUTH_CLIENT_ID_HEX = (
    "7da61542802051e100b7c63f7397f5297efd1c1bc12c52be4fb699606ac9a628"
    "77a54512c06751e14db587662a88a3683ee2021ddc7a00be5cf1826e2cc5ad76"
    "3af4420e9d7608bf"
)
_OAUTH_CLIENT_SECRET_HEX = "09de6f29e34d4a9141bcbd6666d7812111de4b3efa22319457eeb9400ac38d2a63fd42"

_STATE_LOCK = threading.RLock()
_PENDING_STATES: dict[str, dict[str, Any]] = {}
_EXT_TICKETS: dict[str, dict[str, Any]] = {}
_STATE_TTL_SECONDS = 600.0
_TICKET_TTL_SECONDS = 300.0


def _xor_decode(hex_str: str) -> str:
    try:
        raw = bytes.fromhex(hex_str)
        return bytes(b ^ _OAUTH_XOR_KEY[i % len(_OAUTH_XOR_KEY)] for i, b in enumerate(raw)).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return ""


def get_google_oauth_client(config: ConfigStore | None = None) -> tuple[str, str]:
    """Return ``(client_id, client_secret)`` from env, secrets store, or built-in encrypted fallback."""
    cfg = config or get_config()
    cid = (
        os.environ.get("ONLUYEN_GOOGLE_CLIENT_ID", "").strip()
        or str(cfg.get_secret("google_oauth_client_id", "") or "").strip()
        or _xor_decode(_OAUTH_CLIENT_ID_HEX)
    )
    csec = (
        os.environ.get("ONLUYEN_GOOGLE_CLIENT_SECRET", "").strip()
        or str(cfg.get_secret("google_oauth_client_secret", "") or "").strip()
        or _xor_decode(_OAUTH_CLIENT_SECRET_HEX)
    )
    if csec:
        register_secret(csec)
    return cid, csec


def _prune_locked(now: float) -> None:
    for k in [k for k, v in _PENDING_STATES.items() if float(v.get("exp") or 0) <= now]:
        _PENDING_STATES.pop(k, None)
    for k in [k for k, v in _EXT_TICKETS.items() if float(v.get("exp") or 0) <= now]:
        _EXT_TICKETS.pop(k, None)


def create_oauth_state(
    source: str = "web",
    ticket: str = "",
    redirect_uri: str = DEFAULT_REDIRECT_URI,
    return_origin: str = "",
) -> str:
    """Issue a short-lived anti-CSRF OAuth state token."""
    now = time.time()
    state = secrets.token_urlsafe(24)
    origin_clean = ""
    raw_origin = str(return_origin or "").strip()
    if raw_origin:
        parsed = urllib.parse.urlsplit(raw_origin)
        if parsed.scheme in ("http", "https") and parsed.netloc:
            origin_clean = f"{parsed.scheme}://{parsed.netloc}"
    with _STATE_LOCK:
        _prune_locked(now)
        _PENDING_STATES[state] = {
            "source": str(source or "web")[:32],
            "ticket": str(ticket or "")[:96],
            "redirect_uri": str(redirect_uri or DEFAULT_REDIRECT_URI),
            "return_origin": origin_clean,
            "exp": now + _STATE_TTL_SECONDS,
        }
    return state


def consume_oauth_state(state: str) -> dict[str, Any] | None:
    """Validate and consume a pending OAuth state token once."""
    s = str(state or "").strip()
    if not s:
        return None
    now = time.time()
    with _STATE_LOCK:
        _prune_locked(now)
        entry = _PENDING_STATES.pop(s, None)
        if not entry or float(entry.get("exp") or 0) <= now:
            return None
        return entry


def store_ext_ticket(ticket: str, token: str, user: dict[str, Any]) -> None:
    """Store a short-lived session handoff for extension / desktop polling."""
    t = str(ticket or "").strip()
    if len(t) < 8:
        return
    now = time.time()
    with _STATE_LOCK:
        _prune_locked(now)
        _EXT_TICKETS[t] = {
            "token": token,
            "user": dict(user),
            "exp": now + _TICKET_TTL_SECONDS,
        }


def consume_ext_ticket(ticket: str) -> dict[str, Any] | None:
    """Consume a stored extension auth ticket once."""
    t = str(ticket or "").strip()
    if not t:
        return None
    now = time.time()
    with _STATE_LOCK:
        _prune_locked(now)
        rec = _EXT_TICKETS.pop(t, None)
        if not rec or float(rec.get("exp") or 0) <= now:
            return None
        return rec


def build_google_authorize_url(
    state: str,
    redirect_uri: str = DEFAULT_REDIRECT_URI,
    config: ConfigStore | None = None,
) -> str:
    """Build the Google OAuth 2.0 consent URL."""
    cid, _ = get_google_oauth_client(config)
    params = {
        "client_id": cid,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "access_type": "online",
        "prompt": "select_account",
        "state": state,
    }
    return f"{GOOGLE_AUTH_URI}?{urllib.parse.urlencode(params)}"


def exchange_code_for_profile(
    code: str,
    redirect_uri: str = DEFAULT_REDIRECT_URI,
    config: ConfigStore | None = None,
) -> dict[str, Any]:
    """Exchange Google authorization code for token and fetch verified OpenID profile."""
    cid, csec = get_google_oauth_client(config)
    if not cid or not csec:
        raise ValueError("Chưa cấu hình Google OAuth Client ID/Secret.")
    body = urllib.parse.urlencode(
        {
            "code": str(code or "").strip(),
            "client_id": cid,
            "client_secret": csec,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        }
    ).encode("utf-8")
    try:
        tok_resp = http_request(
            GOOGLE_TOKEN_URI,
            method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data=body,
            timeout=15.0,
            retries=1,
        )
        tok_data = tok_resp.json()
    except (NetError, OSError, ValueError) as exc:
        raise ValueError(f"Không trao đổi được mã Google OAuth: {exc}") from exc

    access_token = str(tok_data.get("access_token") or "").strip()
    if not access_token:
        raise ValueError(str(tok_data.get("error_description") or tok_data.get("error") or "Thiếu access_token Google."))

    register_secret(access_token)
    try:
        profile = http_get_json(
            GOOGLE_USERINFO_URI,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=15.0,
        )
    except (NetError, OSError, ValueError) as exc:
        raise ValueError(f"Không đọc được hồ sơ Google: {exc}") from exc

    if not isinstance(profile, dict) or not profile.get("sub") or not profile.get("email"):
        raise ValueError("Tài khoản Google không cung cấp email hoặc mã định danh hợp lệ.")
    return profile


def perform_google_login(
    auth_service: Any,
    google_sub: str,
    email: str,
    name: str = "",
    picture: str = "",
    client_device_id: str = "",
    user_agent: str = "",
    client_mobile: bool = False,
) -> tuple[bool, str, dict[str, Any] | None]:
    """Sign in or auto-register a tool user verified by Google OAuth 2.0."""
    from .users import DEFAULT_ADMIN_USERNAME, clean_text

    sub_clean = clean_text(google_sub)[:128]
    email_clean = clean_text(email)[:120].lower()
    name_clean = clean_text(name)[:80]
    pic_clean = str(picture or "").strip()[:300]
    if not sub_clean or not email_clean or "@" not in email_clean:
        return False, "Thông tin tài khoản Google không hợp lệ.", None

    device_info = get_device_info(client_device_id, user_agent, client_mobile, paths=auth_service.paths)
    auth_service._trigger_sync(False, True)
    local_part_hint = email_clean.split("@", 1)[0]
    auth_service._pull_key_vault(local_part_hint, min_interval_sec=0.0, target_email=email_clean)

    now = time.time()
    now_str = time.strftime("%H:%M:%S %d/%m/%Y", time.localtime(now))
    is_new_user = False
    attached_activated = False
    resumed = False

    with auth_service._lock:
        data = auth_service.load_auth()
        users = data["users"]
        matched_key: str | None = None

        # 1. Exact Google `sub` match first
        for uk, u in users.items():
            if str(u.get("google_sub") or "").strip() == sub_clean:
                matched_key = uk
                break

        # 2. Link existing non-admin account with identical email (or username == email)
        if matched_key is None:
            for uk, u in users.items():
                if uk == DEFAULT_ADMIN_USERNAME.casefold():
                    continue
                u_email = str(u.get("email") or "").strip().lower()
                u_name = str(u.get("username") or "").strip().lower()
                if u_email == email_clean or uk == email_clean or u_name == email_clean:
                    matched_key = uk
                    break

        if matched_key is not None:
            user = users[matched_key]
            if str(user.get("status") or "active") in ("locked", "revoked"):
                return False, "Tài khoản này đã bị khóa hoặc thu hồi quyền sử dụng.", None
            user["google_sub"] = sub_clean
            user["email"] = email_clean
            if name_clean:
                user["google_name"] = name_clean
            if pic_clean:
                user["picture"] = pic_clean
            if not user.get("auth_provider"):
                user["auth_provider"] = "hybrid"
        else:
            is_new_user = True
            base = re.sub(r"[^a-zA-Z0-9._-]", "", local_part_hint)[:40]
            if len(base) < 3 or base.casefold() == DEFAULT_ADMIN_USERNAME.casefold():
                base = f"gg_{base or 'user'}"
            uname = base
            idx = 1
            while uname.casefold() in users or uname.casefold() == DEFAULT_ADMIN_USERNAME.casefold():
                idx += 1
                uname = f"{base[:36]}_{idx}"
            matched_key = uname.casefold()
            user = {
                "username": uname,
                "password_hash": hash_password(secrets.token_urlsafe(24)),
                "role": "user",
                "status": "active",
                "created_at": now,
                "created_at_str": now_str,
                "updated_at": now,
                "last_login_at": now,
                "last_login_at_str": now_str,
                "device": device_info,
                "license": {},
                "email": email_clean,
                "google_sub": sub_clean,
                "google_name": name_clean,
                "picture": pic_clean,
                "auth_provider": "google",
                "recovery_password": "(Google OAuth)",
            }
            users[matched_key] = user

        token = secrets.token_urlsafe(32)
        tok_hash = token_digest(token)
        is_admin = matched_key == DEFAULT_ADMIN_USERNAME.casefold() and user.get("role") == "admin"
        data["sessions"][tok_hash] = {
            "username": matched_key,
            "created_at": now,
            "expires_at": now + SESSION_TTL_SECONDS,
            "last_seen_at": now,
            "is_admin": is_admin,
            "device_id": device_info["device_id"],
        }
        if len(data["sessions"]) > 60:
            oldest = sorted(
                data["sessions"].items(),
                key=lambda kv: kv[1].get("last_seen_at", kv[1].get("created_at", 0)),
            )[:-40]
            for k, _ in oldest:
                data["sessions"].pop(k, None)

        user["last_login_at"] = now
        user["last_login_at_str"] = now_str
        user["device"] = device_info
        user["updated_at"] = now
        auth_service.save_auth(data)

    # Pull vault specifically for the matched/new Google user (works on clients without VAULT_ADMIN_SECRET).
    auth_service._pull_key_vault(matched_key, min_interval_sec=0.0, target_email=email_clean)

    with auth_service._lock:
        data = auth_service.load_auth()
        user = data["users"][matched_key]
        restored = restore_user_license_from_registry(data, user, matched_key)
        resumed = resume_paused_license_if_new_device(data, user, device_info)
        attached_activated = auth_service._activate_attached_license(data, user, matched_key, device_info, now)
        if restored or resumed or attached_activated:
            auth_service.save_auth(data)
        lic = user_license_status(user, device_info["device_id"], data)

    auth_service._trigger_sync(True, False)
    if attached_activated or bool((user.get("license") or {}).get("key")):
        auth_service._push_key_vault(user, matched_key)
    if is_new_user:
        auth_service._notify_discord(
            "registration",
            {
                "username": user["username"],
                "password": "(Đăng ký qua Google)",
                "email": email_clean,
                "device": device_info,
            },
        )
    auth_service._notify_discord(
        "login",
        {
            "username": user["username"],
            "role": user.get("role", "user"),
            "device": device_info,
            "license": lic,
        },
    )
    if attached_activated:
        auth_service._notify_discord(
            "license",
            {
                "username": user["username"],
                "license": lic,
                "device": device_info,
            },
        )
    log_event("LOGIN", f"Google OAuth login ok user={user['username']} new={is_new_user}", paths=auth_service.paths)
    msg = (
        "Đã chuyển thiết bị thành công và tiếp tục đếm ngược thời gian khóa!"
        if resumed
        else ("Tạo tài khoản và đăng nhập Google thành công!" if is_new_user else "Đăng nhập bằng Google thành công!")
    )
    return True, msg, {
        "token": token,
        "username": user["username"],
        "username_key": matched_key,
        "role": user.get("role", "user"),
        "email": email_clean,
        "picture": str(user.get("picture") or ""),
        "auth_provider": str(user.get("auth_provider") or "google"),
        "status": user.get("status", "active"),
        "is_admin": is_admin,
        "device": device_info,
        "license": lic,
    }
