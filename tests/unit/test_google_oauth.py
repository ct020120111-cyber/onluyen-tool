"""Unit tests for Google OAuth 2.0 loopback auth, state nonces, and hybrid user linking."""

from __future__ import annotations

import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from onluyen.auth.google_oauth import (
    build_google_authorize_url,
    consume_ext_ticket,
    consume_oauth_state,
    create_oauth_state,
    get_google_oauth_client,
    store_ext_ticket,
)
from onluyen.auth.users import AuthService
from onluyen.config import ConfigStore
from onluyen.utils.paths import build_paths


class TestGoogleOAuthUnit(unittest.TestCase):
    def test_encrypted_credentials_and_no_plaintext_secret(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = ConfigStore(paths=build_paths(Path(tmp)))
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("ONLUYEN_GOOGLE_CLIENT_ID", None)
                os.environ.pop("ONLUYEN_GOOGLE_CLIENT_SECRET", None)
                cid, csec = get_google_oauth_client(cfg)
            self.assertTrue(cid.endswith(".apps.googleusercontent.com"))
            self.assertTrue(csec.startswith("GOCSPX-"))

            onluyen_dir = Path(__file__).resolve().parents[2] / "onluyen"
            for py_file in onluyen_dir.rglob("*.py"):
                txt = py_file.read_text(encoding="utf-8")
                self.assertIsNone(re.search(r"GOCSPX-[0-9A-Za-z_-]{16,}", txt), f"Plaintext OAuth secret in {py_file}")

    def test_state_and_ticket_one_time_consumption(self) -> None:
        state = create_oauth_state(source="widget", ticket="t_abc12345")
        url = build_google_authorize_url(state)
        self.assertIn("accounts.google.com/o/oauth2/auth", url)
        self.assertIn("379835639374-1710l0ar95lv2hk4od094ihsr63t1vmt.apps.googleusercontent.com", url)

        info = consume_oauth_state(state)
        self.assertIsNotNone(info)
        self.assertEqual(info["source"], "widget")
        self.assertIsNone(consume_oauth_state(state))

        store_ext_ticket("t_abc12345", "tok_xyz", {"username": "alice"})
        rec = consume_ext_ticket("t_abc12345")
        self.assertIsNotNone(rec)
        self.assertEqual(rec["token"], "tok_xyz")
        self.assertIsNone(consume_ext_ticket("t_abc12345"))

    def test_login_with_google_auto_register_and_email_link(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = build_paths(Path(tmp))
            cfg = ConfigStore(paths=paths)
            events: list[str] = []
            auth = AuthService(config=cfg, paths=paths, discord_notifier=lambda ev, _d: events.append(ev))

            # 1. Brand-new Google sign-in auto-creates account and fires registration + login
            ok1, _m1, u1 = auth.login_with_google("sub_1001", "Alice.Student@gmail.com", name="Alice")
            self.assertTrue(ok1 and u1)
            self.assertEqual(u1["username"], "alice.student")
            self.assertEqual(u1["auth_provider"], "google")
            self.assertIn("registration", events)
            self.assertIn("login", events)

            # 2. Existing standard password user with matching email links seamlessly on Google login
            ok_reg, _mr, _ = auth.register_user("bobuser", "Pass1234!", email="bob.hybrid@gmail.com")
            self.assertTrue(ok_reg)
            ok2, _m2, u2 = auth.login_with_google("sub_2002", "bob.hybrid@gmail.com", name="Bob")
            self.assertTrue(ok2 and u2)
            self.assertEqual(u2["username"], "bobuser")

            # Standard password login still works after linking Google
            ok3, _m3, u3 = auth.login_user("bobuser", "Pass1234!")
            self.assertTrue(ok3 and u3)


if __name__ == "__main__":
    unittest.main()
