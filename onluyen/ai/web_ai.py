"""Web AI tab automation (Gemini / ChatGPT via CDP) waiting cleanly for completed answers."""

from __future__ import annotations

import json
import time
from typing import Any

from .clients import build_ai_prompt, instruction_for
from .filters import (
    is_partial_ai_response,
    is_refusal_response,
    is_transient_ai_message,
    is_valid_final_response,
    looks_incomplete_ai_text,
    looks_like_ai_error,
)

JS_AI_SNAPSHOT = r"""(() => {
  const host = (location.hostname || '').toLowerCase();
  const isGem = host.includes('gemini.google');
  const isGpt = host.includes('chatgpt') || host.includes('openai');
  const textOf = el => (el?.innerText || el?.textContent || '').trim();
  let msgs = [];
  if (isGem) {
    msgs = [...document.querySelectorAll('model-response, .model-response-text, message-content, [data-test-id="model-response"]')].map(textOf).filter(Boolean);
  } else if (isGpt) {
    msgs = [...document.querySelectorAll('[data-message-author-role="assistant"], article .markdown')].map(textOf).filter(Boolean);
  } else {
    msgs = [...document.querySelectorAll('article, .markdown, main p')].map(textOf).filter(Boolean);
  }
  const stopBtn = [...document.querySelectorAll('button')].some(b =>
    /stop\s*(?:generating|streaming)|dừng/i.test((b.getAttribute('aria-label') || '') + ' ' + textOf(b))
  );
  return { count: msgs.length, last: msgs.length ? msgs[msgs.length - 1] : '', streaming: stopBtn };
})()"""

JS_AI_FILL = r"""((prompt) => {
  const sels = [
    'rich-textarea [contenteditable="true"]',
    'div[contenteditable="true"][role="textbox"]',
    '#prompt-textarea',
    'textarea'
  ];
  let box = null;
  for (const s of sels) {
    const el = document.querySelector(s);
    if (el && el.offsetParent !== null) { box = el; break; }
  }
  if (!box) return { ok: false, reason: 'NO_INPUT' };
  box.focus();
  if (box.tagName === 'TEXTAREA') {
    box.value = prompt;
    box.dispatchEvent(new Event('input', { bubbles: true }));
  } else {
    box.textContent = prompt;
    box.dispatchEvent(new InputEvent('input', { bubbles: true, data: prompt }));
  }
  return { ok: true, tag: box.tagName };
})(__PROMPT_JSON__)"""

JS_AI_SEND = r"""(() => {
  const sels = [
    'button[data-testid="send-button"]',
    'button[aria-label*="Send" i]',
    'button[aria-label*="Gửi" i]',
    'button.send-button'
  ];
  for (const s of sels) {
    const b = document.querySelector(s);
    if (b && !b.disabled && b.offsetParent !== null) {
      b.click();
      return { ok: true, selector: s };
    }
  }
  return { ok: false, reason: 'NO_SEND_BUTTON' };
})()"""


def ask_web_ai(
    cdp: Any,
    question: str,
    kind: str,
    timeout: float = 90.0,
    stop_event: Any = None,
) -> str:
    """Send question to an open Web AI tab and poll until response finishes streaming cleanly."""
    instruction, _ = instruction_for(kind, question)
    prompt = build_ai_prompt(instruction, question)

    before = cdp.evaluate(JS_AI_SNAPSHOT) or {}
    prev_count = int(before.get("count") or 0)
    prev_last = str(before.get("last") or "")

    fill_res = cdp.evaluate(JS_AI_FILL.replace("__PROMPT_JSON__", json.dumps(prompt, ensure_ascii=False))) or {}
    if not fill_res.get("ok"):
        raise RuntimeError(f"Web AI fill failed: {fill_res.get('reason', 'unknown')}")

    time.sleep(0.25)
    send_res = cdp.evaluate(JS_AI_SEND) or {}
    if not send_res.get("ok"):
        raise RuntimeError(f"Web AI send failed: {send_res.get('reason', 'unknown')}")

    deadline = time.time() + float(timeout)
    last_text = ""
    stable_ticks = 0
    while time.time() < deadline:
        if stop_event is not None and stop_event.is_set():
            raise InterruptedError("Stopped by user")
        snap = cdp.evaluate(JS_AI_SNAPSHOT) or {}
        cur_count = int(snap.get("count") or 0)
        cur_last = str(snap.get("last") or "").strip()
        streaming = bool(snap.get("streaming"))

        has_new = (cur_count > prev_count) or (cur_last and cur_last != prev_last)
        if not has_new:
            time.sleep(0.45)
            continue

        if looks_like_ai_error(cur_last):
            raise RuntimeError(f"Web AI provider error: {cur_last[:160]}")
        if is_refusal_response(cur_last):
            raise RuntimeError("Web AI refused to answer")

        if is_transient_ai_message(cur_last) or is_partial_ai_response(cur_last, kind=kind, question=question):
            last_text = cur_last
            stable_ticks = 0
            time.sleep(0.45)
            continue

        if cur_last == last_text and not streaming:
            stable_ticks += 1
        else:
            last_text = cur_last
            stable_ticks = 0

        if not streaming and stable_ticks >= 1 and not looks_incomplete_ai_text(cur_last, kind):
            if is_valid_final_response(cur_last, kind, question):
                return cur_last
        time.sleep(0.45)

    if last_text and is_valid_final_response(last_text, kind, question):
        return last_text
    raise TimeoutError("Timed out waiting for completed Web AI answer")
