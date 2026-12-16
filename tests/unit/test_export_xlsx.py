"""Unit tests verifying 2-sheet XLSX structure, cell values, and recovery masking via openpyxl."""

import io
import json
import pathlib
import tempfile
import unittest

import openpyxl

from onluyen.config import ConfigStore
from onluyen.export.xlsx import build_accounts_snapshot_xlsx, mask_recovery_password
from onluyen.utils.paths import build_paths

FIXTURE_DIR = pathlib.Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "legacy_v2"


class FakeAccount:
    def __init__(self, number, username="", display_name="", state="done"):
        self.number = number
        self.username = username
        self.display_name = display_name
        self.state = state


class ExportXlsxTests(unittest.TestCase):
    def test_xlsx_two_sheets_readable_by_openpyxl_with_vietnamese_unicode(self):
        with tempfile.TemporaryDirectory() as td:
            paths = build_paths(root=td)
            paths.ensure_dirs()
            paths.dashboard_settings_file.write_text(
                (FIXTURE_DIR / "dashboard_settings.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            cfg = ConfigStore(paths)
            auth_data = json.loads((FIXTURE_DIR / "tool_users.json").read_text(encoding="utf-8"))
            accounts = [FakeAccount(1, "sv_nguyen_van_a@edu.vn", "Nguyễn Văn A", "finished")]

            raw = build_accounts_snapshot_xlsx(auth_data, accounts=accounts, config=cfg, mask_recovery=False)
            wb = openpyxl.load_workbook(io.BytesIO(raw))
            self.assertEqual(wb.sheetnames, ["TK_Tool", "TK_OnLuyen"])

            s1 = wb["TK_Tool"]
            s2 = wb["TK_OnLuyen"]
            self.assertEqual(s1["A1"].value, "STT")
            self.assertEqual(s1["B1"].value, "Tài khoản Tool (User)")
            self.assertEqual(s1["C1"].value, "Mật khẩu (Khôi phục)")
            # Find hocsinh_demo row and confirm readable recovery password by default
            found_demo = False
            for r in range(2, s1.max_row + 1):
                if s1.cell(r, 2).value == "hocsinh_demo":
                    found_demo = True
                    self.assertEqual(s1.cell(r, 3).value, "DemoUserPass!123")
            self.assertTrue(found_demo)

            self.assertEqual(s2["C2"].value, "HocSinhTest1")
            self.assertEqual(s2["D2"].value, "sv_nguyen_van_a@edu.vn")

            # Now test masking toggle
            raw_masked = build_accounts_snapshot_xlsx(auth_data, accounts=accounts, config=cfg, mask_recovery=True)
            wb_m = openpyxl.load_workbook(io.BytesIO(raw_masked))
            s1_m = wb_m["TK_Tool"]
            for r in range(2, s1_m.max_row + 1):
                if s1_m.cell(r, 2).value == "hocsinh_demo":
                    self.assertEqual(s1_m.cell(r, 3).value, mask_recovery_password("DemoUserPass!123"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
