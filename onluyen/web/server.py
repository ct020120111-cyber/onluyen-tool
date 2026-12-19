"""HTTP/1.1 ThreadingHTTPServer, SSE broadcaster, gzip response compression, and AppContext."""

from __future__ import annotations

import gzip
import json
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from onluyen.auth.users import AuthService
from onluyen.config import ConfigStore, get_config
from onluyen.core.account_worker import AccountRegistry, ThreadSupervisor
from onluyen.utils.logging_setup import log_event
from onluyen.utils.paths import AppPaths, get_paths
from onluyen.web.routes_api import handle_api_get, handle_api_post
from onluyen.web.routes_discord import (
    account_by_public_token,
    handle_discord_or_public_get,
    handle_discord_or_public_post,
)
from onluyen.web.routes_pages import handle_page_or_static_get
from onluyen.web.security import (
    host_is_external,
    is_client_disconnect_error,
    lan_authorized,
    require_licensed_user,
    same_origin,
    security_headers,
)

_COMPRESSIBLE_PREFIXES = ("text/", "application/javascript", "application/json", "application/manifest+json", "image/svg+xml")


@dataclass
class AppContext:
    """Shared dependency container passed cleanly into request handlers without globals."""

    paths: AppPaths
    config: ConfigStore
    auth_service: AuthService
    registry: AccountRegistry
    supervisor: ThreadSupervisor
    version: str = "3.0.0"
    discord_state_store: Any = None
    discord_client: Any = None
    discord_messenger: Any = None
    discord_sync: Any = None
    discord_executor: Any = None
    discord_gateway: Any = None
    update_manager: Any = None
    last_widget_seen_at: float = 0.0
    _sse_cond: threading.Condition = field(default_factory=threading.Condition, init=False, repr=False)
    _state_seq: int = field(default=0, init=False, repr=False)

    def notify_state_change(self, *_args: Any, **_kwargs: Any) -> None:
        with self._sse_cond:
            self._state_seq += 1
            self._sse_cond.notify_all()

    def account_by_public_token(self, token: str) -> Any:
        return account_by_public_token(self, token)

    def get_update_status(self) -> dict[str, Any]:
        if self.update_manager is not None:
            return self.update_manager.status()
        return {"current_version": self.version, "checking": False, "has_update": False}

    def check_update(self) -> dict[str, Any]:
        if self.update_manager is not None:
            return self.update_manager.check_for_update()
        return {"ok": False, "current_version": self.version, "message": "Cập nhật tự động chưa được kích hoạt."}

    def apply_update(self, force: bool = True) -> tuple[bool, str, dict[str, Any]]:
        if self.update_manager is not None:
            return self.update_manager.apply_update(force=force)
        return False, "Cập nhật tự động chưa được kích hoạt.", {}


