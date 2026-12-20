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


if __name__ == "__main__":
    unittest.main()
