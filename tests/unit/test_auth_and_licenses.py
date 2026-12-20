"""Unit tests for onluyen.auth: PBKDF2, PIN upgrade, licenses, device_id, SQLite migration, rate limits."""

import importlib.util
import pathlib
import shutil
import sqlite3
import tempfile
import threading
import unittest

from onluyen.auth.db import init_and_migrate_auth_db, open_auth_db
from onluyen.auth.device import stable_host_device_id
from onluyen.auth.licenses import (
    current_dynamic_key,
    generate_signed_license_key,
    match_dynamic_key,
    match_vip_key,
    verify_signed_license_key,
)
from onluyen.auth.passwords import hash_admin_pin, verify_admin_pin
from onluyen.auth.users import AuthService
from onluyen.config import ConfigStore
from onluyen.utils.paths import build_paths

ROOT = pathlib.Path(__file__).resolve().parents[2]
LEGACY_PATH = ROOT / "legacy" / "auto onluyen 2.0 - Termux.py"
FIXTURE_DIR = ROOT / "tests" / "fixtures" / "legacy_v2"


class AuthLicenseTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.paths = build_paths(root=self._td.name)
        self.paths.ensure_dirs()
        self.config = ConfigStore(self.paths)
        self.auth = AuthService(config=self.config, paths=self.paths)

    def tearDown(self):
        self._td.cleanup()

    def test_legacy_fixture_user_login_and_device_id_parity(self):
        for f in FIXTURE_DIR.iterdir():
            if f.is_file():
                shutil.copy2(f, self.paths.data_dir / f.name)
        self.config.reload()
        svc = AuthService(config=self.config, paths=self.paths)

        # Login with password hashed by legacy v2.0.2
        ok, msg, user = svc.login_user("hocsinh_demo", "DemoUserPass!123")
        self.assertTrue(ok, msg)
        self.assertEqual(user["username"], "hocsinh_demo")
        self.assertTrue(user["license"]["active"])

        # Same host hardware ID when no saved .onluyen_device_id override exists
        with tempfile.TemporaryDirectory() as clean_td:
            clean_paths = build_paths(root=clean_td)
            clean_paths.ensure_dirs()
            id1 = stable_host_device_id(clean_paths)
            id2 = stable_host_device_id(clean_paths)
            self.assertEqual(id1, id2)
            self.assertEqual(len(id1), 16)

    def test_device_id_matches_legacy_algorithm_verbatim(self):
        with tempfile.TemporaryDirectory() as tmp1, tempfile.TemporaryDirectory() as tmp2:
            runner = pathlib.Path(tmp1) / "legacy.py"
            shutil.copy2(LEGACY_PATH, runner)
            spec = importlib.util.spec_from_file_location("legacy_dev_cmp", str(runner))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            mod.DEVICE_ID_FILE = pathlib.Path(tmp1) / ".onluyen_device_id"
            mod.DEVICE_ID_FILE.unlink(missing_ok=True)
            legacy_id = mod._stable_host_device_id()

            p2 = build_paths(root=tmp2)
            p2.ensure_dirs()
            new_id = stable_host_device_id(p2)
            self.assertEqual(new_id, legacy_id)

    def test_admin_pin_legacy_sha256_upgrades_to_salted_pbkdf2(self):
        import hashlib

        legacy_pin_sha = hashlib.sha256(b"SecretPin789").hexdigest()
        self.config.set_secret("admin_pin_hash", legacy_pin_sha)
        self.assertFalse(self.auth.verify_admin_pin("WrongPin"))
        self.assertTrue(self.auth.verify_admin_pin("SecretPin789"))

        upgraded = str(self.config.get_secret("admin_pin_hash"))
        self.assertTrue(upgraded.startswith("pbkdf2_sha256$"))
        self.assertTrue(self.auth.verify_admin_pin("SecretPin789"))

        salted = hash_admin_pin("NewPin!123")
        ok2, up2 = verify_admin_pin("NewPin!123", salted)
        self.assertTrue(ok2)
        self.assertIsNone(up2)

    def test_login_rate_limiting_blocks_brute_force(self):
        ok, _, _ = self.auth.register_user("student_rl", "ValidPass1!")
        self.assertTrue(ok)
        for _ in range(9):
            ok_l, _, _ = self.auth.login_user("student_rl", "Wrong", rate_key="10.0.0.5")
            self.assertFalse(ok_l)
        # 10th failure triggers block
        ok_10, msg_10, _ = self.auth.login_user("student_rl", "Wrong", rate_key="10.0.0.5")
        self.assertFalse(ok_10)
        self.assertIn("Khóa tạm", msg_10)
        # Even correct password blocked during cooldown
        ok_11, msg_11, _ = self.auth.login_user("student_rl", "ValidPass1!", rate_key="10.0.0.5")
        self.assertFalse(ok_11)
        self.assertIn("đợi", msg_11)

    def test_migration_from_legacy_json_is_idempotent(self):
        shutil.copy2(FIXTURE_DIR / "tool_users.json", self.paths.tool_auth_file)
        r1 = init_and_migrate_auth_db(self.paths, backup=False)
        r2 = init_and_migrate_auth_db(self.paths, backup=True)
        self.assertEqual(r1["counts"]["users"], r2["counts"]["users"])
        self.assertGreaterEqual(r1["counts"]["users"], 2)
        conn = open_auth_db(self.paths)
        try:
            ver = conn.execute("PRAGMA user_version").fetchone()[0]
            self.assertEqual(ver, 2)
        finally:
            conn.close()

    def test_license_signed_dynamic_vip_and_tamper(self):
        key = generate_signed_license_key("hocsinh_a", hours=12, key_id="K01")
        info = verify_signed_license_key(key)
        self.assertIsNotNone(info)
        self.assertEqual(info["target_user"], "hocsinh_a")
        tampered = key[:-1] + ("Z" if key[-1] != "Z" else "A")
        self.assertIsNone(verify_signed_license_key(tampered))

        dyn = current_dynamic_key(secret="TEST-SEC", rotate_seconds=300, now=1700000000.0)
        self.assertTrue(match_dynamic_key(dyn["key"], secret="TEST-SEC", rotate_seconds=300, now=1700000005.0))
        self.assertFalse(match_dynamic_key("DYN-00000-00000", secret="TEST-SEC"))
        self.assertEqual(match_vip_key("vip-pass", ["VIP-PASS"]), "VIP-PASS")

    def test_concurrent_user_registrations_no_db_locked_crash(self):
        errors = []

        def worker(i):
            try:
                ok, msg, _ = self.auth.register_user(f"conc_user_{i}", "Secret!123")
                if not ok:
                    errors.append(msg)
            except sqlite3.Error as exc:
                errors.append(repr(exc))

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])

    def test_restore_user_license_from_registry_on_login(self):
        from onluyen.auth.licenses import restore_user_license_from_registry

        ok, _, _ = self.auth.register_user("lostkey_user", "Pass123!")
        self.assertTrue(ok)
        data = self.auth.load_auth()
        data["used_keys"]["KEY-RESTORE-1"] = {
            "key": "KEY-RESTORE-1",
            "key_type": "issued",
            "username": "lostkey_user",
            "username_key": "lostkey_user",
            "permanent": True,
            "activated_at": 1700000000.0,
            "activated_at_str": "01/01/2025",
            "bound_device_id": "DEV-AAA",
            "bound_device_summary": "Phone",
        }
        data["users"]["lostkey_user"]["license"] = {}
        self.auth.save_auth(data)

        ok_l, _, user_info = self.auth.login_user("lostkey_user", "Pass123!", client_device_id="DEV-AAA")
        self.assertTrue(ok_l)
        self.assertEqual(user_info["license"]["key"], "KEY-RESTORE-1")
        self.assertTrue(user_info["license"]["active"])

        # Never restore over an Admin-deleted license
        u_del = {"username": "u_del", "role": "user", "license": {"deleted_by_admin": True}}
        self.assertFalse(restore_user_license_from_registry(data, u_del, "lostkey_user"))

    def test_android_deterministic_device_id(self):
        from pathlib import Path
        from unittest.mock import patch

        from onluyen.auth.device import stable_host_device_id

        with tempfile.TemporaryDirectory() as td1, tempfile.TemporaryDirectory() as td2:
            p1 = build_paths(root=Path(td1))
            p2 = build_paths(root=Path(td2))
            with patch("onluyen.auth.device.os.name", "posix"), patch.dict(
                "os.environ", {"ONLUYEN_ANDROID_ID": "abc123def4567890"}
            ):
                id1 = stable_host_device_id(paths=p1)
                id2 = stable_host_device_id(paths=p2)
            self.assertEqual(id1, id2)
            self.assertEqual(len(id1), 16)


if __name__ == "__main__":
    unittest.main(verbosity=2)
