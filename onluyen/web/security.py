"""Web security helpers: headers, origin validation, token parsing, RBAC, and rate limiting."""

from __future__ import annotations

import errno
import hmac
import os
import re
import socket
import subprocess
import urllib.parse
from typing import Any, Callable

from onluyen.auth.users import AuthService
from onluyen.config import ConfigStore
from onluyen.utils.net import local_ipv4_addresses

_MOBILE_UA_RE = re.compile(
    r"Android|iPhone|iPad|iPod|Mobile|Windows Phone|webOS|BlackBerry|Opera Mini|IEMobile",
    re.I,
)


def is_web_hosted_mode() -> bool:
    return bool(str(os.environ.get("ONLUYEN_WEB_HOSTED", "")).strip().lower() in ("1", "true", "yes", "on"))


def is_mobile_request(user_agent: str) -> bool:
    return bool(_MOBILE_UA_RE.search(str(user_agent or "")))


def is_client_disconnect_error(exc: BaseException | None) -> bool:
    """True when the remote peer closed or aborted the HTTP socket."""
    if exc is None:
        return False
    if isinstance(exc, (ConnectionError, BrokenPipeError, TimeoutError, EOFError)):
        return True
    if isinstance(exc, OSError):
        if getattr(exc, "winerror", None) in (10053, 10054, 10057, 10058):
            return True
        if getattr(exc, "errno", None) in (
            errno.EPIPE,
            errno.ECONNRESET,
            errno.ECONNABORTED,
            getattr(errno, "ESHUTDOWN", -1),
        ):
            return True
    return False


