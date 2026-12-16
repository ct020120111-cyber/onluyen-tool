"""Essay and inline sentence-rewrite solver via CDP rich/input injection."""

from __future__ import annotations

import json
from typing import Any

from ...ai.filters import clean_ai_answer
from .base import SolveResult

JS_FILL_ESSAY_OR_REWRITE = r"""((val, kind) => {
  const sels = kind === 'rewrite'
    ? ['input[type="text"]:not([disabled]):not([readonly])', 'input:not([type]):not([disabled]):not([readonly])']
    : ['.ck-editor__editable', '.cke_editable', '[contenteditable="true"]', 'textarea:not([disabled]):not([readonly])'];
  for (const s of sels) {
    const el = document.querySelector(s);
    if (!el || el.offsetParent === null) continue;
    el.focus();
    if (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA') {
      el.value = val;
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
      return { ok: true, verified: el.value.trim().length > 0, tag: el.tagName };
    }
    el.textContent = val;
    el.dispatchEvent(new InputEvent('input', { bubbles: true, data: val }));
    return { ok: true, verified: (el.innerText || el.textContent || '').trim().length > 0, tag: el.tagName };
  }
  return { ok: false, verified: false, reason: 'EDITOR_NOT_FOUND' };
})(__VAL_JSON__, __KIND_JSON__)"""


class EssaySolver:
    kind = "essay"

    def detect(self, cdp: Any, detected_kind: str = "") -> bool:
        return detected_kind in ("essay", "rewrite")

    def solve(self, cdp: Any, raw_answer: str, question: str = "", wrong_mode: bool = False, kind: str = "essay") -> SolveResult:
        cleaned = clean_ai_answer(raw_answer, kind=kind, question=question)
        if not cleaned:
            return SolveResult(kind=kind, answer="", reason="EMPTY_CLEANED_ANSWER")
        if wrong_mode:
            cleaned = "Không xác định."
        script = (
            JS_FILL_ESSAY_OR_REWRITE.replace("__VAL_JSON__", json.dumps(cleaned, ensure_ascii=False))
            .replace("__KIND_JSON__", json.dumps(kind))
        )
        res = cdp.evaluate(script) or {}
        ans_label = f"Cố tình sai ({cleaned})" if wrong_mode else cleaned
        return SolveResult(
            kind=kind,
            answer=ans_label,
            dispatched=bool(res.get("ok")),
            verified=bool(res.get("verified")),
            reason=str(res.get("reason") or ("FILLED" if res.get("verified") else "FILL_NOT_VERIFIED")),
        )