def _make_handler_class(ctx: AppContext) -> type[BaseHTTPRequestHandler]:
    class DashboardRequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "OnLuyenStudio/3.0"

        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def _send(
            self,
            code: int,
            raw: bytes,
            ctype: str,
            extra_headers: list[tuple[str, str]] | None = None,
            strict_csp: bool = False,
        ) -> None:
            accepts_gzip = "gzip" in str(self.headers.get("Accept-Encoding") or "").lower()
            should_zip = accepts_gzip and len(raw) >= 512 and ctype.startswith(_COMPRESSIBLE_PREFIXES)
            payload = gzip.compress(raw, compresslevel=5) if should_zip else raw
            try:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(payload)))
                if should_zip:
                    self.send_header("Content-Encoding", "gzip")
                    self.send_header("Vary", "Accept-Encoding")
                for hk, hv in security_headers(strict_script=strict_csp):
                    self.send_header(hk, hv)
                if extra_headers:
                    for hk, hv in extra_headers:
                        self.send_header(hk, hv)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(payload)
            except BaseException as exc:
                if is_client_disconnect_error(exc):
                    return
                raise

        def _json(self, code: int, obj: Any, extra_headers: list[tuple[str, str]] | None = None) -> None:
            hdrs = [("Cache-Control", "no-store")]
            if extra_headers:
                hdrs.extend(extra_headers)
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self._send(code, raw, "application/json; charset=utf-8", extra_headers=hdrs)

        def _handle_sse(self, qs: dict[str, list[str]]) -> None:
            if not require_licensed_user(self, ctx.auth_service, self._json, qs=qs):
                return
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "keep-alive")
                self.send_header("X-Accel-Buffering", "no")
                for hk, hv in security_headers(strict_script=True):
                    self.send_header(hk, hv)
                self.end_headers()

                last_sig = ""
                stop_ev = getattr(self.server, "stop_event", None)
                while stop_ev is None or not stop_ev.is_set():
                    snaps = [a.snapshot() for a in ctx.registry.list_accounts()]
                    body = json.dumps({"accounts": snaps, "ts": time.time()}, ensure_ascii=False)
                    if body != last_sig:
                        last_sig = body
                        chunk = f"event: state\ndata: {body}\n\n".encode("utf-8")
                        self.wfile.write(chunk)
                        self.wfile.flush()
                    else:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                    with ctx._sse_cond:
                        ctx._sse_cond.wait(timeout=1.2)
            except BaseException as exc:
                if not is_client_disconnect_error(exc):
                    log_event("SERVER", "SSE stream closed", error=exc, paths=ctx.paths)
            self.close_connection = True

        def do_HEAD(self) -> None:
            self.do_GET()

        def do_GET(self) -> None:
            path_only = self.path.split("?", 1)[0]
            if path_only == "/favicon.ico":
                self._send(204, b"", "image/x-icon")
                return
            qs = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
            if host_is_external(self) and not (path_only.startswith("/a/") or path_only.startswith("/api/a/")) and path_only not in ("/healthz", "/health"):
                self._json(403, {"ok": False, "message": "Từ Internet chỉ mở được link /a/<token> của từng tài khoản."})
                return

            public_paths = (
                "/",
                "/sw.js",
                "/healthz",
                "/health",
                "/api/version",
                "/api/access-info",
                "/api/auth/me",
                "/api/auth/google/url",
                "/api/auth/google/poll",
                "/auth/google/callback",
                "/discord/qa",
                "/discord/ping-submit",
                "/discord/create-key",
                "/discord/approve-device",
                "/assets/astra-hero-login.jpg",
                "/assets/astra-hero-register.jpg",
            )
            is_static = path_only.startswith("/static/")
            is_public_tok = path_only.startswith("/a/") or path_only.startswith("/api/a/")
            if path_only not in public_paths and not is_static and not is_public_tok and not lan_authorized(self, ctx.config):
                self._json(401, {"ok": False, "message": "Cần mã PIN để truy cập dashboard qua mạng."})
                return

            if path_only == "/api/events":
                self._handle_sse(qs)
                return

            if handle_page_or_static_get(self, ctx, path_only, qs):
                return
            if handle_discord_or_public_get(self, ctx, path_only, qs):
                return
            if handle_api_get(self, ctx, path_only, qs):
                return
            self._json(404, {"ok": False, "message": "Not found."})

        def do_POST(self) -> None:
            path_only = self.path.split("?", 1)[0]
            if host_is_external(self) and not path_only.startswith("/api/a/"):
                self._json(403, {"ok": False, "message": "Từ Internet chỉ mở được link /a/<token> của từng tài khoản."})
                return
            if not path_only.startswith("/api/widget/") and not same_origin(self):
                self._json(403, {"ok": False, "message": "Local dashboard origin check failed."})
                return
            exempt_pin = (
                "/api/verify-access",
                "/api/auth/login",
                "/api/auth/register",
                "/api/discord/ping-submit",
                "/api/discord/create-key-action",
                "/api/discord/approve-device-action",
            )
            if path_only not in exempt_pin and not lan_authorized(self, ctx.config) and not path_only.startswith("/api/a/"):
                self._json(401, {"ok": False, "message": "Cần mã PIN để truy cập dashboard qua mạng."})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length < 2 or length > 2_097_152:
                    raise ValueError("Invalid Content-Length")
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
                if not isinstance(payload, dict):
                    raise ValueError("JSON body must be an object")
            except (ValueError, UnicodeDecodeError):
                self._json(400, {"ok": False, "message": "Invalid request."})
                return

            if handle_discord_or_public_post(self, ctx, path_only, payload):
                return
            if handle_api_post(self, ctx, path_only, payload):
                return
            self._json(404, {"ok": False, "message": "Not found."})

    return DashboardRequestHandler


class _InternalHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address: tuple[str, int], RequestHandlerClass: type[BaseHTTPRequestHandler]) -> None:
        self.stop_event = threading.Event()
        super().__init__(server_address, RequestHandlerClass)

    def handle_error(self, request: Any, client_address: Any) -> None:
        import sys

        _, exc, _ = sys.exc_info()
        if is_client_disconnect_error(exc):
            return
        super().handle_error(request, client_address)


class DashboardServer:
    """Lifecycle wrapper owning HTTP server thread, SSE wakeups, and clean teardown."""

    def __init__(self, host: str, port: int, ctx: AppContext) -> None:
        self.ctx = ctx
        handler_cls = _make_handler_class(ctx)
        self.httpd = _InternalHTTPServer((host, port), handler_cls)
        self.port = int(self.httpd.server_address[1])
        self.host = host
        self._thread: threading.Thread | None = None

    def start(self, daemon: bool = True) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self.httpd.serve_forever, name="dashboard-http", daemon=daemon)
        self._thread.start()

    def serve_forever(self) -> None:
        self.httpd.serve_forever()

    def shutdown(self, timeout: float = 5.0) -> None:
        self.httpd.stop_event.set()
        self.ctx.notify_state_change()
        try:
            self.httpd.shutdown()
        except Exception:
            pass
        try:
            self.httpd.server_close()
        except Exception:
            pass
        if self._thread and self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout=timeout)


def create_dashboard_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    ctx: AppContext | None = None,
    paths: AppPaths | None = None,
) -> DashboardServer:
    """Build or attach a ``DashboardServer`` bound to ``(host, port)``."""
    if ctx is None:
        p = paths or get_paths()
        cfg = get_config()
        auth = AuthService(config=cfg, paths=p)
        reg = AccountRegistry(config=cfg)
        sup = ThreadSupervisor(reg)
        ctx = AppContext(paths=p, config=cfg, auth_service=auth, registry=reg, supervisor=sup)
    return DashboardServer(host, port, ctx)
