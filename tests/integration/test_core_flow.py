"""Integration tests with fake CDP & exam workflow: solving, scoring, submit, recording, and shutdown."""

from __future__ import annotations

import base64
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from onluyen.config import ConfigStore
from onluyen.core.account_worker import AccountRegistry, AccountStopped, ThreadSupervisor, open_account_browser
from onluyen.core.navigation import run_assignment, skip_current_question
from onluyen.core.question_map import QuestionLogger, classify_question_text
from onluyen.core.recorder import MJPEGAVIWriter
from onluyen.core.solvers import EssaySolver, MCQSolver, TrueFalseSolver
from onluyen.core.submit import submit_now
from onluyen.utils.paths import build_paths

_TINY_PNG_B64 = base64.b64encode(
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc```\x00\x00\x00\x04\x00\x01"
    b"\xf6\x178U\x00\x00\x00\x00IEND\xaeB`\x82"
).decode("ascii")


class _FakeExamCDP:
    """State-machine fake CDP implementing enough surface for solvers + run_assignment + submit."""

    def __init__(self) -> None:
        self.step = 1
        self.mcq_selected = False
        self.tf_state = {"a": False, "b": False, "c": False, "d": False}
        self.essay_filled = False
        self.dialog_open = False
        self.submitted = False
        self.calls: list[tuple[str, dict]] = []
        self.click_count = 0

    def call(self, method: str, params: dict | None = None) -> dict:
        self.calls.append((method, params or {}))
        if method == "Page.captureScreenshot":
            return {"data": _TINY_PNG_B64}
        if method == "Input.dispatchMouseEvent":
            p = params or {}
            if p.get("type") == "mouseReleased":
                self.click_count += 1
                x, y = float(p.get("x") or 0), float(p.get("y") or 0)
                if 90 <= x <= 110 and 190 <= y <= 210:
                    self.mcq_selected = True
                elif 590 <= x <= 610 and 590 <= y <= 610:
                    # Reply button clicked -> advance question
                    if self.step == 1 and self.mcq_selected:
                        self.step = 2
                    elif self.step == 2 and all(self.tf_state.values()):
                        self.step = 3
                    elif self.step == 3 and self.essay_filled:
                        self.step = 4
                elif 700 <= x <= 740 and 40 <= y <= 60:
                    self.dialog_open = True
                elif 490 <= x <= 510 and 390 <= y <= 410:
                    self.submitted = True
        return {}

    def evaluate(self, expr: str, await_promise: bool = False, timeout: float = 20.0):
        # 1) Page state snapshot (JS_GET)
        if "text: raw.slice(0, 18000)" in expr or "page_probe" in expr:
            if self.submitted:
                return {"url": "https://app.onluyen.vn/school/test/1", "title": "Result", "text": "Nộp bài thành công", "done": True}
            if self.step == 1:
                return {
                    "url": "https://app.onluyen.vn/school/test/1",
                    "text": "Câu 1: Thủ đô Việt Nam là gì?\nA. TP HCM\nB. Hà Nội\nC. Đà Nẵng\nD. Huế\nTrả lời BỎ QUA",
                    "body": "Câu 1: Thủ đô Việt Nam là gì?\nA. TP HCM\nB. Hà Nội\nC. Đà Nẵng\nD. Huế\nSố câu đã làm: 0",
                    "done": False,
                }
            if self.step == 2:
                return {
                    "url": "https://app.onluyen.vn/school/test/1",
                    "text": "PHẦN II. Chọn Đúng hoặc Sai.\nCâu 2: Xét các mệnh đề.\na) 1+1=2 Đúng Sai b) 2+2=5 Đúng Sai c) 3+3=6 Đúng Sai d) 4+4=9 Đúng Sai\nTrả lời BỎ QUA",
                    "body": "Câu 2: a) Đúng b) Sai c) Đúng d) Sai Số câu đã làm: 1",
                    "done": False,
                }
            if self.step == 3:
                return {
                    "url": "https://app.onluyen.vn/school/test/1",
                    "text": "Câu 3: Hãy viết một đoạn văn ngắn trình bày suy nghĩ của em về việc tự học hiệu quả.\nBài làm\nTrả lời BỎ QUA",
                    "body": "Câu 3: Hãy viết một đoạn văn ngắn trình bày suy nghĩ của em về việc tự học hiệu quả. Bài làm Số câu đã làm: 2",
                    "done": False,
                }
            return {
                "url": "https://app.onluyen.vn/school/test/1",
                "text": "Bạn đã hoàn thành tất cả câu hỏi. Kết thúc",
                "body": "Bạn đã hoàn thành Số câu đã làm: 3",
                "done": True,
            }

        if "seenNumbers" in expr:
            return {"ok": True, "total": 3, "done": min(self.step - 1, 3), "remaining": max(0, 3 - (self.step - 1)), "current": min(self.step, 3), "items": []}
        if "explicitTotal" in expr:
            return {"completed": min(self.step - 1, 3), "total": 3, "remaining": max(0, 3 - (self.step - 1))}
        if "answered: m ?" in expr:
            return {"answered": min(self.step - 1, 3), "qnum": str(self.step), "sig": f"Câu {self.step}", "done": self.step >= 4}
        if "NO_VISIBLE_QUESTION_HEADER" in expr:
            return {"qnum": "" if self.step >= 4 else str(self.step), "qid": f"#{100000 + self.step}", "text": self.evaluate("page_probe").get("text", ""), "reason": "QUESTION_CONTAINER"}
        if "REWRITE_INLINE_BLANK" in expr:
            if self.step == 1:
                return {"kind": "mcq", "reason": "MCQ_MARKERS"}
            if self.step == 2:
                return {"kind": "truefalse", "reason": "TF_CONTROLS", "dung": 4, "sai": 4}
            if self.step == 3:
                return {"kind": "essay", "reason": "ESSAY_PHRASE"}
            return {"kind": None, "reason": "NO_HEADER"}
        if "NO_QUESTION_HEADER" in expr:
            return {"found": False, "reason": "UNANSWERED"}
        if "REPLY_NOT_FOUND" in expr:
            return {"ok": True, "x": 600, "y": 600, "label": "Trả lời", "enabled": True, "exact": True, "hitOk": True}
        if "return { qnum, sig, done, url: location.href };" in expr:
            return {"qnum": str(self.step), "sig": f"Câu {self.step}", "done": self.step >= 4, "url": "https://app.onluyen.vn/school/test/1"}
        if "CHOICE_NOT_FOUND" in expr:
            return {"ok": True, "letter": "B", "x": 100, "y": 200, "source": "radio"}
        if "aria-selected') === 'true'" in expr:
            return {"found": True, "selected": self.mcq_selected}
        if "NO_VERIFY_CANDIDATE" in expr or "NO_TARGET_CANDIDATE" in expr or "cx:r.left+r.width/2" in expr:
            for k in ("a", "b", "c", "d"):
                if f'const Key = String("{k}").toLowerCase()' in expr:
                    if "NO_VERIFY_CANDIDATE" in expr:
                        return {"verified": self.tf_state[k], "how": "mock"}
                    if "cx:r.left+r.width/2" in expr:
                        return {"ok": True, "x": 200, "y": 250}
                    if "NO_TARGET_CANDIDATE" in expr:
                        self.tf_state[k] = True
                        return {"ok": True, "method": "row_scoped_dom"}
        if "EDITOR_NOT_FOUND" in expr:
            self.essay_filled = True
            return {"ok": True, "verified": True, "tag": "TEXTAREA"}
        if "END_BUTTON_NOT_FOUND" in expr:
            return {"ok": True, "exact": True, "enabled": True, "hitOk": True, "x": 720, "y": 50}
        if "SUBMISSION_SUCCESS_TEXT" in expr:
            return {"success": self.submitted, "reason": "SUBMISSION_SUCCESS_TEXT" if self.submitted else "SUCCESS_NOT_FOUND", "text": "Nộp bài thành công" if self.submitted else ""}
        if "CONFIRM_MODAL_NOT_FOUND" in expr or "submitRe" in expr:
            if not self.dialog_open:
                return {"ok": True, "url": "https://app.onluyen.vn/school/test/1", "candidates": []}
            return {
                "ok": True,
                "url": "https://app.onluyen.vn/school/test/1",
                "candidates": [
                    {"sig": "Nộp bài|dialog|62|50", "label": "Nộp bài", "stage": "dialog", "zone": "dialog", "priority": 1, "enabled": True, "hitOk": True, "x": 500, "y": 400}
                ],
            }
        return {}


