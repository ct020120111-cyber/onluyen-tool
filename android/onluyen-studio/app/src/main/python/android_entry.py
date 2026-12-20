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
    "started": False,
}


def start_server(home_dir: str, preferred_port: int = 8765) -> dict[str, Any]:
    """Start OnLuyen Studio HTTP/SSE & Discord services idempotently on 127.0.0.1."""
    with _LOCK:
        if _RUNNING_STATE["started"] and _RUNNING_STATE["server"] is not None:
            return {
                "ok": True,
                "port": int(_RUNNING_STATE["port"]),
                "already_running": True,
            }

        os.environ["ONLUYEN_HOME"] = home_dir
        os.environ["ONLUYEN_NO_VENV"] = "1"
        os.environ["ONLUYEN_ANDROID"] = "1"
        os.environ.setdefault("ONLUYEN_LOCAL_AUTH_ONLY", "0")

        try:
            import certifi

            ca_path = certifi.where()
            if ca_path:
                os.environ.setdefault("SSL_CERT_FILE", ca_path)
                os.environ.setdefault("REQUESTS_CA_BUNDLE", ca_path)
        except Exception:
            pass

        try:
            from onluyen.app import build_app_context
            from onluyen.discord import SnapshotLoop, is_discord_disabled
            from onluyen.utils.logging_setup import log_event
            from onluyen.web.server import DashboardServer

            enable_discord = not is_discord_disabled()
            ctx = build_app_context(enable_discord=enable_discord)

            server: DashboardServer | None = None
            try:
                server = DashboardServer("127.0.0.1", int(preferred_port), ctx)
            except OSError:
                server = DashboardServer("127.0.0.1", 0, ctx)

            server.start(daemon=True)

            if enable_discord:
                ctx.discord_sync.start()
                if ctx.discord_gateway is not None:
                    ctx.discord_gateway.start()
                snap_loop: SnapshotLoop | None = getattr(ctx, "_snapshot_loop", None)
                if snap_loop is not None:
                    snap_loop.start()

            log_event("SERVER", f"Android server listening on 127.0.0.1:{server.port}", paths=ctx.paths)
            _RUNNING_STATE.update(
                {
                    "server": server,
                    "ctx": ctx,
                    "port": int(server.port),
                    "error": "",
                    "started": True,
                }
            )
            return {"ok": True, "port": int(server.port)}
        except BaseException as exc:
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            tb = traceback.format_exc(limit=8).strip()
            msg = f"{type(exc).__name__}: {exc}"
            if tb:
                msg = f"{msg}\n{tb[-1200:]}"
            _RUNNING_STATE["error"] = msg
            return {"ok": False, "port": 0, "error": msg}


def start_server_json(home_dir: str, preferred_port: int = 8765) -> str:
    """JSON wrapper for Chaquopy Kotlin callers (avoids PyObject dict attribute lookup bug)."""
    return json.dumps(start_server(home_dir, preferred_port), ensure_ascii=False)


def get_server_port() -> int:
    return int(_RUNNING_STATE.get("port") or 0)


def get_last_error() -> str:
    return str(_RUNNING_STATE.get("error") or "")


def stop_server() -> None:
    with _LOCK:
        ctx = _RUNNING_STATE.get("ctx")
        server = _RUNNING_STATE.get("server")
        if ctx is not None:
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
