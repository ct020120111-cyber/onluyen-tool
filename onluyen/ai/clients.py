"""HTTP clients for Gemini, OpenAI, and Groq APIs with retry, error classification, and no key logging.

Public interface:
- ``AIClientError`` (with ``kind`` in ``'quota' | 'invalid_key' | 'network' | 'refusal' | 'empty'``)
- ``instruction_for(kind, question='') -> tuple[str, int]``
- ``build_ai_prompt(instruction, question) -> str``
- ``ask_gemini_api(...)``, ``ask_openai_api(...)``, ``ask_ai_via_api(...)``
"""

from __future__ import annotations

import json
import re
import time
import urllib.parse
from dataclasses import dataclass
from typing import Any

from ..config import API_BASE, OPENAI_API_URL, ConfigStore, get_config
from ..utils.logging_setup import log_event
from ..utils.net import NetError, http_request
from .filters import extract_rewrite_cue

_MCQ_INSTRUCTION = (
    "Trả lời câu hỏi trắc nghiệm sau.\n"
    "CHỈ ghi DUY NHẤT theo mẫu: 'Đáp án: X' (với X là A, B, C hoặc D).\n"
    "TUYỆT ĐỐI không giải thích, không viết thêm chữ nào khác."
)

_TF_INSTRUCTION = (
    "Đây là câu hỏi Đúng/Sai gồm các ý a, b, c, d.\n"
    "CHỈ trả lời DUY NHẤT 1 dòng theo đúng mẫu:\n"
    "a) Đúng, b) Sai, c) Đúng, d) Sai\n"
    "TUYỆT ĐỐI không giải thích, không thêm chữ khác."
)

_ESSAY_INSTRUCTION = (
    "Trả lời câu hỏi ngắn/tự luận sau thật NGẮN GỌN, CHÍNH XÁC, ĐI THẲNG VÀO KẾT QUẢ.\n"
    "Nếu câu hỏi có yêu cầu định dạng cụ thể (số, đơn vị, cụm từ) thì tuân theo đúng định dạng đó.\n"
    "TUYỆT ĐỐI không thêm lời chào hay giải thích dài dòng."
)

_ESSAY_EN_INSTRUCTION = (
    "Answer the following question IN ENGLISH concisely and accurately.\n"
    "Return ONLY the answer requested; no greetings or extra explanations."
)

_REWRITE_INSTRUCTION = (
    "Complete the rewritten/transformed sentence below.\n"
    "Return ONLY the missing phrase after the arrow prompt (no quotes, no explanation)."
)


@dataclass
class AIResponse:
    """Result from an API call with timing and provider metadata."""

    text: str
    provider: str
    model: str
    elapsed_ms: int


class AIClientError(RuntimeError):
    """Classified API error ensuring secrets are never embedded in error strings."""

    def __init__(self, message: str, kind: str = "network", status: int = 0) -> None:
        super().__init__(message)
        self.kind = kind
        self.status = int(status)


def instruction_for(kind: str, question: str = "") -> tuple[str, int]:
    """Select system instruction and token cap matching legacy v2.0.2 prompts."""
    if kind == "mcq":
        return _MCQ_INSTRUCTION, 32
    if kind == "truefalse":
        return _TF_INSTRUCTION, 64
    if kind == "rewrite":
        cue = extract_rewrite_cue(question)
        if cue:
            extra = f"\nFixed prefix already on page (DO NOT repeat this prefix): {cue}"
            return _REWRITE_INSTRUCTION + extra, 180
        return _REWRITE_INSTRUCTION, 180
    q_str = str(question or "")
    if "[Response language: English]" in q_str or re.search(r"\bbằng tiếng Anh\b", q_str, re.IGNORECASE):
        return _ESSAY_EN_INSTRUCTION, 512
    return _ESSAY_INSTRUCTION, 512


def build_ai_prompt(instruction: str, question: str) -> str:
    return f"{instruction}\n\n---\n{question}".strip()


def _classify_net_error(exc: NetError, provider: str) -> AIClientError:
    status = exc.status
    body_low = exc.body_preview.lower()
    if status in (401, 403) or "api_key_invalid" in body_low or "invalid api key" in body_low:
        return AIClientError(f"{provider}: API key không hợp lệ hoặc bị từ chối ({status}).", kind="invalid_key", status=status)
    if status == 429 or "quota" in body_low or "rate limit" in body_low:
        return AIClientError(f"{provider}: Hết quota hoặc bị giới hạn tần suất (429).", kind="quota", status=status)
    return AIClientError(f"{provider}: Lỗi kết nối API ({status or exc}).", kind="network", status=status)