class TestCoreFlowIntegration(unittest.TestCase):
    def test_solvers_direct_with_fake_cdp(self) -> None:
        cdp = _FakeExamCDP()
        mcq_res = MCQSolver().solve(cdp, "Đáp án: B", wrong_mode=False)
        self.assertTrue(mcq_res.verified)
        cdp.step = 2
        tf_res = TrueFalseSolver().solve(cdp, "a) Đúng, b) Sai, c) Đúng, d) Sai")
        self.assertTrue(tf_res.verified)
        self.assertEqual(tf_res.tf_correct_items, 4)
        cdp.step = 3
        es_res = EssaySolver().solve(cdp, "Đây là đoạn văn mẫu.", kind="essay")
        self.assertTrue(es_res.verified)

    def test_full_assignment_run_scoring_submit_and_screenshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = build_paths(Path(tmp))
            cfg = ConfigStore(paths=paths)
            reg = AccountRegistry(config=cfg)
            acc = reg.list_accounts()[0]
            acc.submit_mode = "manual"
            acc.session_id = "sess_001"
            logger = QuestionLogger(paths.answers_dir / "test_run.txt", account=acc, paths=paths)
            cdp = _FakeExamCDP()

            def _fake_ask(api_key: str, model: str, prompt: str, kind: str = "mcq"):
                class _R:
                    text = (
                        "Đáp án: B"
                        if kind == "mcq"
                        else ("a) Đúng, b) Sai, c) Đúng, d) Sai" if kind == "truefalse" else "Nội dung tự luận hợp lệ.")
                    )
                return _R()

            with patch("onluyen.core.navigation.ask_gemini_api", side_effect=_fake_ask), patch(
                "onluyen.core.navigation.time.sleep", return_value=None
            ), patch("onluyen.core.solvers.mcq.time.sleep", return_value=None), patch(
                "onluyen.core.solvers.truefalse.time.sleep", return_value=None
            ):
                status = run_assignment(
                    cdp,
                    api_key="AIzaFakeKey00001",
                    model="gemini-2.0-flash",
                    ai_mode="api",
                    provider="gemini",
                    logger=logger,
                    account=acc,
                    config=cfg,
                )
            logger.close()
            self.assertEqual(status, "ready_to_end")
            snap = acc.snapshot()
            self.assertEqual(len(acc.question_history), 3)
            self.assertIn("score", snap)
            self.assertEqual(snap["score"]["graded_count"], 3)

            # End & submit one-click test with PNG archival
            acc.cdp = cdp
            acc.set_state("ready_to_end")
            with patch("onluyen.core.submit.time.sleep", return_value=None):
                acc.submit_mode = "auto"
                ok, reason = submit_now(acc, paths=paths)
            self.assertTrue(ok, msg=reason)
            self.assertEqual(acc.state, "submitted")
            self.assertTrue(Path(acc.submitted_screenshot).exists())

            # Logger text file should exist and be non-empty
            log_text = (paths.answers_dir / "test_run.txt").read_text(encoding="utf-8")
            self.assertIn("QUESTION 1", log_text)
            self.assertNotIn("AIzaFakeKey00001", log_text)

    def test_thread_supervisor_clean_shutdown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = build_paths(Path(tmp))
            cfg = ConfigStore(paths=paths)
            cfg.save_api_key_file("gemini", "AIzaFakeKeyForSupervisorTest")
            reg = AccountRegistry(config=cfg)
            sup = ThreadSupervisor(reg)
            acc = reg.list_accounts()[0]
            started_evt = threading.Event()

            def _blocking_browser(account, url, username):
                started_evt.set()
                while not account.stop_event.is_set():
                    time.sleep(0.05)
                raise AccountStopped()

            with patch("onluyen.core.account_worker.open_account_browser", side_effect=_blocking_browser):
                ok, _ = sup.start_account(
                    acc,
                    {"username": "hs1", "password": "pw", "ai_mode": "api", "provider": "gemini", "submit_mode": "manual"},
                )
                self.assertTrue(ok)
                self.assertTrue(started_evt.wait(timeout=2.0))
                t0 = time.monotonic()
                clean_exit = sup.shutdown_all(timeout=3.0)
                self.assertTrue(clean_exit)
                self.assertLess(time.monotonic() - t0, 3.0)
                self.assertEqual(acc.state, "stopped")

    def test_mjpeg_avi_writer_and_classify_helpers(self) -> None:
        self.assertEqual(classify_question_text("Chọn đúng hoặc sai PHẦN II Đúng Sai"), "truefalse")
        self.assertEqual(classify_question_text("Rewrite the sentence without changing meaning"), "rewrite")
        with tempfile.TemporaryDirectory() as tmp:
            avi_path = Path(tmp) / "capture.avi"
            writer = MJPEGAVIWriter(avi_path, fps=2.0)
            # Minimal valid JPEG SOF0 header for width=2, height=2
            fake_jpg = b"\xff\xd8\xff\xc0\x00\x0b\x08\x00\x02\x00\x02\x01\x01\x11\x00\xff\xd9"
            writer.write_frame(fake_jpg)
            writer.close()
            raw = avi_path.read_bytes()
            self.assertTrue(raw.startswith(b"RIFF"))
            self.assertIn(b"AVI ", raw[:16])

    def test_skip_and_missing_browser_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = build_paths(Path(tmp))
            cfg = ConfigStore(paths=paths)
            reg = AccountRegistry(config=cfg)
            acc = reg.list_accounts()[0]
            with patch("onluyen.core.account_worker.launch_isolated_browser", side_effect=RuntimeError("No Chrome")), patch(
                "onluyen.core.account_worker.time.sleep", return_value=None
            ):
                with self.assertRaises(RuntimeError):
                    open_account_browser(acc, "https://app.onluyen.vn", "student1")

        res = skip_current_question(_FakeExamCDP(), verification_timeout=0.05)
        self.assertIn("ok", res)


if __name__ == "__main__":
    unittest.main()
