"""Unit tests for the embedded Android WebView CDP bridge fallback (no Termux/Chromium needed)."""

from __future__ import annotations

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

from onluyen.config import ConfigStore
from onluyen.core.account_worker import AccountSession, open_account_browser
from onluyen.core.browser import is_browser_automation_supported, launch_isolated_browser, terminate_process_tree
from onluyen.core.cdp import cdp_new_tab
from onluyen.utils.paths import build_paths

_TOKEN = "test-bridge-secret-123"


def _make_mock_bridge() -> tuple[HTTPServer, list[tuple[str, dict[str, Any]]]]:
    calls: list[tuple[str, dict[str, Any]]] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send(self, code: int, obj: dict[str, Any]) -> None:
            raw = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _check_auth(self) -> bool:
            if self.headers.get("X-Bridge-Token") != _TOKEN:
                self._send(403, {"ok": False, "error": "Forbidden"})
                return False
            return True

        def do_GET(self) -> None:  # noqa: N802
            if not self._check_auth():
                return
            calls.append((self.path, {}))
            if self.path == "/health":
                self._send(200, {"ok": True, "tabs": 1})
            elif self.path == "/tabs":
                self._send(200, {"ok": True, "tabs": [{"id": "t1", "url": "https://app.onluyen.vn"}]})
            else:
                self._send(404, {"ok": False})

        def do_POST(self) -> None:  # noqa: N802
            if not self._check_auth():
                return
            ln = int(self.headers.get("Content-Length") or "0")
            body = json.loads(self.rfile.read(ln).decode("utf-8")) if ln else {}
            calls.append((self.path, body))
            if self.path == "/eval":
                self._send(200, {"ok": True, "value": "EVAL_OK"})
            elif self.path == "/screenshot":
                self._send(200, {"ok": True, "data": base64.b64encode(b"\x89PNG").decode("ascii")})
            else:
                self._send(200, {"ok": True, "tab_id": body.get("tab_id", "default")})

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, calls


def test_android_webview_bridge_replaces_termux_chromium(tmp_path: Path, monkeypatch):
    srv, calls = _make_mock_bridge()
    port = srv.server_port
    try:
        monkeypatch.setenv("ONLUYEN_ANDROID", "1")
        monkeypatch.setenv("ONLUYEN_WEBVIEW_BRIDGE_URL", f"http://127.0.0.1:{port}")
        monkeypatch.setenv("ONLUYEN_WEBVIEW_BRIDGE_TOKEN", _TOKEN)
        monkeypatch.delenv("CHROME_BIN", raising=False)

        ok, msg, exe = is_browser_automation_supported()
        assert ok is True
        assert exe == "android-webview"
        assert "WebView" in msg

        paths = build_paths(root=tmp_path)
        paths.ensure_dirs()
        proc, bport, cdp = launch_isolated_browser("acc1", "https://app.onluyen.vn/", port=0, paths=paths)
        assert bport == port
        assert cdp.evaluate("1+1") == "EVAL_OK"
        assert cdp.screenshot() == b"\x89PNG"
        cdp.click(10, 20)
        cdp.type_text("hello")
        terminate_process_tree(proc)

        ai_tab = cdp_new_tab(port, "https://gemini.google.com/app")
        assert ai_tab is not None
        assert ai_tab.evaluate("document.title") == "EVAL_OK"
        ai_tab.close()

        cfg = ConfigStore(paths=paths)
        acc = AccountSession(1, config=cfg, paths=paths)
        acc_cdp, browser_name, acc_port, acc_proc = open_account_browser(acc, "https://app.onluyen.vn/", "student@edu.vn")
        assert browser_name == "android-webview"
        assert acc_port == port
        assert acc_cdp.evaluate("location.href") == "EVAL_OK"
        terminate_process_tree(acc_proc)

        seen_paths = {p for p, _ in calls}
        assert {"/open", "/eval", "/screenshot", "/click", "/type", "/close"}.issubset(seen_paths)
    finally:
        srv.shutdown()
        srv.server_close()
