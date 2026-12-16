"""Multiple-choice (A/B/C/D) question solver with CDP mouse click + state verification."""

from __future__ import annotations

import json
import time
from typing import Any

from ...ai.filters import extract_mcq_letter
from ..cdp import dispatch_mouse_click
from .base import SolveResult
from .wrong_answer import pick_wrong_mcq_letter

JS_LOCATE_MCQ = r"""((L) => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/[\u200b-\u200d\ufeff]/g, '').replace(/\s+/g, ' ').trim();
  const vis = e => { if (!e) return false; const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width > 5 && r.height > 5 && cs.display !== 'none' && cs.visibility !== 'hidden' && cs.opacity !== '0'; };
  const textOf = e => clean(e?.innerText || e?.textContent || '');
  const Lc = String(L || '').toUpperCase();
  if (!/^[A-D]$/.test(Lc)) return { ok: false, reason: 'BAD_LETTER', letter: Lc };
  const rowRe = new RegExp('^\\s*' + Lc + '(?:[.):]|\\s+)', 'i');
  const all = [...document.querySelectorAll('*')].filter(vis);
  const radios = all.filter(e => e.matches && e.matches('input[type="radio"], input[type="checkbox"], [role="radio"], [role="option"]'));
  for (const c of radios) {
    let p = c;
    for (let i = 0; i < 8 && p; i++, p = p.parentElement) {
      const t = textOf(p);
      if (t.length > 2 && t.length < 2000 && rowRe.test(t)) {
        const r = c.getBoundingClientRect();
        return { ok: true, letter: Lc, x: r.left + r.width/2, y: r.top + r.height/2, source: 'radio' };
      }
    }
  }
  const labels = all.filter(e => e.matches && e.matches('label,button,li,div,span') && rowRe.test(textOf(e)) && textOf(e).length < 600);
  if (labels.length) {
    const b = labels.sort((a, b) => textOf(a).length - textOf(b).length)[0];
    const r = b.getBoundingClientRect();
    return { ok: true, letter: Lc, x: r.left + r.width/2, y: r.top + r.height/2, source: 'label' };
  }
  return { ok: false, reason: 'CHOICE_NOT_FOUND', letter: Lc };
})(LETTER_PLACEHOLDER)"""

JS_STATE_MCQ = r"""((L) => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim();
  const Lc = String(L || '').toUpperCase();
  if (!/^[A-D]$/.test(Lc)) return { found: false, selected: false };
  const rowRe = new RegExp('^\\s*' + Lc + '(?:[.):]|\\s+)', 'i');
  const nodes = [...document.querySelectorAll('input[type="radio"],input[type="checkbox"],[role="radio"],[role="option"],label,button,li,div')];
  for (const n of nodes) {
    const t = clean(n.innerText || n.textContent || n.closest?.('label')?.innerText || '');
    if (!rowRe.test(t) || t.length > 800) continue;
    const sel = !!(n.checked === true || n.getAttribute?.('aria-checked') === 'true' ||
      n.getAttribute?.('aria-selected') === 'true' || /selected|active|checked|chosen/i.test(String(n.className || '')));
    return { found: true, selected: sel };
  }
  return { found: false, selected: false };
})(LETTER_PLACEHOLDER)"""


def physical_click_and_verify(cdp: Any, x: float, y: float, letter: str, poll_ms: int = 200, poll_count: int = 10) -> dict[str, Any]:
    """Click option coordinates via CDP and poll DOM selection state."""
    lc = str(letter or "").upper()
    res = {"dispatched": False, "verified": False, "reason": "", "letter": lc}
    state_js = JS_STATE_MCQ.replace("LETTER_PLACEHOLDER", json.dumps(lc))
    before = cdp.evaluate(state_js) or {}
    if not before.get("found"):
        res["reason"] = "TARGET_ROW_NOT_FOUND"
        return res
    dispatch_mouse_click(cdp, x, y)
    res["dispatched"] = True
    for _ in range(max(1, int(poll_count))):
        time.sleep(poll_ms / 1000.0)
        after = cdp.evaluate(state_js) or {}
        if after.get("selected"):
            res["verified"] = True
            res["reason"] = "STATE_CHANGED"
            return res
    res["reason"] = "STATE_NOT_CHANGED"
    return res


class MCQSolver:
    kind = "mcq"

    def detect(self, cdp: Any, detected_kind: str = "") -> bool:
        return detected_kind == "mcq"

    def solve(self, cdp: Any, raw_answer: str, question: str = "", wrong_mode: bool = False) -> SolveResult:
        letter = extract_mcq_letter(raw_answer)
        if not letter:
            return SolveResult(kind="mcq", answer="", reason="NO_MCQ_LETTER")
        if wrong_mode:
            letter = pick_wrong_mcq_letter(letter)
        loc = cdp.evaluate(JS_LOCATE_MCQ.replace("LETTER_PLACEHOLDER", json.dumps(letter))) or {}
        if not loc.get("ok"):
            return SolveResult(kind="mcq", answer=f"Đáp án: {letter}", reason=str(loc.get("reason") or "LOCATE_FAILED"))
        click_res = physical_click_and_verify(cdp, float(loc["x"]), float(loc["y"]), letter)
        label = f"Cố tình sai ({letter})" if wrong_mode else f"Đáp án: {letter}"
        return SolveResult(
            kind="mcq",
            answer=label,
            dispatched=bool(click_res["dispatched"]),
            verified=bool(click_res["verified"]),
            reason=str(click_res["reason"]),
        )
