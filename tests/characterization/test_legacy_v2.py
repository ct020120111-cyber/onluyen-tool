"""Characterization tests locking legacy v2.0.2 behavior (Phu luc D.1)."""
import importlib.util
import io
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
LEGACY_PATH = ROOT / "legacy" / "auto onluyen 2.0 - Termux.py"
FIXTURE_DIR = ROOT / "tests" / "fixtures" / "legacy_v2"


class LegacyBehaviorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._saved_env = {
            k: os.environ.get(k)
            for k in ("ONLUYEN_DISABLE_CLOUD_SYNC", "ONLUYEN_DISABLE_AUTO_UPDATE", "ONLUYEN_DISABLE_DISCORD")
        }
        os.environ["ONLUYEN_DISABLE_CLOUD_SYNC"] = "1"
        os.environ["ONLUYEN_DISABLE_AUTO_UPDATE"] = "1"
        os.environ["ONLUYEN_DISABLE_DISCORD"] = "1"

        cls._tmp_dir_obj = tempfile.TemporaryDirectory()
        cls.tmp_root = pathlib.Path(cls._tmp_dir_obj.name)
        sandbox_script = cls.tmp_root / "auto onluyen 2.0 - Termux.py"
        shutil.copy2(LEGACY_PATH, sandbox_script)

        spec = importlib.util.spec_from_file_location("legacy_v2_char", str(sandbox_script))
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)

        cls.data_dir = cls.tmp_root / "data"
        cls.logs_dir = cls.tmp_root / "logs"
        cls.backups_dir = cls.tmp_root / "backups"
        cls.data_dir.mkdir(parents=True, exist_ok=True)
        cls.logs_dir.mkdir(parents=True, exist_ok=True)
        cls.backups_dir.mkdir(parents=True, exist_ok=True)

        # Point every writable global inside loaded module to isolated tempdir
        cls.mod.ROOT = cls.tmp_root
        cls.mod.DATA_DIR = cls.data_dir
        cls.mod.LOGS_DIR = cls.logs_dir
        cls.mod.ANSWERS_DIR = cls.logs_dir / "answers"
        cls.mod.BACKUPS_DIR = cls.backups_dir
        cls.mod.SCREENSHOT_DIR = cls.tmp_root / "OnLuyen_Submitted"
        cls.mod.DASHBOARD_SETTINGS_FILE = cls.data_dir / "dashboard_settings.json"
        cls.mod.DASHBOARD_HISTORY_FILE = cls.data_dir / "onluyen_question_history.json"
        cls.mod.DASHBOARD_STATS_FILE = cls.data_dir / "onluyen_account_stats.json"
        cls.mod.TOOL_AUTH_FILE = cls.data_dir / "tool_users.json"
        cls.mod.AUTH_DB_FILE = cls.data_dir / "onluyen_rukya.db"
        cls.mod.DEVICE_ID_FILE = cls.data_dir / ".onluyen_device_id"
        cls.mod.DISCORD_STATE_FILE = cls.data_dir / "discord_state.json"
        cls.mod.DISCORD_COMMANDS_FILE = cls.data_dir / "discord_commands.json"
        cls.mod.LISTENING_CACHE_FILE = cls.data_dir / "listening_transcripts.json"
        cls.mod.SYSTEM_LOG_FILE = cls.logs_dir / "rukya_system.log"

        # Seed synthetic fixture files (never touching real user data/)
        if FIXTURE_DIR.exists():
            for item in FIXTURE_DIR.iterdir():
                if item.is_file():
                    shutil.copy2(item, cls.data_dir / item.name)
            fake_settings = json.loads((cls.data_dir / "dashboard_settings.json").read_text(encoding="utf-8"))
            cls.mod._DASHBOARD_SETTINGS = {**cls.mod._DASHBOARD_SETTINGS_DEFAULTS, **fake_settings}

    @classmethod
    def tearDownClass(cls):
        for k, prev in getattr(cls, "_saved_env", {}).items():
            if prev is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = prev
        cls._tmp_dir_obj.cleanup()

    # 1. MCQ scoring = 0.25 each
    def test_score_mcq_quarter_point(self):
        ok_entry = self.mod._score_question_entry(
            {"kind": "mcq", "answer": "Đáp án: A", "verified": True, "skipped": False}
        )
        bad_entry = self.mod._score_question_entry(
            {"kind": "mcq", "answer": "Đáp án: B", "verified": False, "skipped": False}
        )
        self.assertEqual(ok_entry["points"], 0.25)
        self.assertEqual(ok_entry["max_points"], 0.25)
        self.assertTrue(ok_entry["correct"])
        self.assertEqual(bad_entry["points"], 0.0)
        self.assertTrue(bad_entry["wrong"])

    # 2. True/False progressive scoring: 0 -> 0.0, 1 -> 0.1, 2 -> 0.25, 3 -> 0.5, 4 -> 1.0
    def test_score_truefalse_progressive_0_1_0_25_0_5_1_0(self):
        expected = {0: 0.0, 1: 0.1, 2: 0.25, 3: 0.5, 4: 1.0}
        for n_ok, pts in expected.items():
            res = self.mod._score_question_entry(
                {
                    "kind": "truefalse",
                    "answer": "a) Đúng, b) Sai, c) Đúng, d) Sai",
                    "verified": (n_ok > 0),
                    "tf_correct_items": n_ok,
                    "skipped": False,
                }
            )
            self.assertEqual(res["points"], pts)
            self.assertEqual(res["max_points"], 1.0)
            self.assertEqual(res["tf_items"], n_ok)

    # 3. True/False extracts verified=True counts from result string even if top-level verified=False
    def test_score_truefalse_verified_flag(self):
        res = self.mod._score_question_entry(
            {
                "kind": "truefalse",
                "answer": "a) Đúng, b) Sai, c) Đúng, d) Sai",
                "verified": False,
                "result": "a->Đúng(verified=True) b->Sai(verified=True) c->Đúng(verified=True) d->Sai(verified=False)",
                "skipped": False,
            }
        )
        self.assertEqual(res["tf_items"], 3)
        self.assertEqual(res["points"], 0.5)

    # 4. Essay / rewrite scoring
    def test_score_essay_rewrite(self):
        ok_entry = self.mod._score_question_entry(
            {"kind": "rewrite", "answer": "would have gone", "verified": True, "skipped": False}
        )
        wrong_entry = self.mod._score_question_entry(
            {"kind": "essay", "answer": "Cố tình sai", "verified": True, "skipped": False}
        )
        self.assertEqual(ok_entry["kind"], "short")
        self.assertEqual(ok_entry["points"], 0.25)
        self.assertEqual(wrong_entry["points"], 0.0)
        self.assertTrue(wrong_entry["wrong"])

    # 5. Scale to total questions and cap at 10.0
    def test_score_scale_to_10_by_total_questions(self):
        history = [{"kind": "mcq", "answer": "Đáp án: A", "verified": True, "skipped": False} for _ in range(10)]
        summary = self.mod._compute_account_score(history, total_questions=40)
        # 10 * 0.25 = 2.5 out of 40 * 0.25 = 10.0 -> score_10 == 2.5
        self.assertEqual(summary["score_10"], 2.5)
        # Large history > 40 MCQ questions capped cleanly at 10.0
        big_history = [{"kind": "mcq", "answer": "Đáp án: A", "verified": True, "skipped": False} for _ in range(60)]
        big_summary = self.mod._compute_account_score(big_history, total_questions=60)
        self.assertLessEqual(big_summary["score_10"], 10.0)
        self.assertEqual(big_summary["score_10"], 10.0)

    # 6. parse_tf variants a/b/c/d
    def test_parse_tf_variants_a_b_c_d(self):
        cases = [
            "a) Đúng, b) Sai, c) Đúng, d) Sai",
            "a: true; b: false; c: dung; d: sai",
            "a -> Đúng\nb => Sai\nc - Đúng\nd. Sai",
        ]
        for raw in cases:
            self.assertEqual(
                self.mod.parse_tf(raw),
                {"a": "Đúng", "b": "Sai", "c": "Đúng", "d": "Sai"},
            )
        # Missing 'd' returns {}
        self.assertEqual(self.mod.parse_tf("a) Đúng, b) Sai, c) Đúng"), {})

    # 7. _clean_ai_answer strips markdown & prefixes
    def test_clean_ai_answer_markdown_and_punctuation(self):
        self.assertEqual(self.mod._clean_ai_answer("**Đáp án đúng:** `B`", "mcq"), "Đáp án: B")
        cleaned_essay = self.mod._clean_ai_answer(
            "Dưới đây là câu trả lời:\nCâu trả lời: Nước sôi ở 100 độ C. Hocmai\nNguồn: SGK",
            "essay",
        )
        self.assertEqual(cleaned_essay, "Nước sôi ở 100 độ C.")

    # 8. _clean_rewrite_answer trims quotes & cue
    def test_clean_rewrite_answer_trim_quotes(self):
        q = "-> She said that ____"
        ans = 'Rewritten sentence: "She said that she was tired"'
        self.assertEqual(self.mod._clean_rewrite_answer(ans, q), "she was tired")

    # 9. Refusal detection VI & EN
    def test_refusal_detection_vi_en(self):
        self.assertTrue(self.mod._is_refusal_response("I'm sorry, I cannot help with that exam question."))
        self.assertTrue(self.mod._is_refusal_response("Xin lỗi, tôi không thể trả lời câu hỏi kiểm tra này."))
        self.assertFalse(self.mod._is_refusal_response("Đáp án đúng là C"))

    # 10. Transient AI loading messages
    def test_transient_ai_message_detection(self):
        for msg in ("Thinking...", "Đang tìm kiếm...", "Generating…", ""):
            self.assertTrue(self.mod._is_transient_ai_message(msg))
        self.assertFalse(self.mod._is_transient_ai_message("Phương án đúng là A vì lực hấp dẫn."))

    # 11. Partial streamed label detection
    def test_partial_stream_detection(self):
        self.assertTrue(self.mod._is_partial_ai_response("Đáp án:"))
        self.assertTrue(self.mod._is_partial_ai_response("Answer"))
        self.assertFalse(self.mod._is_partial_ai_response("Đáp án: C"))

    # 12. Rewrite cue extraction
    def test_extract_rewrite_cue(self):
        q = "Rewrite the sentence:\n→ Despite the heavy rain, ____"
        self.assertEqual(self.mod._extract_rewrite_cue(q), "Despite the heavy rain,")

    # 13. Flip True/False scalar value ('Đúng' <-> 'Sai')
    def test_flip_truefalse(self):
        self.assertEqual(self.mod._flip_truefalse("Đúng"), "Sai")
        self.assertEqual(self.mod._flip_truefalse("true"), "Sai")
        self.assertEqual(self.mod._flip_truefalse("1"), "Sai")
        self.assertEqual(self.mod._flip_truefalse("Sai"), "Đúng")
        self.assertEqual(self.mod._flip_truefalse("false"), "Đúng")

    # 14. Redact secrets
    def test_redact_password_token_apikey_licensekey(self):
        raw = (
            "AIzaSyDummyKey1234567890abcdefghij "
            "sk-proj-DummySecretKey1234567890abcd "
            "Bearer abcdefghijklmnop12345 "
            "ONL-ABCDEFGH2345-ZXCVBN23 "
            "https://discord.com/api/webhooks/123456789/secretTokenXYZ"
        )
        red = self.mod._redact_message(raw)
        self.assertNotIn("AIzaSyDummyKey", red)
        self.assertNotIn("sk-proj-DummySecretKey", red)
        self.assertNotIn("abcdefghijklmnop12345", red)
        self.assertNotIn("ZXCVBN23", red)
        self.assertNotIn("secretTokenXYZ", red)

    # 15. PBKDF2 legacy password format salt:hex(dk)
    def test_pbkdf2_hash_and_verify_legacy_format(self):
        h = self.mod._hash_password("MatKhauTest#2026")
        self.assertRegex(h, r"^[0-9a-f]{32}:[0-9a-f]{64}$")
        self.assertTrue(self.mod._verify_password("MatKhauTest#2026", h))
        self.assertFalse(self.mod._verify_password("SaiMatKhau", h))
        # Check fixture hash compatibility
        tool_users = json.loads((self.data_dir / "tool_users.json").read_text(encoding="utf-8"))
        demo_hash = tool_users["users"]["hocsinh_demo"]["password_hash"]
        self.assertTrue(self.mod._verify_password("DemoUserPass!123", demo_hash))

    # 16. Dynamic key rotation & grace window
    def test_license_dynamic_key_rotation(self):
        cur = self.mod._current_dynamic_key(now=1797200000.0)
        self.assertRegex(cur["key"], r"^DYN-[0-9A-F]{5}-[0-9A-F]{5}$")
        with mock.patch.object(self.mod.time, "time", return_value=1797200005.0):
            cur_now = self.mod._current_dynamic_key(now=1797200005.0)
            self.assertTrue(self.mod._match_dynamic_key(cur_now["key"]))
            self.assertFalse(self.mod._match_dynamic_key("DYN-00000-00000"))

    # 17. Signed license key verify & tamper check
    def test_license_signed_key_verify_and_tamper(self):
        key = self.mod._generate_signed_license_key("test_student", hours=12, key_id="AB12")
        parsed = self.mod._verify_signed_license_key(key)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["target_user"], "test_student")
        self.assertEqual(parsed["duration_seconds"], 12 * 3600)
        tampered = key[:-1] + ("A" if key[-1] != "A" else "B")
        self.assertIsNone(self.mod._verify_signed_license_key(tampered))

    # 18. VIP fixed key matching
    def test_license_vip_fixed_key(self):
        matched = self.mod._match_vip_key("fake-vip-test-key")
        self.assertEqual(matched, "FAKE-VIP-TEST-KEY")
        self.assertEqual(self.mod._match_vip_key("NOT-A-VIP-KEY"), "")

    # 19. Device ID stability & legacy equivalence
    def test_device_id_stable_and_equals_legacy(self):
        expected_id = (self.data_dir / ".onluyen_device_id").read_text(encoding="utf-8").strip()
        self.assertEqual(self.mod._stable_host_device_id(), expected_id)
        # Re-calling produces exact same ID
        self.assertEqual(self.mod._stable_host_device_id(), expected_id)

    # 20. XLSX 2 sheets (TK_Tool + TK_OnLuyen), columns & Vietnamese Unicode
    def test_xlsx_structure_two_sheets_columns_unicode(self):
        raw_xlsx = self.mod._build_accounts_snapshot_xlsx()
        with zipfile.ZipFile(io.BytesIO(raw_xlsx), "r") as zf:
            names = set(zf.namelist())
            self.assertIn("xl/workbook.xml", names)
            self.assertIn("xl/worksheets/sheet1.xml", names)
            self.assertIn("xl/worksheets/sheet2.xml", names)
            wb = zf.read("xl/workbook.xml").decode("utf-8")
            s1 = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
            s2 = zf.read("xl/worksheets/sheet2.xml").decode("utf-8")
        self.assertIn('name="TK_Tool"', wb)
        self.assertIn('name="TK_OnLuyen"', wb)
        self.assertIn("Tài khoản Tool (User)", s1)
        self.assertIn("Mật khẩu (Khôi phục)", s1)
        self.assertIn("hocsinh_demo", s1)
        self.assertIn("Tài khoản OnLuyen", s2)
        self.assertIn("HocSinhTest1", s2)

    # 21. Discord upsert edits existing message instead of creating a duplicate
    def test_discord_upsert_edit_instead_of_new(self):
        calls = []

        def fake_api(method, path, payload=None, bot_token=""):
            calls.append((method, path))
            if method == "PATCH":
                return {"id": "999000111222"}
            return []

        with (
            mock.patch.object(self.mod, "_discord_bot_token", return_value="FAKE_BOT_TOK"),
            mock.patch.object(self.mod, "_discord_bot_user_id", return_value="111222333"),
            mock.patch.object(self.mod, "_resolve_discord_channel", return_value="100000000000000003"),
            mock.patch.object(self.mod, "_discord_bot_api", side_effect=fake_api),
        ):
            self.mod._BOT_STANDARDIZED_TAGS.add(("100000000000000003", "dangnhap:hocsinh_demo"))
            ok, mode, mid = self.mod._bot_upsert_category_message(
                "dangnhap",
                "hocsinh_demo",
                {"embeds": [{"title": "Login", "footer": {"text": "OnLuyen"}}]},
            )
        self.assertTrue(ok)
        self.assertEqual(mode, "bot_edited")
        self.assertEqual(mid, "999000111222")
        self.assertEqual(calls[0][0], "PATCH")

    # 22. Storage layout migration from loose root files -> data/ & logs/
    def test_storage_layout_migration(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = pathlib.Path(td)
            (td_path / "api_key.txt").write_text("dummy", encoding="utf-8")
            (td_path / "boot.log").write_text("line1\n", encoding="utf-8")
            with (
                mock.patch.object(self.mod, "ROOT", td_path),
                mock.patch.object(self.mod, "DATA_DIR", td_path / "data"),
                mock.patch.object(self.mod, "LOGS_DIR", td_path / "logs"),
                mock.patch.object(self.mod, "ANSWERS_DIR", td_path / "logs" / "answers"),
                mock.patch.object(self.mod, "BACKUPS_DIR", td_path / "backups"),
                mock.patch.object(self.mod, "SCREENSHOT_DIR", td_path / "OnLuyen_Submitted"),
                mock.patch.object(self.mod, "KEY_FILE", td_path / "data" / "api_key.txt"),
                mock.patch.object(self.mod, "SYSTEM_LOG_FILE", td_path / "logs" / "rukya_system.log"),
            ):
                self.mod._migrate_storage_layout()
                self.assertTrue((td_path / "data" / "api_key.txt").is_file())
                self.assertTrue((td_path / "logs" / "boot.log").is_file())
                self.assertFalse((td_path / "api_key.txt").exists())

    # 23. Legacy updater version compare & signature check semantics
    def test_legacy_version_compare_semantics(self):
        p = self.mod._parse_version_tuple
        self.assertEqual(p("2.0.2"), (2, 0, 2))
        self.assertEqual(p("v2.1"), (2, 1, 0))
        self.assertGreater(p("3.0.0"), p("2.0.2"))
        self.assertGreater(p("2.0.10"), p("2.0.9"))
        ver = self.mod._extract_remote_tool_version("TOOL_VERSION = '3.0.0'\ndef main(): pass\n")
        self.assertEqual(ver, "3.0.0")

    # 24 & 25. Full legacy suites (38 parse-test + 167 self-test)
    def test_legacy_parse_and_self_test_baseline(self):
        r1 = subprocess.run(
            ["python", str(LEGACY_PATH), "--parse-test"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(r1.returncode, 0, msg=r1.stdout + r1.stderr)
        self.assertIn("38/38 passed", r1.stdout)

        r2 = subprocess.run(
            ["python", str(LEGACY_PATH), "--self-test"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(r2.returncode, 0, msg=r2.stdout + r2.stderr)
        self.assertIn("167 passed, 0 failed", r2.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
