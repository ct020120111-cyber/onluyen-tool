"""CDP-compatible client backed by OnLuyen Studio's built-in Android WebView bridge.

Allows automated login, quiz solving, screenshots, and Web AI tabs directly inside the APK
without requiring Termux or an external Chromium binary.
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
import urllib.parse
from typing import Any

from ..utils.net import http_request


def bridge_base_url() -> str:
    return str(os.environ.get("ONLUYEN_WEBVIEW_BRIDGE_URL") or "").strip().rstrip("/")


def bridge_auth_token() -> str:
    return str(os.environ.get("ONLUYEN_WEBVIEW_BRIDGE_TOKEN") or "").strip()


def is_android_webview_bridge_available() -> bool:
    """Return True when running inside the Android APK with the embedded WebView bridge ready."""
    return bool(str(os.environ.get("ONLUYEN_ANDROID") or "").strip() == "1" and bridge_base_url() and bridge_auth_token())


def bridge_port() -> int:
    url = bridge_base_url()
    m = re.search(r":(\d+)(?:/|$)", url)
    return int(m.group(1)) if m else 0


def _bridge_call(path: str, payload: dict[str, Any] | None = None, method: str = "POST", timeout: float = 25.0) -> dict[str, Any]:
    base = bridge_base_url()
    tok = bridge_auth_token()
    if not base or not tok:
        raise RuntimeError("Embedded Android WebView bridge is not initialized.")
    headers = {"X-Bridge-Token": tok}
    resp = http_request(
        f"{base}{path}",
        method=method.upper(),
        headers=headers,
        json_body=payload if method.upper() == "POST" else None,
        timeout=timeout,
        retries=1,
    )
    raw = resp.body.decode("utf-8", errors="replace").strip()
    if not raw:
        return {}
    return json.loads(raw)


def _host_from_url(url: str) -> str:
    try:
        return (urllib.parse.urlparse(str(url or "")).hostname or "").lower()
    except Exception:
        return ""


class AndroidWebViewProc:
    """Minimal ``subprocess.Popen``-like handle for an embedded Android WebView tab."""

    def __init__(self, tab_id: str) -> None:
        self.tab_id = tab_id
        self.pid = -1
        self._closed = False

    def poll(self) -> int | None:
        return 0 if self._closed else None

    def terminate(self) -> None:
        if not self._closed:
            self._closed = True
            try:
                _bridge_call("/close", {"tab_id": self.tab_id}, timeout=5.0)
            except Exception:
                pass

    def kill(self) -> None:
        self.terminate()

    def wait(self, timeout: float | None = None) -> int:
        self.terminate()
        return 0


class AndroidWebViewCDP:
    """Drop-in replacement for :class:`onluyen.core.cdp.CDP` targeting an Android WebView tab."""

    is_android_webview = True

    def __init__(self, tab_id: str, target_host: str = "") -> None:
        self.tab_id = str(tab_id or "default")
        self.target_host = str(target_host or "").lower()
        self.port = bridge_port()
        self.ws_url = f"webview://{self.tab_id}"
        self.host = "127.0.0.1"
        self.path = f"/{self.tab_id}"
        self.events: list[dict[str, Any]] = []
        self.connected = True

    def connect(self, timeout: float = 10.0) -> None:
        _bridge_call("/health", method="GET", timeout=min(5.0, timeout))
        self.connected = True

    def close(self) -> None:
        self.connected = False
        try:
            _bridge_call("/close", {"tab_id": self.tab_id}, timeout=5.0)
        except Exception:
            pass

    def evaluate(self, expression: str, await_promise: bool = False, timeout: float = 20.0) -> Any:
        res = _bridge_call(
            "/eval",
            {
                "tab_id": self.tab_id,
                "expression": str(expression),
                "await_promise": bool(await_promise),
                "timeout_ms": max(1000, int(float(timeout) * 1000)),
            },
            timeout=float(timeout) + 5.0,
        )
        if not res.get("ok"):
            raise RuntimeError("JS: " + str(res.get("error") or "WebView eval failed")[:800])
        return res.get("value")

    def call(self, method: str, params: dict[str, Any] | None = None, timeout: float = 15.0) -> dict[str, Any]:
        p = params or {}
        if method == "Page.enable":
            return {}
        if method == "Page.navigate":
            return _bridge_call("/navigate", {"tab_id": self.tab_id, "url": str(p.get("url") or "")}, timeout=timeout)
        if method == "Page.bringToFront":
            return _bridge_call("/front", {"tab_id": self.tab_id}, timeout=timeout)
        if method == "Page.captureScreenshot":
            res = _bridge_call("/screenshot", {"tab_id": self.tab_id}, timeout=timeout)
            if not res.get("ok"):
                raise RuntimeError(str(res.get("error") or "Screenshot failed"))
            return {"data": str(res.get("data") or "")}
        if method == "Runtime.evaluate":
            val = self.evaluate(
                str(p.get("expression") or ""),
                await_promise=bool(p.get("awaitPromise")),
                timeout=timeout,
            )
            return {"result": {"type": "object", "value": val}}
        if method == "Input.dispatchMouseEvent":
            if str(p.get("type") or "") == "mousePressed":
                return _bridge_call(
                    "/click",
                    {
                        "tab_id": self.tab_id,
                        "x": float(p.get("x") or 0),
                        "y": float(p.get("y") or 0),
                        "from_view_pixels": False,
                    },
                    timeout=timeout,
                )
            return {}
        if method == "Input.insertText":
            return _bridge_call("/type", {"tab_id": self.tab_id, "text": str(p.get("text") or "")}, timeout=timeout)
        return {}

    def click(self, x: float, y: float) -> None:
        _bridge_call("/click", {"tab_id": self.tab_id, "x": float(x), "y": float(y)}, timeout=10.0)

    def type_text(self, text: str) -> None:
        _bridge_call("/type", {"tab_id": self.tab_id, "text": str(text)}, timeout=10.0)

    def screenshot(self) -> bytes:
        res = self.call("Page.captureScreenshot", {"format": "png"})
        raw_b64 = res.get("data") or ""
        if not raw_b64:
            raise RuntimeError("Screenshot data was empty")
        return base64.b64decode(raw_b64, validate=True)

    def navigate(self, url: str) -> dict[str, Any]:
        return self.call("Page.navigate", {"url": url})

    def wait_for(self, js_predicate: str, timeout: float = 10.0, interval: float = 0.25) -> Any:
        deadline = time.monotonic() + float(timeout)
        while time.monotonic() < deadline:
            if self.evaluate(js_predicate):
                return True
            time.sleep(interval)
        raise TimeoutError(f"Timed out waiting for JS predicate after {timeout}s")

    def reconnect_active_target(self) -> bool:
        try:
            _bridge_call("/health", method="GET", timeout=3.0)
            self.connected = True
            return True
        except Exception:
            return False


def open_webview_tab(tab_id: str, url: str) -> tuple[AndroidWebViewProc, int, AndroidWebViewCDP]:
    """Open or reuse a WebView tab through the Android loopback bridge."""
    _bridge_call("/open", {"tab_id": tab_id, "url": str(url or "")}, timeout=12.0)
    cdp = AndroidWebViewCDP(tab_id=tab_id, target_host=_host_from_url(url))
    return AndroidWebViewProc(tab_id=tab_id), bridge_port(), cdp


def list_webview_tabs() -> list[dict[str, Any]]:
    try:
        res = _bridge_call("/tabs", method="GET", timeout=5.0)
        return list(res.get("tabs") or [])
    except Exception:
        return []