def ask_gemini_api(
    api_key: str,
    model: str,
    question: str,
    kind: str,
    timeout: float = 45.0,
) -> AIResponse:
    """Query Google Gemini ``generateContent`` endpoint with retries and error classification."""
    if not api_key:
        raise AIClientError("Chưa cấu hình Gemini API key.", kind="invalid_key")
    t0 = time.perf_counter()
    instruction, max_tokens = instruction_for(kind, question)
    payload: dict[str, Any] = {
        "contents": [{"parts": [{"text": build_ai_prompt(instruction, question)}]}],
        "generationConfig": {"maxOutputTokens": max_tokens, "temperature": 0.1},
    }
    url = API_BASE.format(model=urllib.parse.quote(model or "gemini-2.0-flash", safe="-."))
    try:
        resp = http_request(
            url,
            method="POST",
            headers={"x-goog-api-key": api_key},
            json_body=payload,
            timeout=timeout,
            retries=3,
            backoff_base=1.5,
        )
        data = resp.json()
    except NetError as exc:
        raise _classify_net_error(exc, "Gemini") from exc
    except json.JSONDecodeError as exc:
        raise AIClientError("Gemini trả về JSON không hợp lệ.", kind="network") from exc

    parts: list[str] = []
    for cand in data.get("candidates") or []:
        for part in (cand.get("content") or {}).get("parts") or []:
            if isinstance(part.get("text"), str):
                parts.append(part["text"])
    ans = "".join(parts).strip()
    if not ans:
        raise AIClientError("Gemini trả về phản hồi rỗng.", kind="empty")
    return AIResponse(
        text=ans,
        provider="gemini",
        model=model or "gemini-2.0-flash",
        elapsed_ms=int((time.perf_counter() - t0) * 1000),
    )


def ask_openai_api(
    api_key: str,
    question: str,
    kind: str,
    model: str = "gpt-4o-mini",
    timeout: float = 45.0,
) -> AIResponse:
    """Query OpenAI Responses API with retries and error classification."""
    if not api_key:
        raise AIClientError("Chưa cấu hình OpenAI API key.", kind="invalid_key")
    t0 = time.perf_counter()
    instruction, max_tokens = instruction_for(kind, question)
    payload = {
        "model": model or "gpt-4o-mini",
        "input": build_ai_prompt(instruction, question),
        "max_output_tokens": max_tokens,
    }
    try:
        resp = http_request(
            OPENAI_API_URL,
            method="POST",
            headers={"Authorization": f"Bearer {api_key}"},
            json_body=payload,
            timeout=timeout,
            retries=3,
            backoff_base=1.5,
        )
        data = resp.json()
    except NetError as exc:
        raise _classify_net_error(exc, "OpenAI") from exc
    except json.JSONDecodeError as exc:
        raise AIClientError("OpenAI trả về JSON không hợp lệ.", kind="network") from exc

    if isinstance(data.get("output_text"), str) and data["output_text"].strip():
        ans = data["output_text"].strip()
    else:
        parts = []
        for item in data.get("output") or []:
            for c in item.get("content") or []:
                if isinstance(c, dict) and isinstance(c.get("text"), str):
                    parts.append(c["text"])
        ans = "".join(parts).strip()

    if not ans:
        raise AIClientError("OpenAI trả về phản hồi rỗng.", kind="empty")
    return AIResponse(
        text=ans,
        provider="openai",
        model=model or "gpt-4o-mini",
        elapsed_ms=int((time.perf_counter() - t0) * 1000),
    )


def ask_ai_via_api(
    question: str,
    kind: str,
    provider: str | None = None,
    fallback: bool = True,
    config: ConfigStore | None = None,
) -> AIResponse:
    """Call configured AI provider API with optional fallback chain without logging secrets."""
    cfg = config or get_config()
    pref = str(provider or cfg.get("provider", "gemini") or "gemini").lower()
    order = ["openai", "gemini"] if pref in ("openai", "chatgpt") else ["gemini", "openai"]
    if not fallback:
        order = order[:1]

    last_err: Exception | None = None
    for idx, prov in enumerate(order):
        try:
            if prov == "gemini":
                key = cfg.read_api_key_file("gemini")
                model = cfg._read_model_file(cfg.paths.model_file, "gemini-2.0-flash")
                res = ask_gemini_api(key, model, question, kind)
            else:
                key = cfg.read_api_key_file("openai")
                model = cfg._read_model_file(cfg.paths.openai_model_file, "gpt-4o-mini")
                res = ask_openai_api(key, question, kind, model=model)
            log_event("AI", f"API response provider={res.provider} model={res.model} elapsed_ms={res.elapsed_ms}", paths=cfg.paths)
            return res
        except AIClientError as exc:
            last_err = exc
            log_event("AI", f"Provider {prov} failed kind={exc.kind}: {exc}", paths=cfg.paths)
            if idx + 1 >= len(order):
                raise
    raise last_err or AIClientError("Không có nhà cung cấp AI khả dụng.", kind="invalid_key")
