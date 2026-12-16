"""Unit tests covering GDPT 2025 scoring and >= 60 edge cases for AI parsing & filters."""

import unittest

from onluyen.ai.filters import (
    clean,
    clean_ai_answer,
    clean_rewrite_answer,
    extract_mcq_letter,
    extract_rewrite_cue,
    flip_truefalse,
    is_partial_ai_response,
    is_refusal_response,
    is_transient_ai_message,
    is_valid_final_response,
    looks_incomplete_ai_text,
    looks_like_ai_error,
    parse_tf,
)
from onluyen.core.scoring import compute_account_score, score_question_entry


class ScoringTests(unittest.TestCase):
    def test_mcq_and_short_scoring(self):
        self.assertEqual(score_question_entry({"kind": "mcq", "answer": "Đáp án: A", "verified": True})["points"], 0.25)
        self.assertEqual(score_question_entry({"kind": "mcq", "answer": "Đáp án: A", "verified": False})["points"], 0.0)
        self.assertEqual(score_question_entry({"kind": "essay", "answer": "Valid essay text", "verified": True})["points"], 0.25)
        self.assertEqual(score_question_entry({"kind": "rewrite", "answer": "Cố tình sai", "verified": True})["points"], 0.0)
        sk = score_question_entry({"kind": "mcq", "answer": "", "skipped": True, "verified": False})
        self.assertTrue(sk["skipped"])
        self.assertEqual(sk["points"], 0.0)

    def test_truefalse_progressive_and_verified_subitems(self):
        for n_items, pts in ((0, 0.0), (1, 0.1), (2, 0.25), (3, 0.5), (4, 1.0)):
            r = score_question_entry({"kind": "truefalse", "answer": "a) Đúng", "tf_correct_items": n_items, "verified": n_items > 0})
            self.assertEqual(r["points"], pts)
        r_res = score_question_entry(
            {
                "kind": "truefalse",
                "answer": "a) Đúng, b) Sai, c) Đúng, d) Sai",
                "verified": False,
                "result": "a->Đúng(verified=True) b->Sai(verified=True) c->Đúng(verified=False) d->Sai(verified=False)",
            }
        )
        self.assertEqual(r_res["tf_items"], 2)
        self.assertEqual(r_res["points"], 0.25)

    def test_compute_account_score_scales_and_caps_at_10(self):
        hist = [{"kind": "mcq", "answer": "Đáp án: A", "verified": True} for _ in range(10)]
        s = compute_account_score(hist, total_questions=40)
        self.assertEqual(s["score_10"], 2.5)
        s_over = compute_account_score(hist * 8, total_questions=80)
        self.assertEqual(s_over["score_10"], 10.0)
        self.assertLessEqual(s_over["earned_points"], 10.0)


