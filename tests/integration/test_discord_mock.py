"""Integration tests against a local fake Discord REST API server (no live Discord network)."""

from __future__ import annotations

import base64
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from onluyen.auth.users import AuthService
from onluyen.config import ConfigStore
from onluyen.core.account_worker import AccountRegistry, ThreadSupervisor
from onluyen.discord import (
    ChannelMessenger,
    DiscordActionExecutor,
    DiscordAuthNotifier,
    DiscordCommandQueue,
    DiscordGatewayService,
    DiscordRestClient,
    DiscordStateStore,
    DiscordSyncWorker,
    SnapshotLoop,
    auto_map_guild_channels,
    register_commands,
)
from onluyen.utils.paths import build_paths

_FAKE_TOKEN = base64.b64encode(b"123456789012345678").decode("ascii").rstrip("=") + ".fake.signature"


class _FakeDiscordHandler(BaseHTTPRequestHandler):
    requests_log: list[tuple[str, str, bytes]] = []
    messages_in_channel: list[dict] = []
    rate_limit_next = False
    next_msg_id = 5000

    def _reply(self, code: int, body: object, headers: dict[str, str] | None = None) -> None:
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        self.requests_log.append(("GET", self.path, b""))
        if self.path == "/api/v10/users/@me/guilds":
            self._reply(200, [{"id": "9001"}])
        elif self.path == "/api/v10/applications/@me":
            self._reply(200, {"flags": 1 << 15})
        elif self.path == "/api/v10/guilds/9001":
            self._reply(200, {"owner_id": "111"})
        elif self.path == "/api/v10/guilds/9001/roles":
            self._reply(200, [{"id": "r1", "name": "Admin", "permissions": "8"}])
        elif self.path == "/api/v10/guilds/9001/channels":
            self._reply(200, [
                {"id": "100000000000000001", "name": "thông-báo-bot-làm-bài", "type": 0},
                {"id": "100000000000000002", "name": "đăng-nhập", "type": 0},
                {"id": "100000000000000003", "name": "user-pass", "type": 0},
                {"id": "100000000000000099", "name": "mua-key", "type": 0},
                {"id": "100000000000000004", "name": "key", "type": 0},
                {"id": "100000000000000005", "name": "tài-khoản", "type": 0},
                {"id": "100000000000000006", "name": "đăng-xuất", "type": 0},
                {"id": "100000000000000007", "name": "yêu-cầu-key", "type": 0},
                {"id": "100000000000000008", "name": "key-đã-kích-hoạt", "type": 0},
                {"id": "100000000000000009", "name": "chuyển-thiết-bị", "type": 0},
                {"id": "100000000000000010", "name": "command", "type": 0},
                {"id": "100000000000000011", "name": "chat-tổng", "type": 0},
            ])
        elif "/messages" in self.path:
            cid = self.path.split("/channels/", 1)[1].split("/", 1)[0] if "/channels/" in self.path else ""
            msgs = [
                m for m in _FakeDiscordHandler.messages_in_channel
                if not m.get("channel_id") or m.get("channel_id") == cid
            ]
            self._reply(200, msgs)
        else:
            self._reply(200, {})

    def do_PUT(self) -> None:
        ln = int(self.headers.get("Content-Length") or "0")
        raw = self.rfile.read(ln) if ln else b""
        self.requests_log.append(("PUT", self.path, raw))
        self._reply(200, json.loads(raw.decode("utf-8") or "[]"))

    def do_POST(self) -> None:
        ln = int(self.headers.get("Content-Length") or "0")
        raw = self.rfile.read(ln) if ln else b""
        if _FakeDiscordHandler.rate_limit_next:
            _FakeDiscordHandler.rate_limit_next = False
            self._reply(429, {"message": "rate limited"}, headers={"Retry-After": "0.05"})
            return
        self.requests_log.append(("POST", self.path, raw))
        if self.path.endswith("/messages"):
            _FakeDiscordHandler.next_msg_id += 1
            mid = str(_FakeDiscordHandler.next_msg_id)
            if self.headers.get("Content-Type", "").startswith("application/json"):
                body = json.loads(raw.decode("utf-8"))
                body["id"] = mid
                body["channel_id"] = self.path.split("/channels/", 1)[1].split("/", 1)[0] if "/channels/" in self.path else ""
                body["author"] = {"id": "123456789012345678", "bot": True}
                _FakeDiscordHandler.messages_in_channel.insert(0, body)
            self._reply(200, {"id": mid})
            return
        self._reply(204, {})

    def do_PATCH(self) -> None:
        ln = int(self.headers.get("Content-Length") or "0")
        raw = self.rfile.read(ln) if ln else b""
        self.requests_log.append(("PATCH", self.path, raw))
        mid = self.path.rsplit("/", 1)[-1]
        self._reply(200, {"id": mid})

    def do_DELETE(self) -> None:
        self.requests_log.append(("DELETE", self.path, b""))
        self._reply(204, {})

    def log_message(self, format: str, *args: object) -> None:
        return


class TestDiscordMockIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self._prev_disable_discord = os.environ.get("ONLUYEN_DISABLE_DISCORD")
        os.environ.pop("ONLUYEN_DISABLE_DISCORD", None)
        _FakeDiscordHandler.requests_log = []
        _FakeDiscordHandler.messages_in_channel = []
        _FakeDiscordHandler.rate_limit_next = False
        self.server = HTTPServer(("127.0.0.1", 0), _FakeDiscordHandler)
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        if self._prev_disable_discord is None:
            os.environ.pop("ONLUYEN_DISABLE_DISCORD", None)
        else:
            os.environ["ONLUYEN_DISABLE_DISCORD"] = self._prev_disable_discord

    def _build_stack(self, tmp: str):
        paths = build_paths(Path(tmp))
        cfg = ConfigStore(paths=paths)
        cfg.set_secret("discord_bot_token", _FAKE_TOKEN)
        cfg.update({"discord_notify_enabled": True, "discord_channel_id": "100000000000000001"})
        auth = AuthService(config=cfg, paths=paths)
        reg = AccountRegistry(config=cfg)
        sup = ThreadSupervisor(reg)
        client = DiscordRestClient(config=cfg, api_base=f"http://127.0.0.1:{self.port}/api/v10")
        state_store = DiscordStateStore(paths=paths)
        messenger = ChannelMessenger(client, state_store)
        auth_notifier = DiscordAuthNotifier(messenger)
        auth.set_discord_notifier(auth_notifier.notify)
        sync_worker = DiscordSyncWorker(reg, messenger, config=cfg)
        queue = DiscordCommandQueue(paths=paths)
        executor = DiscordActionExecutor(reg, sup, auth, client, messenger, state_store, sync_worker, queue)
        return cfg, auth, reg, client, messenger, auth_notifier, sync_worker, executor

    def test_automap_register_upsert_standardize_and_429(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg, auth, reg, client, messenger, _auth_notifier, sync_worker, executor = self._build_stack(tmp)
            # Simulate stale IDs from an old server; force=False must replace them automatically.
            cfg.update({"discord_channels": {"key": "999999999999999999", "tiendo": "888888888888888888"}})
            ok_map, _msg, mapped = auto_map_guild_channels(client, force=False)
            self.assertTrue(ok_map)
            self.assertEqual(mapped.get("tiendo"), "100000000000000001")
            self.assertEqual(mapped.get("danhsach"), "100000000000000003")
            self.assertEqual(mapped.get("key"), "100000000000000004")
            self.assertEqual(mapped.get("dangky"), "100000000000000005")
            self.assertEqual(mapped.get("hotro"), "100000000000000011")

            self.assertTrue(register_commands(client, force=True))
            put_paths = [p for m, p, _ in _FakeDiscordHandler.requests_log if m == "PUT"]
            self.assertIn("/api/v10/applications/123456789012345678/commands", put_paths)
            self.assertIn("/api/v10/applications/123456789012345678/guilds/9001/commands", put_paths)

            # First push creates via POST (with 429 retry handled cleanly); second edits via PATCH
            _FakeDiscordHandler.rate_limit_next = True
            with patch("onluyen.utils.net.time.sleep", return_value=None):
                ok1, mode1 = sync_worker.push_account(reg.list_accounts()[0], event="running")
                ok2, mode2 = sync_worker.push_account(reg.list_accounts()[0], event="finished")
            self.assertTrue(ok1 and ok2)
            self.assertEqual(mode1, "bot_sent")
            self.assertEqual(mode2, "bot_edited")

            # Duplicate login embeds standardization deletes duplicates
            _FakeDiscordHandler.messages_in_channel.extend([
                {"id": "801", "author": {"id": "123456789012345678", "bot": True}, "embeds": [{"footer": {"text": "[id:dangnhap:auth:u1]"}}]},
                {"id": "802", "author": {"id": "123456789012345678", "bot": True}, "embeds": [{"footer": {"text": "[id:dangnhap:auth:u1]"}}]},
            ])
            ok_std, std_msg = messenger.standardize_channel(channel_id="100000000000000002")
            self.assertTrue(ok_std)
            self.assertIn("dọn **1**", std_msg)
            self.assertTrue(any(m == "DELETE" and p.endswith("/802") for m, p, _ in _FakeDiscordHandler.requests_log))

            # Snapshot Excel multipart upload
            snap_loop = SnapshotLoop(reg, auth, client, config=cfg)
            ok_x, info_x = snap_loop.send_snapshot(force=True, reason="test")
            self.assertTrue(ok_x)
            self.assertEqual(info_x, "sent_xlsx")

    def test_gateway_dispatch_rbac_slash_and_prefix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _cfg, _auth, _reg, _client, _messenger, _auth_notifier, _sync, executor = self._build_stack(tmp)
            gw = DiscordGatewayService(executor)

            # Non-admin user (uid 999, no permissions) rejected cleanly
            gw.dispatch_event(
                "MESSAGE_CREATE",
                {
                    "id": "7001",
                    "channel_id": "100000000000000001",
                    "guild_id": "9001",
                    "content": "!trangthai",
                    "author": {"id": "999", "username": "guest", "bot": False},
                    "member": {"permissions": "0", "roles": []},
                },
                _FAKE_TOKEN,
            )
            last_post = [raw for m, p, raw in _FakeDiscordHandler.requests_log if m == "POST" and p.endswith("/messages")][-1]
            self.assertIn("Chỉ tài khoản có role **admin**", json.loads(last_post.decode("utf-8"))["content"])

            # Guild owner uid=111 runs !trangthai and /tro_giup
            gw.dispatch_event(
                "MESSAGE_CREATE",
                {
                    "id": "7002",
                    "channel_id": "100000000000000001",
                    "guild_id": "9001",
                    "content": "!trangthai",
                    "author": {"id": "111", "username": "owner", "bot": False},
                    "member": {"permissions": "8", "roles": []},
                },
                _FAKE_TOKEN,
            )
            ok_post = [raw for m, p, raw in _FakeDiscordHandler.requests_log if m == "POST" and p.endswith("/messages")][-1]
            self.assertIn("Trạng thái tool", json.loads(ok_post.decode("utf-8"))["content"])

            gw.dispatch_event(
                "INTERACTION_CREATE",
                {
                    "id": "int_1",
                    "token": "tok_1",
                    "type": 2,
                    "guild_id": "9001",
                    "channel_id": "100000000000000001",
                    "member": {"user": {"id": "111", "username": "owner"}, "permissions": "8", "roles": []},
                    "data": {"name": "tro_giup", "options": []},
                },
                _FAKE_TOKEN,
            )
            cb_post = [raw for m, p, raw in _FakeDiscordHandler.requests_log if m == "POST" and "/callbacks" not in p and p.endswith("/callback")][-1]
            self.assertIn("55 lệnh", cb_post.decode("utf-8"))

    def test_auth_lifecycle_sends_discord_category_notices(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg, auth, _reg, client, _messenger, auth_notifier, _sync, _executor = self._build_stack(tmp)
            auto_map_guild_channels(client, force=True)
            _FakeDiscordHandler.requests_log.clear()

            ok_reg, _m_reg, reg_res = auth.register_user("student9", "Pass1234!", email="s9@example.com")
            self.assertTrue(ok_reg and reg_res)
            tok = reg_res["token"]

            ok_req, _m_req, _req_entry = auth.request_license_key(tok)
            self.assertTrue(ok_req)

            dyn = auth.get_dynamic_key()["key"]
            ok_act, _m_act, _lic = auth.activate_license_key(tok, dyn)
            self.assertTrue(ok_act)

            ok_dev, _m_dev, _dev = auth.request_device_change(tok)
            self.assertTrue(ok_dev)

            auth.logout_user(tok)
            ok_log, _m_log, _lres = auth.login_user("student9", "Pass1234!")
            self.assertTrue(ok_log)

            ok_del, _m_del, _dres = auth.admin_delete_license("student9", reason="test cleanup")
            self.assertTrue(ok_del)
            auth_notifier.flush(timeout=4.0)

            posted_channels = [
                p.split("/channels/")[1].split("/")[0]
                for m, p, _raw in _FakeDiscordHandler.requests_log
                if m == "POST" and "/channels/" in p and p.endswith("/messages")
            ]
            # dangky(5), yeucaukey(7), keydakichhoat(8), chuyenthietbi(9), dangxuat(6), dangnhap(2), key(4)
            for expected_cid in (
                "100000000000000005",
                "100000000000000007",
                "100000000000000008",
                "100000000000000009",
                "100000000000000006",
                "100000000000000002",
                "100000000000000004",
            ):
                self.assertIn(expected_cid, posted_channels)


if __name__ == "__main__":
    unittest.main()
