"""Discord Gateway WebSocket listener with heartbeat, catch-up, slash & button routing."""

from __future__ import annotations

import base64
import json
import os
import socket
import ssl
import struct
import threading
import time
from typing import Any

from onluyen.discord.channels import (
    auto_map_guild_channels,
    bot_invite_url,
    get_bot_token_source,
    is_discord_disabled,
    listen_channels,
    strip_accents,
)
from onluyen.utils.net import NetError, _default_ssl_context
from onluyen.discord.commands import (
    build_help_payload,
    map_interaction_action,
    map_slash_action,
    register_commands,
)
from onluyen.discord.components import (
    DiscordActionExecutor,
    defer_interaction,
    format_qa_for_discord,
    format_stats_for_discord,
    identity_is_admin,
    reply_interaction,
    run_queued_interaction,
)
from onluyen.discord.prefix import parse_prefix_command, resolve_discord_account
from onluyen.utils.logging_setup import log_event


def _ws_encode_frame(obj: dict[str, Any]) -> bytes:
    raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    mk = os.urandom(4)
    length = len(raw)
    if length < 126:
        hdr = bytes([0x81, 0x80 | length])
    elif length < 65536:
        hdr = bytes([0x81, 0x80 | 126]) + struct.pack("!H", length)
    else:
        hdr = bytes([0x81, 0x80 | 127]) + struct.pack("!Q", length)
    masked = bytes(b ^ mk[i % 4] for i, b in enumerate(raw))
    return hdr + mk + masked


class _WsCloseError(ConnectionError):
    """Structured WebSocket close frame error preserving Discord close code and reason."""

    def __init__(self, code: int = 0, reason: str = "") -> None:
        self.code = int(code or 0)
        self.reason = str(reason or "").strip()
        msg = f"WS closed ({self.code})" + (f": {self.reason}" if self.reason else "")
        super().__init__(msg)


def _gateway_ssl_context() -> ssl.SSLContext:
    """Build TLS context preferring certifi CA bundle (safe on Android/Chaquopy)."""
    ctx = _default_ssl_context()
    return ctx if ctx is not None else ssl.create_default_context()


