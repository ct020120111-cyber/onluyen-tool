"""True/False (a/b/c/d -> Đúng/Sai) solver with per-row coordinate verification."""

from __future__ import annotations

import time
from typing import Any

from ...ai.filters import parse_tf
from ..cdp import dispatch_mouse_click
from ..selectors import JS_TF_DOM_CLICK, JS_TF_TARGET_BOX, JS_TF_VERIFY, js_tf_replace
from .base import SolveResult
from .wrong_answer import flip_tf_mapping


def tf_click_and_verify(cdp: Any, key: str, wanted: str, max_attempts: int = 3) -> dict[str, Any]:
    """Click a single True/False row choice (a..d) and verify row state."""
    res: dict[str, Any] = {"key": key, "target": wanted, "method": None, "dispatched": False, "verified": False}
    verify_js = js_tf_replace(JS_TF_VERIFY, key, wanted)
    click_js = js_tf_replace(JS_TF_DOM_CLICK, key, wanted)
    box_js = js_tf_replace(JS_TF_TARGET_BOX, key, wanted)

    pre = cdp.evaluate(verify_js) or {}
    if pre.get("verified"):
        res["method"] = "pre_verified"
        res["verified"] = True
        return res

    for _ in range(max(1, int(max_attempts))):
        dom = cdp.evaluate(click_js) or {}
        if dom.get("ok"):
            res["dispatched"] = True
            res["method"] = "dom:" + str(dom.get("method"))
        time.sleep(0.2)
        v = cdp.evaluate(verify_js) or {}
        if v.get("verified"):
            res["verified"] = True
            res["method"] = f"{res.get('method') or 'verify'}/how={v.get('how')}"
            return res
        box = cdp.evaluate(box_js) or {}
        if box.get("ok"):
            dispatch_mouse_click(cdp, float(box["x"]), float(box["y"]))
            res["dispatched"] = True
            res["method"] = (res.get("method") or "") + "+physical"
            time.sleep(0.25)
            v2 = cdp.evaluate(verify_js) or {}
            if v2.get("verified"):
                res["verified"] = True
                return res
    return res


class TrueFalseSolver:
    kind = "truefalse"

    def detect(self, cdp: Any, detected_kind: str = "") -> bool:
        return detected_kind == "truefalse"

    def solve(self, cdp: Any, raw_answer: str, question: str = "", wrong_mode: bool = False) -> SolveResult:
        pairs = parse_tf(raw_answer)
        if not all(pairs.get(k) for k in ("a", "b", "c", "d")):
            return SolveResult(kind="truefalse", answer="", reason="INCOMPLETE_TF_PARSE")
        if wrong_mode:
            pairs = flip_tf_mapping(pairs, wrong_count=4)

        verified_rows = 0
        dispatched_any = False
        row_logs: list[str] = []
        for k in ("a", "b", "c", "d"):
            r = tf_click_and_verify(cdp, k, pairs[k])
            dispatched_any = dispatched_any or bool(r.get("dispatched"))
            if r.get("verified"):
                verified_rows += 1
            row_logs.append(f"{k}->{pairs[k]}(verified={bool(r.get('verified'))})")

        ans_str = ", ".join(f"{k}) {pairs[k]}" for k in ("a", "b", "c", "d"))
        if wrong_mode:
            ans_str = f"Cố tình sai ({ans_str})"
        return SolveResult(
            kind="truefalse",
            answer=ans_str,
            dispatched=dispatched_any,
            verified=(verified_rows == 4),
            tf_correct_items=verified_rows,
            details={"result": " ".join(row_logs)},
        )
