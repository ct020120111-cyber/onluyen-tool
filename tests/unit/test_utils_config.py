"""Unit tests for onluyen.utils (paths, redact, atomic, logging_setup, net, qr) and onluyen.config."""

import http.server
import json
import os
import pathlib
import tempfile
import threading
import unittest
from unittest import mock

from onluyen.config import ConfigStore, upgrade_config_dict
from onluyen.utils.atomic import FileLock, FileLockError, atomic_write_json, atomic_write_text
from onluyen.utils.logging_setup import log_event, reset_logging_for_tests, setup_logging
from onluyen.utils.net import NetError, http_get_json, http_request
from onluyen.utils.paths import build_paths, migrate_storage_layout
from onluyen.utils.qr import render_qr_svg, render_qr_terminal
from onluyen.utils.redact import (
    clear_registered_secrets,
    redact_message,
    register_secret,
    set_thread_account_secrets,
)


class UtilsTests(unittest.TestCase):
    def tearDown(self):
        clear_registered_secrets()
        set_thread_account_secrets(())
        reset_logging_for_tests()

    def test_redact_patterns_and_registered_secrets(self):
        register_secret("MyDynamicSecret99")
        set_thread_account_secrets(["StudentPass!1"])
        sample = (
            "pw=StudentPass!1 dyn=MyDynamicSecret99 "
            "gem=AIzaSyDummyKey1234567890abcdefghij "
            "oai=sk-proj-DummyOpenAI1234567890abcd "
            "groq=gsk_DummyGroqKey1234567890abcdef "
            "gh=ghp_DummyGitHubToken1234567890abcd "
            "wh=https://discord.com/api/webhooks/12345/secretTokenABC "
            "bearer=Bearer tokenSecretValue123456 "
            "bot=Bot MTIzNDU2Nzg5MDEyMzQ1Njc4.abcdef.secretXYZ999 "
            "lic=ONL-ABCDEFGH2345-ZXCVBN23"
        )
        out = redact_message(sample)
        for leak in (
            "StudentPass!1",
            "MyDynamicSecret99",
            "AIzaSyDummyKey",
            "DummyOpenAI",
            "DummyGroqKey",
            "DummyGitHubToken",
            "secretTokenABC",
            "tokenSecretValue123456",
            "secretXYZ999",
            "ZXCVBN23",
        ):
            self.assertNotIn(leak, out)

    def test_atomic_write_preserves_old_file_on_crash(self):
        with tempfile.TemporaryDirectory() as td:
            target = pathlib.Path(td) / "state.json"
            atomic_write_json(target, {"ok": True, "v": 1})
            original = target.read_text(encoding="utf-8")

            with mock.patch("os.replace", side_effect=OSError("simulated power loss")):
                with self.assertRaises(OSError):
                    atomic_write_text(target, '{"ok": false, "v": 2}')

            self.assertEqual(target.read_text(encoding="utf-8"), original)
            leftover_tmps = [p for p in pathlib.Path(td).iterdir() if p.name.endswith(".tmp")]
            self.assertEqual(leftover_tmps, [])

    def test_file_lock_prevents_double_acquire(self):
        with tempfile.TemporaryDirectory() as td:
            lock_path = pathlib.Path(td) / "run.lock"
            lock1 = FileLock(lock_path, timeout=0.0)
            lock2 = FileLock(lock_path, timeout=0.0)
            lock1.acquire()
            try:
                with self.assertRaises(FileLockError):
                    lock2.acquire()
            finally:
                lock1.release()
            # Re-acquiring succeeds after release
            with FileLock(lock_path, timeout=0.0):
                self.assertTrue(lock_path.exists())

    def test_logging_setup_redacts_log_files(self):
        with tempfile.TemporaryDirectory() as td:
            paths = build_paths(root=td)
            logger = setup_logging(paths=paths, level="INFO", console=False, force=True)
            logger.info("Using token Bearer abcdefghijklmnop12345 and AIzaSyDummyKey1234567890abcdefghij")
            log_event("LOGIN", "Attempt pass sk-proj-SecretTest1234567890abcd", paths=paths)
            reset_logging_for_tests()
            app_log = paths.app_log_file.read_text(encoding="utf-8")
            sys_log = paths.system_log_file.read_text(encoding="utf-8")
            self.assertNotIn("abcdefghijklmnop12345", app_log)
            self.assertNotIn("AIzaSyDummyKey", app_log)
            self.assertNotIn("SecretTest1234567890abcd", sys_log)

    def test_net_retries_and_max_bytes_limit(self):
        attempts = {"count": 0}

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def do_GET(self):
                attempts["count"] += 1
                if self.path == "/flaky":
                    if attempts["count"] == 1:
                        self.send_response(503)
                        self.end_headers()
                        self.wfile.write(b"busy")
                        return
                    body = json.dumps({"ok": True}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if self.path == "/huge":
                    big = b"x" * 2048
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(big)))
                    self.end_headers()
                    self.wfile.write(big)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            base = f"http://127.0.0.1:{srv.server_port}"
            data = http_get_json(base + "/flaky", retries=2, backoff_base=0.05)
            self.assertEqual(data, {"ok": True})
            self.assertEqual(attempts["count"], 2)

            with self.assertRaises(NetError):
                http_request(base + "/huge", max_bytes=512, retries=1)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_migrate_storage_layout_moves_legacy_files(self):
        with tempfile.TemporaryDirectory() as td:
            p = build_paths(root=td)
            (p.root / "api_key.txt").write_text("dummy_gem_key", encoding="utf-8")
            (p.root / "onluyen_account_stats.json").write_text("{}", encoding="utf-8")
            moved = migrate_storage_layout(p)
            self.assertIn("api_key.txt", moved)
            self.assertIn("onluyen_account_stats.json", moved)
            self.assertTrue(p.key_file.is_file())
            self.assertTrue(p.dashboard_stats_file.is_file())

    def test_qr_graceful_fallback_without_segno(self):
        svg = render_qr_svg("http://127.0.0.1:8765/")
        term = render_qr_terminal("http://127.0.0.1:8765/")
        self.assertIsInstance(svg, str)
        self.assertIsInstance(term, str)


