"""Pure Vietnam GDPT 2025 / OnLuyen scoring functions without I/O side effects.

Public interface:
- ``score_question_entry(item) -> dict``
- ``compute_account_score(history, total_questions=0) -> dict``
"""

from __future__ import annotations

import re
from typing import Any

from ..ai.filters import parse_tf

MCQ_POINTS = 0.25
SHORT_POINTS = 0.25
TF_PROGRESSIVE_POINTS = {0: 0.0, 1: 0.1, 2: 0.25, 3: 0.5, 4: 1.0}


def extract_tf_verified_items(item: dict[str, Any] | None) -> int | None:
    """Count verified a/b/c/d True-False sub-items from explicit field or DOM result string."""
    raw = (item or {}).get("tf_correct_items")
    if raw is not None:
        try:
            return max(0, min(4, int(raw)))
        except (TypeError, ValueError):
            pass
    res_low = str((item or {}).get("result") or "").lower()
    if not res_low:
        return None
    hits = len(re.findall(r"verified\s*=\s*true", res_low))
    if hits > 0 or "verified=" in res_low:
        return max(0, min(4, hits))
    return None


def score_question_entry(item: dict[str, Any] | None) -> dict[str, Any]:
    """Score one recorded question using Vietnam GDPT 2025 / OnLuyen rules."""
    kind = str((item or {}).get("kind") or "").strip().lower()
    skipped = bool((item or {}).get("skipped"))
    verified = bool((item or {}).get("verified"))
    ans_text = str((item or {}).get("answer") or "")
    ans_low = ans_text.lower()
    res_low = str((item or {}).get("result") or "").lower()
    is_intentional_wrong = ("cố tình sai" in ans_low) or ("co tinh sai" in ans_low)

    if not kind:
        if parse_tf(ans_text) or ("verified=" in res_low and re.search(r"\b[a-d]\s*(?:->|=|:)", res_low)):
            kind = "truefalse"

    if kind == "truefalse":
        max_pts = 1.0
        extracted_tf = extract_tf_verified_items(item)
        has_tf_evidence = verified or (extracted_tf is not None and extracted_tf > 0)
        if skipped and not (has_tf_evidence and ans_text):
            return {
                "kind": "truefalse",
                "graded": False,
                "skipped": True,
                "correct": False,
                "wrong": False,
                "points": 0.0,
                "max_points": 0.0,
                "tf_items": 0,
            }
        if is_intentional_wrong:
            tf_items = (
                int(extracted_tf)
                if (item or {}).get("tf_correct_items") is not None and extracted_tf is not None
                else 0
            )
            pts = TF_PROGRESSIVE_POINTS.get(tf_items, 0.0)
            return {
                "kind": "truefalse",
                "graded": True,
                "skipped": False,
                "correct": False,
                "wrong": True,
                "points": pts,
                "max_points": max_pts,
                "tf_items": tf_items,
            }
        if has_tf_evidence:
            if (item or {}).get("tf_correct_items") is not None and extracted_tf is not None:
                tf_items = int(extracted_tf)
            elif extracted_tf is not None and (extracted_tf > 0 or not verified):
                tf_items = int(extracted_tf)
            else:
                tf_items = 4
            pts = TF_PROGRESSIVE_POINTS.get(tf_items, 0.0)
            return {
                "kind": "truefalse",
                "graded": True,
                "skipped": False,
                "correct": tf_items == 4,
                "wrong": tf_items == 0,
                "points": pts,
                "max_points": max_pts,
                "tf_items": tf_items,
            }
        return {
            "kind": "truefalse",
            "graded": True,
            "skipped": False,
            "correct": False,
            "wrong": True,
            "points": 0.0,
            "max_points": max_pts,
            "tf_items": 0,
        }

    bucket = "mcq" if kind == "mcq" else "short"
    max_pts = MCQ_POINTS if bucket == "mcq" else SHORT_POINTS
    if skipped and not (verified and ans_text):
        return {
            "kind": bucket,
            "graded": False,
            "skipped": True,
            "correct": False,
            "wrong": False,
            "points": 0.0,
            "max_points": 0.0,
            "tf_items": 0,
        }
    if is_intentional_wrong or not verified:
        return {
            "kind": bucket,
            "graded": True,
            "skipped": False,
            "correct": False,
            "wrong": True,
            "points": 0.0,
            "max_points": max_pts,
            "tf_items": 0,
        }
    return {
        "kind": bucket,
        "graded": True,
        "skipped": False,
        "correct": True,
        "wrong": False,
        "points": max_pts,
        "max_points": max_pts,
        "tf_items": 0,
    }


