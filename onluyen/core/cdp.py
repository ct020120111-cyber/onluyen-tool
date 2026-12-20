"""Unified Chrome DevTools Protocol (CDP) WebSocket client with timeouts and reattach.

Public interface:
- ``CDPTransportError``
- ``CDP(ws_url, timeout=15.0)``: ``connect``, ``call``, ``evaluate``, ``click``, ``type_text``,
  ``screenshot``, ``navigate``, ``wait_for``, ``reconnect_active_target``, ``close``.
- ``cdp_read(cdp, expression, timeout=20.0)``
- ``cdp_new_tab(port, url)``, ``dispatch_mouse_click(cdp, x, y)``, ``http_json(url, timeout=3.0)``
"""

from __future__ import annotations

import base64
import json
import os
import re
import socket
import struct
import threading
import time
import urllib.parse
from typing import Any

from ..utils.net import http_get_json, http_request


class CDPTransportError(ConnectionError):
    """Browser socket dropped; failed state-mutating command is never replayed blindly."""


def http_json(url: str, timeout: float = 3.0) -> Any:
    """Fetch JSON over local loopback CDP HTTP endpoint."""
    return http_get_json(url, timeout=timeout, retries=1)


def _host_from_url(url: object) -> str:
    match = re.match(r"https?://([^/:?#]+)", str(url or ""), re.IGNORECASE)
    return match.group(1).lower() if match else ""


def _cdp_host_matches(expected: str, actual: str) -> bool:
    expected, actual = (expected or "").lower(), (actual or "").lower()
    if not expected or not actual:
        return False
    if "onluyen.vn" in expected:
        return actual.endswith("onluyen.vn")
    if "gemini.google.com" in expected:
        return actual.endswith("google.com")
    if expected == "chatgpt.com" or expected.endswith(".chatgpt.com"):
        return actual == "chatgpt.com" or actual.endswith(".chatgpt.com") or actual == "chat.openai.com"
    return actual == expected or actual.endswith("." + expected)