def _ws_read_frame(sock: Any, ws_send: Any) -> dict[str, Any]:
    def rex(n: int) -> bytes:
        out = b""
        while len(out) < n:
            c = sock.recv(n - len(out))
            if not c:
                raise ConnectionError("WS EOF")
            out += c
        return out

    while True:
        f2 = rex(2)
        op = f2[0] & 0x0F
        length = f2[1] & 0x7F
        mk = f2[1] & 0x80
        if length == 126:
            length = struct.unpack("!H", rex(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", rex(8))[0]
        mask = rex(4) if mk else None
        payload = rex(length) if length else b""
        if mk and mask:
            payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        if op == 0x9:
            ws_send_pong = bytes([0x8A, 0x80 | len(payload)]) + (mk2 := os.urandom(4)) + bytes(b ^ mk2[i % 4] for i, b in enumerate(payload))
            ws_send(raw_bytes=ws_send_pong)
            continue
        if op == 0x8:
            code = struct.unpack("!H", payload[:2])[0] if len(payload) >= 2 else 0
            reason = payload[2:].decode("utf-8", errors="replace") if len(payload) > 2 else ""
            raise _WsCloseError(code, reason)
        if op in (0x1, 0x0):
            return json.loads(payload.decode("utf-8"))


class DiscordGatewayService:
    """Manages Discord WebSocket connection, dispatch, slash interactions, and clean shutdown."""

    def __init__(
        self,
        executor: DiscordActionExecutor,
        gateway_host: str = "gateway.discord.gg",
        gateway_port: int = 443,
        use_tls: bool = True,
        key_vault: Any = None,
    ) -> None:
        self.executor = executor
        self.client = executor.client
        self.config = executor.config
        self.key_vault = key_vault
        self.gateway_host = gateway_host
        self.gateway_port = int(gateway_port)
        self.use_tls = use_tls
        self._stop = threading.Event()
        self._reconnect = threading.Event()
        self._thread: threading.Thread | None = None
        self._active_sock: Any = None
        self._warned: dict[str, float] = {}
        self._status_lock = threading.Lock()
        self._force_no_content_intent = False
        self._status: dict[str, Any] = {
            "state": "idle",
            "bot_username": "",
            "bot_id": "",
            "guilds_count": 0,
            "content_intent": False,
            "token_source": "none",
            "last_error": "",
            "last_close_code": 0,
            "connected_at": 0.0,
            "updated_at": time.time(),
        }

    def _set_status(self, **kwargs: Any) -> None:
        with self._status_lock:
            self._status.update(kwargs)
            self._status["updated_at"] = time.time()

    def status_snapshot(self) -> dict[str, Any]:
        with self._status_lock:
            snap = dict(self._status)
        snap["token_source"] = get_bot_token_source(self.config)
        snap["thread_alive"] = bool(self._thread and self._thread.is_alive())
        return snap

    def request_reconnect(self) -> None:
        """Wake the gateway loop and force an immediate reconnect (e.g. after saving a new token)."""
        self._force_no_content_intent = False
        self._warned.clear()
        self.client.clear_token_cache()
        self._set_status(state="connecting", last_error="", last_close_code=0)
        self._reconnect.set()
        sock = self._active_sock
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        if not (self._thread and self._thread.is_alive()) and not is_discord_disabled():
            self.start()

    def _wait_or_reconnect(self, seconds: float) -> bool:
        """Wait up to ``seconds`` unless stopping or reconnect requested. Return True if stopping."""
        deadline = time.time() + max(0.05, float(seconds))
        while not self._stop.is_set():
            if self._reconnect.is_set():
                self._reconnect.clear()
                return False
            rem = deadline - time.time()
            if rem <= 0:
                return False
            self._stop.wait(min(0.4, rem))
        return True

    def _log_rate_limited(self, key: str, message: str, cooldown: float = 120.0, error: Exception | None = None) -> None:
        now = time.time()
        if now - self._warned.get(key, 0.0) >= cooldown:
            self._warned[key] = now
            log_event("DISCORD", message, error=error, paths=self.config.paths)

    def start(self) -> None:
        if is_discord_disabled():
            self._set_status(state="disabled", last_error="ONLUYEN_DISABLE_DISCORD đang bật.")
            log_event("DISCORD", "Disabled via ONLUYEN_DISABLE_DISCORD", paths=self.config.paths)
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._reconnect.clear()
        self._thread = threading.Thread(target=self._run_loop, name="discord-gateway", daemon=True)
        self._thread.start()
        threading.Thread(target=self._boot_recover, name="discord-boot-recover", daemon=True).start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._reconnect.set()
        sock = self._active_sock
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        self._set_status(state="idle")

    def _boot_recover(self) -> None:
        if self._stop.wait(2.0):
            return
        try:
            self.executor.command_queue.replay_pending(self.executor.apply_queued)
        except Exception as exc:
            log_event("DISCORD", "Command replay failed", error=exc, paths=self.config.paths)
        tok = self.client.token()
        cid = str(self.config.get("discord_channel_id") or "").strip()
        if cid and tok:
            self.executor.command_queue.catchup_channel(cid, tok, self.client, self.executor.registry, self.executor.apply_queued)

    def _connect_ws(self) -> Any:
        raw_sock = socket.create_connection((self.gateway_host, self.gateway_port), timeout=15.0)
        sock: Any = _gateway_ssl_context().wrap_socket(raw_sock, server_hostname=self.gateway_host) if self.use_tls else raw_sock
        ws_key = base64.b64encode(os.urandom(16)).decode()
        req = (
            f"GET /?v=10&encoding=json HTTP/1.1\r\nHost: {self.gateway_host}\r\n"
            f"Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {ws_key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        ).encode("ascii")
        sock.sendall(req)
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                raise ConnectionError("Gateway closed during handshake")
            buf += chunk
        status_line = buf.split(b"\r\n", 1)[0].decode("latin-1", errors="replace").strip()
        if " 101" not in status_line:
            sock.close()
            raise ConnectionError(f"Gateway handshake failed: {status_line[:120]}")
        sock.settimeout(60.0)
        return sock

    def _run_loop(self) -> None:
        while not self._stop.is_set():
            self._reconnect.clear()
            token = self.client.token()
            if not token:
                self._set_status(state="waiting_token", last_error="Chưa có Discord Bot Token.", last_close_code=0)
                self._log_rate_limited("tok", "Bot token missing; gateway waiting", cooldown=300.0)
                if self._wait_or_reconnect(3.0):
                    break
                continue
            self._set_status(state="connecting", token_source=get_bot_token_source(self.config))
            # Verify token quickly via REST so invalid/revoked tokens report a clear 401 right away.
            if self.use_tls:
                try:
                    me = self.client.request("GET", "/users/@me", None, token, timeout=10.0) or {}
                    if isinstance(me, dict) and me.get("username"):
                        self._set_status(bot_username=str(me.get("username") or ""), bot_id=str(me.get("id") or ""))
                except NetError as exc:
                    if exc.status == 401:
                        from .channels import mark_bot_token_dead

                        if mark_bot_token_dead(token, self.config):
                            self.client.clear_token_cache(token)
                            self._log_rate_limited(
                                "auth401_fallback",
                                "Token Bot Discord cũ bị 401 — tự động chuyển sang token mặc định mới nhất.",
                                cooldown=30.0,
                            )
                            if self._wait_or_reconnect(1.0):
                                break
                            continue
                        err_msg = (
                            "Token Bot Discord không hợp lệ hoặc đã bị thu hồi (HTTP 401). "
                            "Hãy tạo token mới trong Discord Developer Portal và dán vào Cài đặt → Discord Bot Token."
                        )
                        self._set_status(state="auth_failed", last_error=err_msg, last_close_code=4004, guilds_count=0)
                        self._log_rate_limited("auth401", err_msg, cooldown=180.0)
                        self.client.clear_token_cache(token)
                        if self._wait_or_reconnect(60.0):
                            break
                        continue
                    self._log_rate_limited("rest_probe", f"REST probe failed (HTTP {exc.status}): {exc}", cooldown=60.0)
                except OSError as exc:
                    self._log_rate_limited("rest_net", f"REST probe network error: {type(exc).__name__}: {exc}", cooldown=60.0)

            content_intent = (not self._force_no_content_intent) and self.client.message_content_enabled(token)
            if not self.client.guild_ids(token):
                inv = bot_invite_url(token)
                if inv:
                    self._log_rate_limited("inv", f"Bot not in guilds; invite={inv}", cooldown=600.0)
            sock = None
            hb_stop = threading.Event()
            try:
                sock = self._connect_ws()
                self._active_sock = sock
                ws_lock = threading.Lock()

                def ws_send(obj: dict[str, Any] | None = None, raw_bytes: bytes | None = None) -> None:
                    data = raw_bytes if raw_bytes is not None else _ws_encode_frame(obj or {})
                    with ws_lock:
                        sock.sendall(data)

                hello = _ws_read_frame(sock, ws_send)
                hb_interval = max(10.0, float((hello.get("d") or {}).get("heartbeat_interval", 41250)) / 1000.0)
                seq: list[Any] = [None]

                def heartbeat() -> None:
                    while not hb_stop.wait(hb_interval) and not self._stop.is_set():
                        try:
                            ws_send({"op": 1, "d": seq[0]})
                        except Exception:
                            break

                threading.Thread(target=heartbeat, name="discord-heartbeat", daemon=True).start()
                ws_send(
                    {
                        "op": 2,
                        "d": {
                            "token": token,
                            "intents": (1 << 9) | ((1 << 15) if content_intent else 0),
                            "properties": {"os": "windows" if os.name == "nt" else "linux", "browser": "onluyen", "device": "onluyen"},
                        },
                    }
                )
                for cid in sorted(listen_channels(self.config)):
                    threading.Thread(
                        target=self.executor.command_queue.catchup_channel,
                        args=(cid, token, self.client, self.executor.registry, self.executor.apply_queued),
                        name="discord-catchup",
                        daemon=True,
                    ).start()

                while not self._stop.is_set() and not self._reconnect.is_set():
                    if self.client.token() != token:
                        break
                    pkt = _ws_read_frame(sock, ws_send)
                    if pkt.get("s") is not None:
                        seq[0] = pkt["s"]
                    op = pkt.get("op")
                    if op == 11:
                        continue
                    if op == 1:
                        ws_send({"op": 1, "d": seq[0]})
                        continue
                    if op == 7:
                        log_event("DISCORD", "Gateway requested reconnect (op 7)", paths=self.config.paths)
                        break
                    if op == 9:
                        log_event("DISCORD", "Gateway invalid session (op 9); re-identifying", paths=self.config.paths)
                        break
                    self.dispatch_event(pkt.get("t") or "", pkt.get("d") or {}, token, content_intent=content_intent)
            except _WsCloseError as exc:
                if self._stop.is_set() or self._reconnect.is_set():
                    continue
                if exc.code == 4004:
                    err_msg = (
                        "Token Bot Discord bị từ chối khi kết nối Gateway (4004 Authentication failed). "
                        "Hãy dán token mới trong Cài đặt → Discord Bot Token."
                    )
                    self._set_status(state="auth_failed", last_error=err_msg, last_close_code=4004)
                    self._log_rate_limited("ws4004", err_msg, cooldown=180.0)
                    self.client.clear_token_cache(token)
                    if self._wait_or_reconnect(60.0):
                        break
                elif exc.code == 4014:
                    self._force_no_content_intent = True
                    err_msg = "Thiếu quyền Message Content Intent (4014). Đang kết nối lại ở chế độ Slash Command."
                    self._set_status(state="intent_error", last_error=err_msg, last_close_code=4014)
                    self._log_rate_limited("ws4014", err_msg, cooldown=120.0)
                    if self._wait_or_reconnect(3.0):
                        break
                else:
                    self._set_status(state="error", last_error=str(exc), last_close_code=exc.code)
                    self._log_rate_limited(f"ws{exc.code}", f"Gateway closed: {exc}", cooldown=60.0)
                    if self._wait_or_reconnect(5.0):
                        break
            except Exception as exc:
                if not self._stop.is_set() and not self._reconnect.is_set():
                    self._set_status(state="error", last_error=f"{type(exc).__name__}: {str(exc)[:180]}")
                    self._log_rate_limited("ws_err", f"Gateway error: {type(exc).__name__}: {exc}", cooldown=60.0)
                    if self._wait_or_reconnect(5.0):
                        break
            finally:
                hb_stop.set()
                self._active_sock = None
                if sock is not None:
                    try:
                        sock.close()
                    except OSError:
                        pass

    def dispatch_event(self, event_type: str, data: dict[str, Any], token: str, content_intent: bool = False) -> None:
        """Process a single parsed Gateway dispatch frame (extracted for deterministic unit tests)."""
        if event_type == "READY":
            user_obj = data.get("user") or {}
            bot_user = str(user_obj.get("username") or "bot")
            bot_id = str(user_obj.get("id") or "")
            guilds_cnt = len(data.get("guilds") or [])
            self._set_status(
                state="connected",
                bot_username=bot_user,
                bot_id=bot_id,
                guilds_count=guilds_cnt,
                content_intent=bool(content_intent),
                last_error="",
                last_close_code=0,
                connected_at=time.time(),
            )
            log_event("DISCORD", f"Gateway READY as {bot_user}; guilds={guilds_cnt}", paths=self.config.paths)
            threading.Thread(target=self._on_ready_sync, args=(token,), daemon=True).start()
        elif event_type == "GUILD_CREATE":
            self.client.clear_guild_cache(str(data.get("id") or ""))
            threading.Thread(target=self._on_ready_sync, args=(token,), daemon=True).start()
        elif event_type == "MESSAGE_CREATE":
            self._handle_message(data, token)
        elif event_type == "INTERACTION_CREATE" and data.get("type") in (2, 3, 5):
            self._handle_interaction(data, token)

    def _on_ready_sync(self, token: str) -> None:
        auto_map_guild_channels(self.client, token, force=False)
        register_commands(self.client, token)
        try:
            if self.key_vault is not None:
                self.key_vault.sync_into_auth_service(self.executor.auth_service, push_all_local=True)
            else:
                from onluyen.discord.key_vault import DiscordKeyVault

                kv = DiscordKeyVault(self.client, self.executor.messenger)
                kv.sync_into_auth_service(self.executor.auth_service, push_all_local=True)
        except Exception as exc:
            log_event("DISCORD", "Key vault startup sync failed", error=exc, paths=self.config.paths)

    def _handle_message(self, d: dict[str, Any], token: str) -> None:
        author = d.get("author") or {}
        if author.get("bot"):
            return
        content = str(d.get("content") or "").strip()
        allowed = listen_channels(self.config)
        word_norm = strip_accents(content[1:].split(None, 1)[0]).lower() if content.startswith("!") and len(content) > 1 else ""
        always = word_norm in ("datkenh", "xemkenh", "chuanhoa", "tudongkenh", "autokenh", "trogiup", "help")
        if allowed and not always and str(d.get("channel_id") or "") not in allowed:
            return
        mid = str(d.get("id") or "")
        self.executor.command_queue.record_seen_message(str(d.get("channel_id") or ""), mid)
        parsed = parse_prefix_command(content, self.executor.registry, config=self.config)
        if not parsed:
            return
        parsed.setdefault("payload", {})["channel_id"] = str(d.get("channel_id") or "")
        who = author.get("global_name") or author.get("username") or "Discord User"
        if not identity_is_admin(d, self.client):
            try:
                self.client.request(
                    "POST",
                    f"/channels/{d['channel_id']}/messages",
                    {"content": "⛔ Chỉ tài khoản có role **admin** mới được điều khiển tool.", "message_reference": {"message_id": d["id"]}},
                    token,
                )
            except Exception:
                pass
            return
        entry, created = self.executor.command_queue.enqueue(parsed["action"], parsed.get("payload"), by=who, source="discord", dedupe_key=f"msg:{mid}")
        ok, msg = self.executor.apply_queued(entry) if created else (True, "Lệnh này đã được xử lý trước đó.")
        try:
            self.client.request(
                "POST",
                f"/channels/{d['channel_id']}/messages",
                {"content": (("✅ " if ok else "❌ ") + msg)[:1950], "message_reference": {"message_id": d["id"]}},
                token,
            )
        except Exception:
            pass

    def _handle_interaction(self, d: dict[str, Any], token: str) -> None:
        data_obj = d.get("data") or {}
        user_obj = (d.get("member") or {}).get("user") or d.get("user") or {}
        who = user_obj.get("global_name") or user_obj.get("username") or "Discord User"
        uid = user_obj.get("id")
        who_tag = f"<@{uid}> ({who})" if uid else who
        if not identity_is_admin(d, self.client):
            reply_interaction(self.client, d, {"content": "⛔ Chỉ tài khoản có role **admin** mới được điều khiển tool."})
            return
        if d.get("type") == 2:
            slash_name = str(data_obj.get("name") or "")
            slash_opts = data_obj.get("options") or []
            if slash_name in ("help", "tro_giup"):
                hc = next((str(o.get("value") or "") for o in slash_opts if isinstance(o, dict) and o.get("name") in ("command", "lenh")), "")
                reply_interaction(self.client, d, build_help_payload(hc))
                return
            cmd, cmd_payload = map_slash_action(
                slash_name, slash_opts, lambda u: resolve_discord_account(u, self.executor.registry, self.config)
            )
            if isinstance(cmd_payload, dict) and not cmd_payload.get("channel_id"):
                cmd_payload["channel_id"] = str(d.get("channel_id") or "")
            if not cmd:
                reply_interaction(self.client, d, {"content": "❌ Lệnh không hợp lệ. Dùng `/tro_giup` để xem danh sách."})
                return
            defer_interaction(self.client, d)
            threading.Thread(target=run_queued_interaction, args=(self.executor, d, cmd, cmd_payload, who_tag), daemon=True).start()
            return
        cid = str(data_obj.get("custom_id") or "")
        act = map_interaction_action(cid, data_obj.get("values") or [])
        if act:
            defer_interaction(self.client, d)
            threading.Thread(target=run_queued_interaction, args=(self.executor, d, act[0], act[1], who_tag), daemon=True).start()
            return
        reply_text = "Đã xử lý."
        if cid.startswith("qa:"):
            reply_text = format_qa_for_discord(self.executor.registry.get(int(cid.split(":", 1)[1])))
        elif cid.startswith("acc_stats:"):
            reply_text = format_stats_for_discord(self.executor.registry, int(cid.split(":", 1)[1]))
        elif cid.startswith("ping_submit:"):
            _, reply_text, _ = self.executor.handle_ping_submit(int(cid.split(":", 1)[1]), pinged_by=who_tag, source="discord")
        elif cid.startswith("confirm_rukya:"):
            _, reply_text, _ = self.executor.confirm_request(account_id=int(cid.split(":", 1)[1]), confirmed_by=who_tag)
        reply_interaction(self.client, d, {"content": reply_text[:1950]})