def compute_account_score(history: list[dict[str, Any]] | None, total_questions: int = 0) -> dict[str, Any]:
    """Aggregate GDPT 2025 / OnLuyen score summary across an account's question history."""
    mcq = {"count": 0, "correct": 0, "wrong": 0, "points": 0.0, "max_points": 0.0}
    tf = {"count": 0, "correct_full": 0, "wrong": 0, "points": 0.0, "max_points": 0.0, "items_correct": 0}
    short = {"count": 0, "correct": 0, "wrong": 0, "points": 0.0, "max_points": 0.0}
    skipped_count = 0
    skipped_weight = 0.0
    unverified_count = 0
    per_question: list[dict[str, Any]] = []

    for item in (history or []):
        res = score_question_entry(item)
        if res["skipped"]:
            skipped_count += 1
            skipped_weight += 1.0 if res["kind"] == "truefalse" else MCQ_POINTS
            per_question.append(
                {
                    "number": str(item.get("number") or "?"),
                    "kind": res["kind"],
                    "points": 0.0,
                    "max_points": 0.0,
                    "status": "skipped",
                }
            )
            continue
        if not item.get("verified") and "cố tình sai" not in str(item.get("answer") or "").lower():
            unverified_count += 1
        bucket = res["kind"]
        if bucket == "mcq":
            mcq["count"] += 1
            mcq["correct"] += 1 if res["correct"] else 0
            mcq["wrong"] += 1 if res["wrong"] else 0
            mcq["points"] = round(mcq["points"] + res["points"], 4)
            mcq["max_points"] = round(mcq["max_points"] + res["max_points"], 4)
        elif bucket == "truefalse":
            tf["count"] += 1
            tf["correct_full"] += 1 if res["correct"] else 0
            tf["wrong"] += 1 if res["wrong"] else 0
            tf["items_correct"] += res["tf_items"]
            tf["points"] = round(tf["points"] + res["points"], 4)
            tf["max_points"] = round(tf["max_points"] + res["max_points"], 4)
        else:
            short["count"] += 1
            short["correct"] += 1 if res["correct"] else 0
            short["wrong"] += 1 if res["wrong"] else 0
            short["points"] = round(short["points"] + res["points"], 4)
            short["max_points"] = round(short["max_points"] + res["max_points"], 4)

        status = (
            "correct"
            if res["points"] >= res["max_points"] and res["max_points"] > 0
            else ("partial" if res["points"] > 0 else "wrong")
        )
        per_question.append(
            {
                "number": str(item.get("number") or "?"),
                "kind": bucket,
                "points": round(res["points"], 2),
                "max_points": round(res["max_points"], 2),
                "status": status,
            }
        )

    graded_count = mcq["count"] + tf["count"] + short["count"]
    total_q = max(int(total_questions or 0), graded_count + skipped_count)
    remaining_unseen = max(0, total_q - (graded_count + skipped_count))
    raw_earned = mcq["points"] + tf["points"] + short["points"]
    observed_max = round(mcq["max_points"] + tf["max_points"] + short["max_points"], 4)
    assignment_max_weight = round(observed_max + skipped_weight + remaining_unseen * MCQ_POINTS, 4)

    score_10 = (
        min(10.0, round(raw_earned * 10.0 / assignment_max_weight, 2))
        if (assignment_max_weight > 0 and graded_count > 0)
        else None
    )
    accuracy_10 = (
        min(10.0, round(raw_earned * 10.0 / observed_max, 2))
        if (observed_max > 0 and graded_count > 0)
        else None
    )
    if assignment_max_weight > 10.0:
        cap_scale = 10.0 / assignment_max_weight
        earned_points = min(10.0, round(raw_earned * cap_scale, 2))
        max_points = 10.0
    else:
        earned_points = min(10.0, round(raw_earned, 2))
        max_points = min(10.0, round(assignment_max_weight, 2))

    mcq["points"] = min(10.0, round(mcq["points"], 2))
    mcq["max_points"] = min(10.0, round(mcq["max_points"], 2))
    tf["points"] = min(10.0, round(tf["points"], 2))
    tf["max_points"] = min(10.0, round(tf["max_points"], 2))
    short["points"] = min(10.0, round(short["points"], 2))
    short["max_points"] = min(10.0, round(short["max_points"], 2))

    parts = []
    if mcq["count"]:
        parts.append(f"TN {mcq['correct']}/{mcq['count']} ({mcq['points']:.2f}đ)")
    if tf["count"]:
        parts.append(f"Đ/S {tf['correct_full']}/{tf['count']} ({tf['items_correct']}/{tf['count'] * 4} ý · {tf['points']:.2f}đ)")
    if short["count"]:
        parts.append(f"TL {short['correct']}/{short['count']} ({short['points']:.2f}đ)")
    if skipped_count:
        parts.append(f"Bỏ qua {skipped_count}")
    breakdown_text = " · ".join(parts) if parts else "Chưa có câu được chấm"
    summary_text = f"{score_10:.2f}/10 ({earned_points:.2f}/{max_points:.2f}đ)" if score_10 is not None else "Chưa có điểm"

    return {
        "score_10": score_10,
        "accuracy_10": accuracy_10,
        "earned_points": earned_points,
        "max_points": max_points,
        "graded_count": graded_count,
        "total_questions": total_q,
        "skipped_count": skipped_count,
        "unverified_count": unverified_count,
        "mcq": mcq,
        "truefalse": tf,
        "short": short,
        "breakdown_text": breakdown_text,
        "summary_text": summary_text,
        "per_question": per_question[-60:],
    }