class CDP:
    """Serialized RFC-6455 WebSocket client for one Chromium page target."""

    def __init__(self, ws_url: str) -> None:
        self.ws_url = ws_url
        m = re.match(r"ws://([^/:]+):(\d+)(/.*)", ws_url)
        if not m:
            raise ValueError(f"Invalid CDP WebSocket URL: {ws_url}")
        self.host, self.port, self.path = m.group(1), int(m.group(2)), m.group(3)
        self.sock: socket.socket | None = None
        self.next_id = 0
        self._io_lock = threading.RLock()
        self.target_host = ""
        self.events: list[dict[str, Any]] = []

    def connect(self, timeout: float = 10.0) -> None:
        self.close()
        self.sock = socket.create_connection((self.host, self.port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (
            f"GET {self.path} HTTP/1.1\r\n"
            f"Host: {self.host}:{self.port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        ).encode()
        self.sock.sendall(req)
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("CDP handshake closed prematurely")
            data += chunk
        if b" 101 " not in data.split(b"\r\n", 1)[0]:
            raise RuntimeError("CDP WebSocket handshake failed")

    def _send_frame(self, payload: str) -> None:
        if self.sock is None:
            raise ConnectionError("CDP socket not connected")
        raw = payload.encode("utf-8")
        mk = os.urandom(4)
        length = len(raw)
        if length < 126:
            hdr = bytes([0x81, 0x80 | length])
        elif length < 65536:
            hdr = bytes([0x81, 0x80 | 126]) + struct.pack("!H", length)
        else:
            hdr = bytes([0x81, 0x80 | 127]) + struct.pack("!Q", length)
        masked = bytes(b ^ mk[i % 4] for i, b in enumerate(raw))
        self.sock.sendall(hdr + mk + masked)

    def _recv_exact(self, n: int) -> bytes:
        assert self.sock is not None
        out = b""
        while len(out) < n:
            chunk = self.sock.recv(n - len(out))
            if not chunk:
                raise ConnectionError("CDP WebSocket disconnected")
            out += chunk
        return out

    def _recv_frame(self) -> tuple[int, bytes]:
        f2 = self._recv_exact(2)
        op = f2[0] & 0x0F
        length = f2[1] & 0x7F
        masked = f2[1] & 0x80
        if length == 126:
            length = struct.unpack("!H", self._recv_exact(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", self._recv_exact(8))[0]
        mask_key = self._recv_exact(4) if masked else None
        payload = self._recv_exact(length) if length else b""
        if masked and mask_key:
            payload = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))
        return op, payload

    def _send_control(self, op: int, payload: bytes = b"") -> None:
        if self.sock is None:
            return
        mk = os.urandom(4)
        masked = bytes(b ^ mk[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(bytes([0x80 | op, 0x80 | len(payload)]) + mk + masked)

    def recv_message(self) -> str:
        chunks: list[bytes] = []
        while True:
            op, payload = self._recv_frame()
            if op == 0x9:
                self._send_control(0xA, payload)
                continue
            if op == 0x8:
                raise ConnectionError("CDP WebSocket closed")
            if op in (0x1, 0x0):
                chunks.append(payload)
                return b"".join(chunks).decode("utf-8", errors="replace")

    def call(self, method: str, params: dict[str, Any] | None = None, timeout: float = 15.0) -> dict[str, Any]:
        with self._io_lock:
            return self._call_unlocked(method, params=params, timeout=timeout)

    def _call_unlocked(self, method: str, params: dict[str, Any] | None = None, timeout: float = 15.0) -> dict[str, Any]:
        self.next_id += 1
        ident = self.next_id
        try:
            if self.sock is None:
                self.connect()
            assert self.sock is not None
            self.sock.settimeout(float(timeout))
            self._send_frame(json.dumps({"id": ident, "method": method, "params": params or {}}, ensure_ascii=False))
            while True:
                msg = json.loads(self.recv_message())
                if "id" not in msg:
                    self.events.append(msg)
                    del self.events[:-100]
                    continue
                if msg.get("id") == ident:
                    if "error" in msg:
                        raise RuntimeError(f"CDP {method}: {msg['error']}")
                    return msg.get("result", {})
        except (OSError, ConnectionError, TimeoutError) as exc:
            self.close()
            try:
                reconnected = self.reconnect_active_target() if self.target_host else False
                if not reconnected:
                    self.connect()
            except Exception as rec_exc:
                raise CDPTransportError(
                    f"CDP connection lost during {method}; reconnect failed: {rec_exc}"
                ) from exc
            raise CDPTransportError(
                f"CDP connection lost during {method}; target reconnected. Command was not replayed."
            ) from exc

    def evaluate(self, expression: str, await_promise: bool = False, timeout: float = 20.0) -> Any:
        result = self.call(
            "Runtime.evaluate",
            {"expression": expression, "returnByValue": True, "awaitPromise": await_promise, "userGesture": True},
            timeout=timeout,
        )
        if "exceptionDetails" in result:
            raise RuntimeError("JS: " + json.dumps(result["exceptionDetails"], ensure_ascii=False)[:800])
        return result.get("result", {}).get("value")

    def click(self, x: float, y: float) -> None:
        dispatch_mouse_click(self, x, y)

    def type_text(self, text: str) -> None:
        self.call("Input.insertText", {"text": str(text)})

    def screenshot(self) -> bytes:
        res = self.call(
            "Page.captureScreenshot",
            {"format": "png", "fromSurface": True, "captureBeyondViewport": False},
        )
        raw_b64 = res.get("data") or ""
        if not raw_b64:
            raise RuntimeError("Screenshot data was empty")
        return base64.b64decode(raw_b64, validate=True)

    def navigate(self, url: str) -> dict[str, Any]:
        return self.call("Page.navigate", {"url": url})

    def wait_for(self, js_predicate: str, timeout: float = 10.0, interval: float = 0.25) -> Any:
        deadline = time.monotonic() + float(timeout)
        while time.monotonic() < deadline:
            res = self.evaluate(js_predicate)
            if res:
                return res
            time.sleep(interval)
        raise TimeoutError(f"Timed out waiting for JS predicate after {timeout}s")

    def reconnect_active_target(self) -> bool:
        if not self.target_host:
            return False
        tabs = http_json(f"http://127.0.0.1:{self.port}/json/list", timeout=2.0)
        matches = [
            tab
            for tab in (tabs or [])
            if tab.get("type") == "page"
            and tab.get("webSocketDebuggerUrl")
            and _cdp_host_matches(self.target_host, _host_from_url(tab.get("url") or ""))
        ]
        if not matches:
            return False
        expected = self.target_host
        matches.sort(key=lambda tab: _host_from_url(tab.get("url") or "") != expected)
        self.ws_url = matches[0]["webSocketDebuggerUrl"]
        m = re.match(r"ws://([^/:]+):(\d+)(/.*)", self.ws_url)
        if not m:
            return False
        self.host, self.port, self.path = m.group(1), int(m.group(2)), m.group(3)
        self.connect()
        return True

    def close(self) -> None:
        sock, self.sock = self.sock, None
        try:
            if sock:
                sock.close()
        except OSError:
            pass


def dispatch_mouse_click(cdp: CDP, x: float, y: float) -> None:
    """Dispatch real mouse movement, press, and release via CDP Input domain."""
    cdp.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": float(x), "y": float(y)})
    time.sleep(0.03)
    cdp.call(
        "Input.dispatchMouseEvent",
        {"type": "mousePressed", "x": float(x), "y": float(y), "button": "left", "buttons": 1, "clickCount": 1},
    )
    time.sleep(0.05)
    cdp.call(
        "Input.dispatchMouseEvent",
        {"type": "mouseReleased", "x": float(x), "y": float(y), "button": "left", "buttons": 0, "clickCount": 1},
    )


def cdp_read(cdp: CDP, expression: str, timeout: float = 20.0) -> Any:
    """Retry ONLY read-only ``Runtime.evaluate`` once after automatic target reattachment."""
    try:
        return cdp.evaluate(expression, timeout=timeout)
    except CDPTransportError:
        return cdp.evaluate(expression, timeout=timeout)


def cdp_new_tab(port: int, url: str) -> CDP | None:
    """Open a new tab via Chromium remote debugging HTTP endpoint (or Android WebView bridge)."""
    from .android_webview_cdp import bridge_port, is_android_webview_bridge_available, open_webview_tab

    if is_android_webview_bridge_available() and (not port or int(port) == bridge_port()):
        try:
            _proc, _bp, wv_cdp = open_webview_tab(f"webai_{int(time.time() * 1000)}", url)
            return wv_cdp  # type: ignore[return-value]
        except Exception:
            return None
    endpoint = f"http://127.0.0.1:{int(port)}/json/new?{urllib.parse.quote(url, safe='')}"
    for method in ("PUT", "GET"):
        try:
            resp = http_request(endpoint, method=method, timeout=5.0, retries=1)
            info = resp.json()
            ws = info.get("webSocketDebuggerUrl")
            if ws:
                cdp = CDP(ws)
                cdp.target_host = _host_from_url(url or info.get("url") or "")
                cdp.connect()
                return cdp
        except Exception:
            continue
    return None


def pick_target_tab(port: int, preferred_host: str = "onluyen.vn") -> dict[str, Any]:
    """Select the preferred page target from a running Chromium DevTools port."""
    tabs = http_json(f"http://127.0.0.1:{int(port)}/json/list", timeout=2.0) or []
    pages = [t for t in tabs if isinstance(t, dict) and t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
    if not pages:
        raise RuntimeError(f"No debuggable page target on CDP port {port}")
    for tab in pages:
        if preferred_host and preferred_host in str(tab.get("url") or "").lower():
            return tab
    return pages[0]


def connect_browser_port(port: int, preferred_host: str = "onluyen.vn") -> CDP | None:
    """Best-effort attach to an existing Chromium debug port and enable Page domain."""
    try:
        tab = pick_target_tab(port, preferred_host=preferred_host)
        cdp = CDP(tab["webSocketDebuggerUrl"])
        cdp.target_host = _host_from_url(str(tab.get("url") or ""))
        cdp.connect()
        cdp.call("Page.enable")
        return cdp
    except Exception:
        return None


def prepare_background_page(cdp: CDP) -> None:
    """Keep OnLuyen page timers active and prevent visibility throttling."""
    try:
        cdp.evaluate(
            "try{Object.defineProperty(document,'hidden',{get:()=>false,configurable:true});"
            "Object.defineProperty(document,'visibilityState',{get:()=>'visible',configurable:true});}catch(_){}"
        )
    except Exception:
        pass


def bring_tab_to_front(cdp: CDP) -> None:
    """Bring the attached target tab to the foreground via CDP Page domain."""
    cdp.call("Page.bringToFront", {})