def tailscale_dns_name() -> str:
    """Return this machine's Tailscale DNS name if the CLI is signed in."""
    candidates = [
        r"C:\Program Files\Tailscale\tailscale.exe",
        r"C:\Program Files (x86)\Tailscale\tailscale.exe",
        "tailscale",
    ]
    for exe in candidates:
        try:
            result = subprocess.run(
                [exe, "status", "--json"],
                capture_output=True,
                text=True,
                timeout=3,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if result.returncode != 0:
                continue
            import json

            data = json.loads(result.stdout or "{}")
            name = str((data.get("Self") or {}).get("DNSName") or "").strip().rstrip(".")
            if name:
                return name
        except Exception:
            continue
    return ""


def host_is_external(handler: Any) -> bool:
    """True when a request arrived via a public proxy/tunnel rather than loopback/LAN."""
    for name in ("X-Forwarded-For", "X-Real-Ip", "Tailscale-User-Login", "Tailscale-User-Name"):
        if handler.headers.get(name):
            return True
    raw = handler.headers.get("X-Forwarded-Host") or handler.headers.get("Host") or ""
    host = raw.split(",")[0].strip()
    if host.startswith("["):
        host = host[1 : host.find("]")] if "]" in host else host
    else:
        host = host.split(":")[0]
    host = host.lower().strip(".")
    if not host or host in ("127.0.0.1", "localhost", "::1"):
        return False
    try:
        if host in {str(ip).lower() for ip in local_ipv4_addresses()}:
            return False
    except OSError:
        pass
    hname = socket.gethostname().lower()
    if host in (hname, f"{hname}.local"):
        return False
    return True


def is_remote_client(handler: Any) -> bool:
    client_ip = str(handler.client_address[0] if getattr(handler, "client_address", None) else "")
    return client_ip not in ("127.0.0.1", "::1", "::ffff:127.0.0.1")


def is_trusted_extension_origin(handler: Any, path_only: str = "") -> bool:
    """Allow local browser extension calls strictly on loopback auth/widget endpoints."""
    if is_remote_client(handler) or host_is_external(handler):
        return False
    origin = str(handler.headers.get("Origin") or "").strip().lower()
    if not origin.startswith(("chrome-extension://", "extension://", "moz-extension://")):
        return False
    return path_only.startswith(("/api/auth/", "/api/license/", "/api/widget/"))


def same_origin(handler: Any) -> bool:
    """Enforce Same-Origin checks for browser POST requests from Origin or Referer."""
    host = (handler.headers.get("Host") or "").strip()
    origin = (handler.headers.get("Origin") or "").strip()
    referer = (handler.headers.get("Referer") or "").strip()
    if not origin and not referer:
        return True
    path_only = str(getattr(handler, "path", "") or "").split("?", 1)[0]
    if is_trusted_extension_origin(handler, path_only):
        return True
    target = origin or referer
    parsed = urllib.parse.urlparse(target)
    if parsed.scheme not in ("http", "https"):
        return False
    return not host or parsed.netloc == host


def security_headers(strict_script: bool = False) -> list[tuple[str, str]]:
    """Standard defensive HTTP response headers."""
    script_src = "script-src 'self'" if strict_script else "script-src 'self' 'unsafe-inline'"
    csp = (
        f"default-src 'self'; {script_src}; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; frame-ancestors 'self'"
    )
    return [
        ("X-Content-Type-Options", "nosniff"),
        ("X-Frame-Options", "SAMEORIGIN"),
        ("Referrer-Policy", "strict-origin-when-cross-origin"),
        ("Content-Security-Policy", csp),
    ]


def lan_authorized(handler: Any, config: ConfigStore) -> bool:
    """Check optional LAN access PIN when connecting from a non-loopback IP."""
    if not is_remote_client(handler):
        return True
    if is_web_hosted_mode():
        return True
    if not bool(config.get("lan_access_enabled")):
        return False
    pin = str(config.get_secret("lan_access_pin") or config.get("lan_access_pin") or "")
    if not pin:
        return False
    supplied = str(handler.headers.get("X-Dashboard-Key") or "")
    return bool(supplied) and hmac.compare_digest(supplied, pin)


def extract_auth_token(handler: Any, qs: dict[str, list[str]] | None = None) -> str:
    """Read Bearer header, HTTP-only session cookie, or query token (for EventSource)."""
    auth = str(handler.headers.get("Authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    cookie_hdr = str(handler.headers.get("Cookie") or "")
    if cookie_hdr:
        for part in cookie_hdr.split(";"):
            kv = part.strip()
            if kv.startswith("onluyen_session="):
                return urllib.parse.unquote(kv.split("=", 1)[1].strip())
    if qs and qs.get("token"):
        return str(qs["token"][0] or "").strip()
    return ""


def client_context(handler: Any, payload: dict[str, Any] | None = None) -> tuple[str, str, bool]:
    ua = str(handler.headers.get("User-Agent") or "")
    raw_mob = str(handler.headers.get("X-Client-Mobile") or "").strip().lower()
    is_mob = raw_mob in ("1", "true", "yes") or is_mobile_request(ua)
    hdr_dev = str(handler.headers.get("X-Device-Id") or "").strip()
    pay_dev = str(payload.get("device_id") or "").strip() if isinstance(payload, dict) else ""
    return (hdr_dev or pay_dev)[:64], ua, is_mob


def current_user(
    handler: Any,
    auth_service: AuthService,
    payload: dict[str, Any] | None = None,
    qs: dict[str, list[str]] | None = None,
) -> dict[str, Any] | None:
    token = extract_auth_token(handler, qs=qs)
    if not token:
        return None
    dev_id, ua, is_mob = client_context(handler, payload)
    user = auth_service.get_session_info(token, dev_id, ua, is_mob)
    if user:
        user["token"] = token
    return user


def require_auth_user(
    handler: Any,
    auth_service: AuthService,
    send_json: Callable[[int, dict[str, Any]], None],
    payload: dict[str, Any] | None = None,
    qs: dict[str, list[str]] | None = None,
) -> dict[str, Any] | None:
    user = current_user(handler, auth_service, payload=payload, qs=qs)
    if not user:
        send_json(401, {"ok": False, "code": "auth_required", "message": "Vui lòng đăng nhập tài khoản để sử dụng công cụ."})
        return None
    return user


def require_licensed_user(
    handler: Any,
    auth_service: AuthService,
    send_json: Callable[[int, dict[str, Any]], None],
    payload: dict[str, Any] | None = None,
    qs: dict[str, list[str]] | None = None,
) -> dict[str, Any] | None:
    user = require_auth_user(handler, auth_service, send_json, payload=payload, qs=qs)
    if not user:
        return None
    if user.get("is_admin"):
        return user
    lic = user.get("license") or {}
    if lic.get("deleted_by_admin"):
        send_json(
            403,
            {
                "ok": False,
                "code": "key_deleted",
                "message": "Key của bạn đã bị xóa bởi Admin: " + str(lic.get("delete_reason") or "Không có lý do cụ thể."),
                "delete_reason": str(lic.get("delete_reason") or ""),
            },
        )
        return None
    if not lic.get("active"):
        send_json(403, {"ok": False, "code": "license_required", "message": "Khóa sử dụng chưa kích hoạt hoặc đã hết hạn. Hãy nhập khóa hợp lệ!"})
        return None
    return user


def require_admin(
    handler: Any,
    auth_service: AuthService,
    send_json: Callable[[int, dict[str, Any]], None],
    payload: dict[str, Any] | None = None,
    qs: dict[str, list[str]] | None = None,
    message: str = "Chỉ tài khoản Admin mới có quyền thực hiện thao tác này.",
) -> dict[str, Any] | None:
    user = require_auth_user(handler, auth_service, send_json, payload=payload, qs=qs)
    if not user:
        return None
    if not user.get("is_admin"):
        send_json(403, {"ok": False, "code": "admin_required", "message": message})
        return None
    return user


def client_rate_key(handler: Any, prefix: str) -> str:
    ip = str(handler.client_address[0] if getattr(handler, "client_address", None) else "local")
    return f"{prefix}:{ip}"
