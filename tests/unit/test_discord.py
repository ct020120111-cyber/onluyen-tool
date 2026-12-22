"""Unit tests for Discord 55 slash commands, category mapping, prefix parser, queue, and security."""

from __future__ import annotations

import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from onluyen.config import ConfigStore
from onluyen.core.account_worker import AccountRegistry
from onluyen.discord import (
    CHANNEL_CATEGORIES,
    COMMAND_MAP,
    SLASH_COMMANDS,
    DiscordCommandQueue,
    build_command_payloads,
    build_help_payload,
    get_bot_token,
    map_interaction_action,
    map_slash_action,
    normalize_discord_category,
    parse_prefix_command,
)
from onluyen.utils.paths import build_paths


class TestDiscordUnits(unittest.TestCase):
    def test_exactly_55_unique_slash_commands(self) -> None:
        self.assertEqual(len(SLASH_COMMANDS), 55)
        names = [c["name"] for c in SLASH_COMMANDS]
        self.assertEqual(len(set(names)), 55)
        self.assertIn("thong_ke", COMMAND_MAP)
        self.assertIn("xoa_key", COMMAND_MAP)
        self.assertIn("dat_kenh", COMMAND_MAP)
        payloads = build_command_payloads()
        self.assertEqual(len(payloads), 55)
        for p in payloads:
            self.assertLessEqual(len(p["description"]), 100)
            self.assertEqual(p["type"], 1)

    def test_help_payload_single_and_overview(self) -> None:
        overview = build_help_payload()
        self.assertIn("55 lệnh", overview["embeds"][0]["title"])
        single = build_help_payload("start")  # legacy alias maps to bat_dau
        self.assertEqual(single["embeds"][0]["title"], "/bat_dau")

    def test_12_channel_categories_and_normalization(self) -> None:
        self.assertEqual(len(CHANNEL_CATEGORIES), 12)
        self.assertEqual(normalize_discord_category("tiến độ"), "tiendo")
        self.assertEqual(normalize_discord_category("dang_nhap"), "dangnhap")
        self.assertEqual(normalize_discord_category("user-pass"), "danhsach")
        self.assertEqual(normalize_discord_category("kho key"), "luukey")
        self.assertEqual(normalize_discord_category("all"), "all")
        self.assertEqual(normalize_discord_category("unknown_cat_xyz"), "")

    def test_prefix_command_parser_and_slash_mapper(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = build_paths(Path(tmp))
            cfg = ConfigStore(paths=paths)
            reg = AccountRegistry(config=cfg)
            acc = reg.list_accounts()[0]
            acc.display_name = "Hoang Minh"
            acc.username = "minh123@edu.vn"

            self.assertEqual(parse_prefix_command("!trangthai", reg)["action"], "status")
            self.assertEqual(parse_prefix_command("!xoakey khach1 Het han", reg), {"action": "user_delete_key", "payload": {"username": "khach1", "reason": "Het han"}})
            self.assertEqual(parse_prefix_command("!batdau minh", reg)["payload"]["account_id"], 1)
            self.assertEqual(parse_prefix_command("!capkey 1 72", reg), {"action": "grant_key", "payload": {"account_id": 1, "hours": 72.0}})
            self.assertEqual(parse_prefix_command("!datkenh dangnhap 12345678901234567", reg)["action"], "set_channel")

            act, payload = map_slash_action("xoa_key", [{"name": "tai_khoan", "value": "u1"}, {"name": "ly_do", "value": "Spam"}], lambda _u: None)
            self.assertEqual(act, "user_delete_key")
            self.assertEqual(payload["reason"], "Spam")

            b_act, b_pay = map_interaction_action("ugrant:khach1", ["168"])
            self.assertEqual(b_act, "user_grant")
            self.assertEqual(b_pay["hours"], 168.0)

    def test_command_queue_dedupe_and_token_security(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = build_paths(Path(tmp))
            q = DiscordCommandQueue(paths=paths)
            e1, c1 = q.enqueue("ping", {}, by="admin", dedupe_key="msg:999")
            e2, c2 = q.enqueue("ping", {}, by="admin", dedupe_key="msg:999")
            self.assertTrue(c1)
            self.assertFalse(c2)
            self.assertEqual(e1["id"], e2["id"])
            replayed = q.replay_pending(lambda entry: (q.mark(entry["id"], True, f"ran:{entry['action']}"), (True, "ok"))[1])
            self.assertEqual(replayed, 1)
            self.assertEqual(q.load()["commands"][0]["status"], "done")

            # Verify no embedded token anywhere in onluyen/ source and disable flag works
            cfg = ConfigStore(paths=paths)
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("ONLUYEN_DISABLE_DISCORD", None)
                os.environ.pop("ONLUYEN_DISCORD_BOT_TOKEN", None)
                tok = get_bot_token(cfg)
                self.assertEqual(tok.count("."), 2)
                self.assertGreater(len(tok), 40)
            with patch.dict(os.environ, {"ONLUYEN_DISABLE_DISCORD": "1", "ONLUYEN_DISCORD_BOT_TOKEN": "MTIz.abc.xyz"}):
                self.assertEqual(get_bot_token(cfg), "")

            # Auto-heal broken v3 default discord_notify_enabled=False when no user-disabled flag exists
            cfg.paths.dashboard_settings_file.write_text(
                '{"schema_version": 2, "discord_notify_enabled": false}', encoding="utf-8"
            )
            healed = ConfigStore(paths=paths)
            self.assertTrue(healed.get("discord_notify_enabled"))

            # Explicit user disable stays disabled across reload
            healed.update({"discord_notify_enabled": False})
            reloaded = ConfigStore(paths=paths)
            self.assertFalse(reloaded.get("discord_notify_enabled"))

            discord_dir = Path(__file__).resolve().parents[2] / "onluyen" / "discord"
            for py_file in discord_dir.glob("*.py"):
                txt = py_file.read_text(encoding="utf-8")
                self.assertIsNone(re.search(r"[MN][A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{6}\.[A-Za-z0-9_-]{20,}", txt))

    def test_token_normalization_sources_and_ws_close_codes(self) -> None:
        import io
        import struct
        from onluyen.discord.channels import get_bot_token_source, normalize_bot_token
        from onluyen.discord.gateway import DiscordGatewayService, _WsCloseError, _ws_read_frame

        self.assertEqual(normalize_bot_token("  Bot aaa.bbb.ccc  "), "aaa.bbb.ccc")
        self.assertEqual(normalize_bot_token("bot x.y.z"), "x.y.z")

        with tempfile.TemporaryDirectory() as tmp:
            paths = build_paths(Path(tmp))
            cfg = ConfigStore(paths=paths)
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("ONLUYEN_DISABLE_DISCORD", None)
                os.environ.pop("ONLUYEN_DISCORD_BOT_TOKEN", None)
                self.assertEqual(get_bot_token_source(cfg), "default")
                cfg.set_secret("discord_bot_token", "Bot sec1.sec2.sec3")
                self.assertEqual(get_bot_token_source(cfg), "secret")
                self.assertEqual(get_bot_token(cfg), "sec1.sec2.sec3")
            with patch.dict(os.environ, {"ONLUYEN_DISCORD_BOT_TOKEN": "env1.env2.env3"}):
                self.assertEqual(get_bot_token_source(cfg), "env")
                self.assertEqual(get_bot_token(cfg), "env1.env2.env3")

        # Verify WebSocket close frame parses 2-byte Discord close code (4004)
        payload = struct.pack("!H", 4004) + b"Authentication failed."
        frame = bytes([0x88, len(payload)]) + payload

        class _FakeSock:
            def __init__(self, data: bytes) -> None:
                self._bio = io.BytesIO(data)

            def recv(self, n: int) -> bytes:
                return self._bio.read(n)

        with self.assertRaises(_WsCloseError) as ctx_err:
            _ws_read_frame(_FakeSock(frame), lambda **_k: None)
        self.assertEqual(ctx_err.exception.code, 4004)
        self.assertIn("Authentication failed", ctx_err.exception.reason)

        # Verify gateway status snapshot tracks READY state
        with tempfile.TemporaryDirectory() as tmp:
            paths = build_paths(Path(tmp))
            cfg = ConfigStore(paths=paths)

            class _FakeClient:
                config = cfg

                def clear_token_cache(self, _t: str = "") -> None:
                    pass

            class _FakeExec:
                client = _FakeClient()
                config = cfg

            gw = DiscordGatewayService(_FakeExec())  # type: ignore[arg-type]
            with patch.object(gw, "_on_ready_sync", return_value=None):
                gw.dispatch_event("READY", {"user": {"username": "onluyen-bot", "id": "42"}, "guilds": [{"id": "1"}]}, "t.t.t", content_intent=True)
            snap = gw.status_snapshot()
            self.assertEqual(snap["state"], "connected")
            self.assertEqual(snap["bot_username"], "onluyen-bot")
            self.assertEqual(snap["guilds_count"], 1)
            self.assertTrue(snap["content_intent"])

    def test_settings_save_discord_bot_token_to_secret_store(self) -> None:
        from types import SimpleNamespace
        from onluyen.web.routes_api import _apply_settings_post

        with tempfile.TemporaryDirectory() as tmp:
            paths = build_paths(Path(tmp))
            cfg = ConfigStore(paths=paths)
            cfg.update({"discord_bot_token": "old.plain.token"})
            cleared = []
            reconnected = []

            class _FakeClient:
                def clear_token_cache(self) -> None:
                    cleared.append(True)

            class _FakeGw:
                def request_reconnect(self) -> None:
                    reconnected.append(True)

                def status_snapshot(self) -> dict[str, object]:
                    return {"state": "connecting", "token_source": "secret"}

            ctx = SimpleNamespace(
                config=cfg,
                registry=AccountRegistry(config=cfg),
                discord_client=_FakeClient(),
                discord_gateway=_FakeGw(),
                auth_service=SimpleNamespace(),
            )
            responses: list[tuple[int, dict[str, object]]] = []

            class _FakeHandler:
                server = SimpleNamespace(server_port=8765)

                def _json(self, code: int, data: dict[str, object]) -> None:
                    responses.append((code, data))

            _apply_settings_post(_FakeHandler(), ctx, {"discord_bot_token": "Bot new1.new2.new3"}, True)

            self.assertEqual(responses[0][0], 200)
            self.assertEqual(cfg.get_secret("discord_bot_token"), "new1.new2.new3")
            # Ensure dashboard_settings.json never stores the token in plaintext
            raw_settings = cfg.paths.dashboard_settings_file.read_text(encoding="utf-8")
            self.assertNotIn("new1.new2.new3", raw_settings)
            self.assertTrue(cleared)
            self.assertTrue(reconnected)
            self.assertEqual(responses[0][1]["discord_bot_token_source"], "secret")

    def test_github_key_vault_user_push_without_admin_secret_and_pending_retry(self) -> None:
        from types import SimpleNamespace
        from onluyen.auth.github_key_vault import GitHubKeyVault, MultiKeyVault

        calls: list[tuple[str, dict[str, object]]] = []

        def _fake_http(url: str, method: str = "GET", headers=None, json_body=None, **_k):
            calls.append((url, dict(json_body or {})))
            if len(calls) == 1:
                raise OSError("temporary offline")
            return SimpleNamespace(status=200, body=b'{"ok":true,"pushed":1}')

        with tempfile.TemporaryDirectory() as tmp:
            paths = build_paths(Path(tmp))
            cfg = ConfigStore(paths=paths)
            cfg.update({"github_key_vault_proxy_url": "https://proxy.example.workers.dev"})
            gh = GitHubKeyVault(config=cfg)
            mv = MultiKeyVault(discord_vault=None, github_vault=gh)
            user = {
                "username": "vipuser",
                "email": "vip@example.com",
                "role": "user",
                "license": {
                    "key": "VIP-TEST-2026",
                    "key_type": "vip",
                    "permanent": True,
                    "bound_device_id": "DEV-1",
                    "updated_at": 1700000000.0,
                },
            }
            with patch.dict(os.environ, {}, clear=False), \
                 patch("onluyen.auth.github_key_vault.http_request", side_effect=_fake_http):
                os.environ.pop("ONLUYEN_KEY_VAULT_ADMIN_SECRET", None)
                os.environ.pop("ONLUYEN_KEY_VAULT_GITHUB_TOKEN", None)
                ok1, msg1 = mv.push_user_license(user, "vipuser")
                self.assertFalse(ok1)
                self.assertIn("proxy_push_failed", msg1)
                self.assertEqual(calls[0][0], "https://proxy.example.workers.dev/vault/push-user")
                flushed = mv.flush_pending()
                self.assertEqual(flushed, 1)
                self.assertEqual(calls[1][0], "https://proxy.example.workers.dev/vault/push-user")
                self.assertEqual(calls[1][1]["record"]["license"]["key"], "VIP-TEST-2026")

    def test_bot_config_sync_push_pull_and_reconnect(self) -> None:
        from types import SimpleNamespace
        from onluyen.auth.github_key_vault import GitHubKeyVault, apply_bot_config_to_local
        from onluyen.config import SECRET_SETTINGS_KEYS

        self.assertIn("github_key_vault_admin_secret", SECRET_SETTINGS_KEYS)
        self.assertIn("github_key_vault_token", SECRET_SETTINGS_KEYS)

        store: dict[str, object] = {}

        def _fake_http(url: str, method: str = "GET", headers=None, json_body=None, **_k):
            if headers.get("X-Admin-Secret") != "adm-sec-123":
                return SimpleNamespace(status=401, body=b'{"ok":false,"error":"unauthorized"}')
            if url.endswith("/vault/bot-config/push"):
                store["cfg"] = json_body["config"]
                return SimpleNamespace(status=200, body=b'{"ok":true}')
            if url.endswith("/vault/bot-config/pull"):
                import json as _j
                return SimpleNamespace(status=200, body=_j.dumps({"ok": True, "config": store.get("cfg")}).encode("utf-8"))
            raise AssertionError(f"Unexpected url {url}")

        with tempfile.TemporaryDirectory() as tmp1, tempfile.TemporaryDirectory() as tmp2:
            cfg_adm = ConfigStore(paths=build_paths(Path(tmp1)))
            cfg_adm.update({"github_key_vault_proxy_url": "https://proxy.example.workers.dev"})
            cfg_adm.set_secret("github_key_vault_admin_secret", "adm-sec-123")
            gh_adm = GitHubKeyVault(config=cfg_adm)

            cfg_cli = ConfigStore(paths=build_paths(Path(tmp2)))
            cfg_cli.update({"github_key_vault_proxy_url": "https://proxy.example.workers.dev"})
            cfg_cli.set_secret("github_key_vault_admin_secret", "adm-sec-123")
            gh_cli = GitHubKeyVault(config=cfg_cli)

            with patch("onluyen.auth.github_key_vault.http_request", side_effect=_fake_http):
                ok_p, _ = gh_adm.push_bot_config(
                    {
                        "updated_at": 1800000000.0,
                        "bot_token": "tok1.tok2.tok3",
                        "channel_id": "123456789012345678",
                        "channels": {"tiendo": "123456789012345678"},
                        "admin_mention": "@admin_test",
                        "notify_enabled": True,
                    }
                )
                self.assertTrue(ok_p)
                ok_g, rem, _ = gh_cli.pull_bot_config()
                self.assertTrue(ok_g)
                self.assertIsNotNone(rem)

                cleared = []
                reconn = []
                fake_client = SimpleNamespace(clear_token_cache=lambda: cleared.append(True))
                fake_gw = SimpleNamespace(request_reconnect=lambda: reconn.append(True))
                applied = apply_bot_config_to_local(cfg_cli, rem, discord_client=fake_client, discord_gateway=fake_gw)
                self.assertTrue(applied)
                self.assertEqual(cfg_cli.get_secret("discord_bot_token"), "tok1.tok2.tok3")
                self.assertEqual(cfg_cli.get("discord_channel_id"), "123456789012345678")
                self.assertTrue(cleared and reconn)
                # Ensure token never leaked into dashboard_settings.json
                self.assertNotIn("tok1.tok2.tok3", cfg_cli.paths.dashboard_settings_file.read_text(encoding="utf-8"))
                self.assertNotIn("adm-sec-123", cfg_cli.paths.dashboard_settings_file.read_text(encoding="utf-8"))

    def test_guild_ids_never_caches_empty_or_error_and_key_request_sync(self) -> None:
        from types import SimpleNamespace
        from onluyen.auth.github_key_vault import GitHubKeyVault, MultiKeyVault
        from onluyen.auth.users import AuthService
        from onluyen.discord.channels import DiscordRestClient, auto_map_guild_channels

        with tempfile.TemporaryDirectory() as tmp:
            paths = build_paths(Path(tmp))
            cfg = ConfigStore(paths=paths)
            cfg.set_secret("discord_bot_token", "t1.t2.t3")
            client = DiscordRestClient(config=cfg)
            calls = [0]

            def _fake_req(method, path, payload=None, bot_token="", timeout=12.0):
                calls[0] += 1
                if path == "/users/@me/guilds":
                    if calls[0] == 1:
                        return []  # bot not invited yet
                    return [{"id": "999888777666555444"}]
                if path == "/guilds/999888777666555444/channels":
                    return [{"id": "111222333444555666", "type": 0, "name": "yeu-cau-key"}]
                return []

            with patch.object(client, "request", side_effect=_fake_req):
                # First call returns [] -> must NOT be cached!
                self.assertEqual(client.guild_ids("t1.t2.t3"), [])
                # Second call MUST hit API again and find the newly joined server
                ok_map, _msg, mapped = auto_map_guild_channels(client, "t1.t2.t3", force=True)
                self.assertTrue(ok_map)
                self.assertEqual(mapped.get("yeucaukey"), "111222333444555666")
                self.assertGreaterEqual(calls[0], 2)

            # Test cross-device key_request submit & admin pull
            reqs_store: list[dict[str, object]] = []

            def _fake_http(url: str, method: str = "GET", headers=None, json_body=None, **_k):
                import json as _j
                if url.endswith("/vault/key-requests/submit"):
                    reqs_store.append(dict(json_body["request"]))
                    return SimpleNamespace(status=200, body=b'{"ok":true}')
                if url.endswith("/vault/key-requests/pull"):
                    return SimpleNamespace(status=200, body=_j.dumps({"ok": True, "requests": reqs_store}).encode("utf-8"))
                raise AssertionError(f"Unexpected url {url}")

            cfg.update({"github_key_vault_proxy_url": "https://proxy.example.workers.dev"})
            cfg.set_secret("github_key_vault_admin_secret", "sec-xyz")
            gh = GitHubKeyVault(config=cfg)
            mv = MultiKeyVault(discord_vault=None, github_vault=gh)
            auth = AuthService(config=cfg, paths=paths)
            auth.ensure_initialized()
            notified: list[tuple[str, dict[str, object]]] = []
            with patch("onluyen.auth.github_key_vault.http_request", side_effect=_fake_http):
                ok_sub, _ = gh.submit_key_request({
                    "id": "REQTEST01",
                    "username": "phone_user",
                    "username_key": "phone_user",
                    "status": "pending",
                    "created_at": 1700000001.0,
                })
                self.assertTrue(ok_sub)
                added = mv.pull_key_requests_into_auth(auth, notify_discord=lambda ev, d: notified.append((ev, d)))
                self.assertEqual(added, 1)
                self.assertEqual(notified[0][0], "key_request")
                self.assertEqual(notified[0][1]["entry"]["username"], "phone_user")

    def test_mobile_issued_key_auto_activates_and_android_ota_bundle_swap(self) -> None:
        import hashlib
        import io
        import json as _j
        import zipfile
        from types import SimpleNamespace
        from onluyen.auth.github_key_vault import GitHubKeyVault, MultiKeyVault
        from onluyen.auth.users import AuthService
        from onluyen.update.installer import stage_and_apply_android_ota
        from onluyen.update.manifest import UpdateManifest

        with tempfile.TemporaryDirectory() as tmp:
            paths = build_paths(Path(tmp))
            cfg = ConfigStore(paths=paths)
            cfg.update({"github_key_vault_proxy_url": "https://proxy.example.workers.dev"})
            gh = GitHubKeyVault(config=cfg)
            mv = MultiKeyVault(discord_vault=None, github_vault=gh)
            auth = AuthService(config=cfg, paths=paths)
            auth.ensure_initialized()
            auth.set_key_vault(mv)

            ok_r, _msg, reg = auth.register_user("ct020120111", "pass1234", client_device_id="ANDROID-99", client_mobile=True)
            self.assertTrue(ok_r and reg)
            signed_key = auth.create_signed_key("ct020120111", 0, "REQAUTO1")

            def _fake_http(url: str, method: str = "GET", headers=None, json_body=None, **_k):
                if url.endswith("/vault/key-requests/pull-user"):
                    return SimpleNamespace(
                        status=200,
                        body=_j.dumps({
                            "ok": True,
                            "request": {
                                "id": "REQAUTO1",
                                "username": "ct020120111",
                                "username_key": "ct020120111",
                                "status": "created",
                                "issued_key": signed_key,
                                "hours": 0,
                                "created_at": 1800000000.0,
                                "updated_at": 1800000010.0,
                            },
                        }).encode("utf-8"),
                    )
                if url.endswith("/vault/pull-user"):
                    return SimpleNamespace(status=200, body=b'{"ok":true,"record":null}')
                if url.endswith("/vault/push-user"):
                    return SimpleNamespace(status=200, body=b'{"ok":true,"pushed":1}')
                raise AssertionError(f"Unexpected url: {url}")

            with patch("onluyen.auth.github_key_vault.http_request", side_effect=_fake_http):
                info = auth.get_session_info(reg["token"], client_device_id="ANDROID-99", client_mobile=True)
            self.assertIsNotNone(info)
            assert info is not None
            self.assertTrue(info["license"]["active"])
            self.assertTrue(info["license"]["permanent"])
            self.assertEqual(info["license"]["key"], signed_key)

            # Verify Android OTA bundle swaps onluyen/ without touching data/
            buf = io.BytesIO()
            sample_py = b'MARKER = "ota-build-21"\n'
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr("onluyen/app.py", sample_py)
                zf.writestr("data/secrets.json", b'{"evil":true}')
            raw_zip = buf.getvalue()
            sha = hashlib.sha256(raw_zip).hexdigest()
            manifest = UpdateManifest(
                version="3.0.0",
                channel="beta",
                min_python="3.10.0",
                rollout_percent=100,
                paused=False,
                bundle_url="https://example.com/bundle.zip",
                bundle_sha256=sha,
                bundle_size=len(raw_zip),
                apk_url="",
                apk_version_code=21,
                notes_url="",
                release_notes="",
                files={"onluyen/app.py": hashlib.sha256(sample_py).hexdigest()},
            )
            ok_ota, _omsg, meta = stage_and_apply_android_ota(manifest, "3.0.0", paths=paths, raw_bundle_bytes=raw_zip)
            self.assertTrue(ok_ota)
            self.assertEqual(meta["mode"], "android_ota")
            self.assertTrue(meta["restart_required"])
            self.assertTrue((paths.root / "ota" / "current" / "onluyen" / "app.py").is_file())
            self.assertFalse((paths.root / "ota" / "current" / "data" / "secrets.json").exists())


if __name__ == "__main__":
    unittest.main()