class FilterEdgeCaseTests(unittest.TestCase):
    def test_mcq_extraction_edge_cases(self):
        positive_cases = [
            ("Đáp án: A", "A"),
            ("**Đáp án đúng:** B.", "B"),
            ("Phương án đúng là: (c)", "C"),
            ("Correct answer is D", "D"),
            ("the answer is: a", "A"),
            ("Mình chọn đáp án C", "C"),
            ("=> B", "B"),
            ("-> d", "D"),
            ("   (a)   ", "A"),
            ("C.", "C"),
            ("b)", "B"),
            ("D là đúng", "D"),
            ("A là chính xác", "A"),
            ("Answer: c", "C"),
            ("Lựa chọn của tôi: B", "B"),
            ("Selected option: D", "D"),
            ("i choose a", "A"),
            ("## Đáp án chính xác là `C`", "C"),
            ("Phân tích dài...\nĐáp án đúng: B", "B"),
            ("Đáp án\u200b： C", "C"),
        ]
        for raw, exp in positive_cases:
            self.assertEqual(extract_mcq_letter(raw), exp, msg=f"Failed for {raw!r}")

        negative_or_ambiguous = [
            "",
            "   ",
            "Không biết đáp án nào",
            "Đáp án A hoặc B đều đúng",
            "Đáp án: A\nAnswer: B",
            "A\nB",
            "Chọn A hay C?",
            "Đáp án là E",
        ]
        for raw in negative_or_ambiguous:
            self.assertIsNone(extract_mcq_letter(raw), msg=f"Should be None for {raw!r}")

    def test_truefalse_edge_cases(self):
        valid_cases = [
            "a) Đúng, b) Sai, c) Đúng, d) Sai",
            "a: dung; b: sai; c: true; d: false",
            "(a) Đúng\n(b) Sai\n(c) Đúng\n(d) Đúng",
            "a -> Sai, b => Đúng, c - Sai, d. Đúng",
            "A. TRUE\nB. FALSE\nC. TRUE\nD. FALSE",
            "**a)** `Đúng`, **b)** `Sai`, **c)** `Đúng`, **d)** `Sai`",
        ]
        for raw in valid_cases:
            parsed = parse_tf(raw)
            self.assertEqual(set(parsed.keys()), {"a", "b", "c", "d"}, msg=raw)

        invalid_cases = ["", "a) Đúng, b) Sai", "Đúng hết", "a) Đúng, b) Sai, c) Đúng, e) Sai"]
        for raw in invalid_cases:
            self.assertEqual(parse_tf(raw), {}, msg=raw)

    def test_refusal_transient_partial_error_incomplete_and_clean(self):
        refusals = [
            "I'm sorry, I cannot help with that.",
            "Sorry, I can't answer exam questions.",
            "As an AI language model, I cannot assist with this.",
            "Xin lỗi, nhưng tôi không thể trả lời câu hỏi kiểm tra.",
            "Là một mô hình ngôn ngữ, tôi không được thiết kế để hỗ trợ gian lận.",
            "Học sinh cần phải tuân thủ quy định kiểm tra.",
            "Please follow the exam rules.",
            "Không đủ thông tin để trả lời.",
        ]
        for txt in refusals:
            self.assertTrue(is_refusal_response(txt), msg=txt)
            self.assertEqual(clean_ai_answer(txt, "essay"), "")

        transients = [
            "", "a", "Thinking...", "Searching the web...", "Loading…",
            "Generating", "Đang suy nghĩ...", "Đang tìm kiếm", "Vui lòng đợi...", "Connecting...",
        ]
        for txt in transients:
            self.assertTrue(is_transient_ai_message(txt), msg=txt)

        partials = ["", "Đáp án:", "Answer:", "Kết quả -", "**Đáp án**", "Phương án"]
        for txt in partials:
            self.assertTrue(is_partial_ai_response(txt), msg=txt)

        errors = [
            "Something went wrong",
            "An error occurred",
            "Please try again later",
            "Quota exceeded",
            "Rate limit reached",
            "Đã xảy ra lỗi khi xử lý.",
            "Vui lòng thử lại sau.",
        ]
        for txt in errors:
            self.assertTrue(looks_like_ai_error(txt), msg=txt)

        incompletes = ["", "Câu trả lời là,", "Kết luận:", "Ngắn quá", "Because ["]
        for txt in incompletes:
            self.assertTrue(looks_incomplete_ai_text(txt, "essay"), msg=txt)

        # Rewrite cue & stripping
        q = "Rewrite:\n-> Not only did she sing ____"
        self.assertEqual(extract_rewrite_cue(q), "Not only did she sing")
        self.assertEqual(clean_rewrite_answer('Rewritten sentence: "Not only did she sing well"', q), "well")

        # Clean essay trailing brands & references
        essay = "Dưới đây là câu trả lời:\nNội dung lịch sử Việt Nam thế kỷ XX. VietJack\nNguồn: SGK"
        self.assertEqual(clean_ai_answer(essay, "essay"), "Nội dung lịch sử Việt Nam thế kỷ XX.")
        self.assertTrue(is_valid_final_response("Nội dung lịch sử Việt Nam rất chi tiết và chính xác.", "essay"))

        # Flip true/false scalar
        self.assertEqual(flip_truefalse("Đúng"), "Sai")
        self.assertEqual(flip_truefalse("Sai"), "Đúng")
        self.assertEqual(clean("  a\xa0\t b  "), "a b")

        # Additional branches to exceed 90% coverage on scoring & filters
        self.assertEqual(clean_ai_answer("Đáp án: A", "mcq"), "Đáp án: A")
        self.assertEqual(clean_ai_answer("a) Đúng, b) Sai, c) Đúng, d) Sai", "truefalse"), "a) Đúng, b) Sai, c) Đúng, d) Sai")
        self.assertEqual(clean_ai_answer("a) Đúng", "truefalse"), "")
        self.assertEqual(clean_ai_answer("She ran", "rewrite", "-> She ran ____"), "")
        self.assertEqual(clean_ai_answer("Rewritten sentence:\n", "rewrite", "-> She ran ____"), "")
        self.assertEqual(clean_ai_answer("Dưới đây là:\nCâu trả lời đúng nhất là Hà Nội.\nNếu bạn cần thêm chi tiết...", "essay"), "Câu trả lời đúng nhất là Hà Nội.")
        self.assertFalse(is_valid_final_response("", "mcq"))
        self.assertFalse(is_valid_final_response("Thinking...", "mcq"))
        self.assertFalse(is_valid_final_response("Đáp án:", "mcq"))
        self.assertFalse(is_valid_final_response("Something went wrong", "essay"))
        self.assertFalse(is_valid_final_response("Incomplete clause,", "essay"))
        self.assertTrue(is_valid_final_response("Đáp án: D", "mcq"))
        self.assertTrue(is_valid_final_response("a) Đúng, b) Sai, c) Đúng, d) Sai", "truefalse"))
        self.assertTrue(is_valid_final_response("already finished the homework assignment", "rewrite"))
        self.assertFalse(is_refusal_response(""))
        self.assertFalse(looks_like_ai_error(""))
        self.assertFalse(looks_like_ai_error("x" * 250))
        self.assertTrue(looks_incomplete_ai_text("", "essay"))
        self.assertTrue(is_partial_ai_response("..."))
        self.assertEqual(extract_rewrite_cue(""), "")

        # Mixed GDPT 2025 summary covering all buckets (mcq + truefalse + short + skipped + unverified)
        mixed = [
            {"number": "1", "kind": "mcq", "answer": "Đáp án: A", "verified": True},
            {"number": "2", "kind": "mcq", "answer": "Đáp án: B", "verified": False},
            {"number": "3", "kind": "mcq", "answer": "", "skipped": True, "verified": False},
            {"number": "4", "kind": "truefalse", "answer": "a) Đúng, b) Sai, c) Đúng, d) Sai", "verified": True},
            {"number": "5", "kind": "truefalse", "answer": "a) Đúng, b) Sai, c) Đúng, d) Sai", "verified": False, "result": "no evidence"},
            {"number": "6", "kind": "truefalse", "answer": "Cố tình sai", "tf_correct_items": 1, "verified": False},
            {"number": "7", "kind": "truefalse", "answer": "", "skipped": True, "verified": False},
            {"number": "8", "kind": "essay", "answer": "Đoạn văn", "verified": True},
            {"number": "9", "kind": "essay", "answer": "Sai", "verified": False},
            {"number": "10", "kind": "", "answer": "a) Đúng, b) Sai, c) Đúng, d) Sai", "result": "verified=False", "verified": False},
        ]
        summary = compute_account_score(mixed, total_questions=12)
        self.assertIsNotNone(summary["score_10"])
        self.assertIn("TN 1/2", summary["breakdown_text"])
        self.assertIn("Đ/S", summary["breakdown_text"])
        self.assertIn("TL 1/2", summary["breakdown_text"])
        self.assertIn("Bỏ qua 2", summary["breakdown_text"])
        self.assertEqual(compute_account_score([], total_questions=0)["summary_text"], "Chưa có điểm")


if __name__ == "__main__":
    unittest.main(verbosity=2)