class ConfigTests(unittest.TestCase):
    def test_corrupt_json_falls_back_to_defaults_without_crashing(self):
        with tempfile.TemporaryDirectory() as td:
            paths = build_paths(root=td)
            paths.ensure_dirs()
            paths.dashboard_settings_file.write_text("{corrupt json", encoding="utf-8")
            store = ConfigStore(paths)
            self.assertTrue(store.corrupt_settings_recovered)
            self.assertEqual(store.get("account_count"), 3)
            self.assertEqual(store.get("fx_mode"), "auto")

    def test_env_overrides_and_export_redacts_secrets_by_default(self):
        with tempfile.TemporaryDirectory() as td:
            paths = build_paths(root=td)
            paths.ensure_dirs()
            store = ConfigStore(paths)
            store.save_api_key_file("gemini", "AIzaSyDummyTestKey1234567890abcdef")
            store.update(
                {
                    "discord_bot_token": "MTIzNDU2Nzg5MDEyMzQ1Njc4.abcdef.secretXYZ999",
                    "lan_access_pin": "654321",
                    "account_credentials": {"1": {"username": "sv1@edu.vn", "password": "PlainPass123"}},
                }
            )
            exported_safe = store.export_settings(include_secrets=False)
            self.assertFalse(exported_safe["secrets_included"])
            self.assertEqual(exported_safe["gemini_api_key"], "")
            self.assertEqual(exported_safe["discord_bot_token"], "")
            self.assertEqual(exported_safe["lan_access_pin"], "")
            self.assertEqual(exported_safe["account_credentials"]["1"]["password"], "")

            exported_full = store.export_settings(include_secrets=True)
            self.assertTrue(exported_full["secrets_included"])
            self.assertEqual(exported_full["gemini_api_key"], "AIzaSyDummyTestKey1234567890abcdef")
            self.assertEqual(exported_full["account_credentials"]["1"]["password"], "PlainPass123")

            with mock.patch.dict(os.environ, {"ONLUYEN_DISCORD_BOT_TOKEN": "EnvOverrideToken12345"}):
                self.assertEqual(store.get_secret("discord_bot_token"), "EnvOverrideToken12345")

    def test_upgrade_legacy_config_schema_clamps_values(self):
        upgraded = upgrade_config_dict({"default_hold_seconds": -99, "account_count": 999, "fx_mode": "invalid"})
        self.assertEqual(upgraded["schema_version"], 2)
        self.assertEqual(upgraded["default_hold_seconds"], 0)
        self.assertEqual(upgraded["account_count"], 100)
        self.assertEqual(upgraded["fx_mode"], "auto")


if __name__ == "__main__":
    unittest.main(verbosity=2)
