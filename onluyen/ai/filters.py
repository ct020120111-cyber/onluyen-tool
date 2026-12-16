"""Pure AI text normalization, parsing (MCQ / True-False), refusal & stream-state detection.

Public interface:
- ``clean(s)``, ``normalize_ai_text(s)``, ``parse_tf(answer)``, ``extract_mcq_letter(raw, verbose=False)``
- ``is_refusal_response(text)``, ``is_transient_ai_message(text)``, ``is_partial_ai_response(text, ...)``
- ``looks_like_ai_error(text)``, ``looks_incomplete_ai_text(text, kind='')``
- ``extract_rewrite_cue(question)``, ``clean_rewrite_answer(text, question='')``, ``clean_ai_answer(text, kind, question='')``
- ``clean_question_text(text)``, ``best_question_text(*candidates)``, ``flip_truefalse(value)``
"""

from __future__ import annotations

import re

_REFUSAL_RE = re.compile(
    r"^(?:i(?:'m|\s+am)\s+sorry\b|sorry\b|as\s+an\s+ai\b|"
    r"là\s+một\s+mô\s+hình\s+ngôn\s+ngữ\b|"
    r"tôi\s+không\s+được\s+thiết\s+kế\s+để\s+(?:trợ\s+giúp|hỗ\s+trợ|trả\s+lời)\b|"
    r"không\s+được\s+thiết\s+kế\s+để\s+(?:trợ\s+giúp|hỗ\s+trợ|trả\s+lời)\b|"
    r"i\s+(?:cannot|can't|can not|am unable to)\s+(?:answer|respond to)\s+(?:that|this|your|the)\b|"
    r"i\s+don't\s+have\s+(?:enough\s+)?(?:information|context)\b|"
    r"không\s+đủ\s+(?:thông\s+tin|dữ\s+liệu)\b|"
    r"i\s+(?:cannot|can't|can not|am unable to)\s+(?:help|assist|answer|provide)\b|"
    r"i(?:'m|\s+am)\s+unable\s+to\s+(?:help|assist|answer)\b|"
    r"tôi\s+không\s+thể\s+(?:giúp|hỗ\s*trợ|trả\s+lời|thực\s+hiện)\b|"
    r"mình\s+không\s+thể\s+(?:giúp|hỗ\s*trợ|trả\s+lời|thực\s+hiện)\b|"
    r"chúng\s+tôi\s+không\s+thể\s+(?:giúp|hỗ\s*trợ|trả\s+lời|thực\s+hiện)\b|"
    r"xin\s+lỗi(?:\s*,?\s*nhưng)?\b|"
    r"tôi\s+chỉ\s+là\s+một\s+mô\s+hình\b)",
    re.IGNORECASE,
)

_TRANSIENT_RE = re.compile(
    r"^(?:searching(?:\s+the\s+web)?|thinking|loading|generating|connecting|working|"
    r"reasoning|analyzing|analysing|processing|please\s+wait|"
    r"đang\s+tìm(?:\s+kiếm)?|đang\s+suy\s+nghĩ|"
    r"đang\s+tải|đang\s+xử\s+lý|đang\s+kết\s+nối|"
    r"vui\s+lòng\s+đợi)[\s\.\u2026\u00b7\-:]*$",
    re.IGNORECASE,
)

_PARTIAL_HEAD_RE = re.compile(
    r"^(?:đáp\s*án|answer|kết\s*quả|phương\s*án|dap\s*an)\s*[:：\-–—]?\s*$",
    re.IGNORECASE,
)

_AI_ERROR_RE = re.compile(
    r"^(?:something\s+went\s+wrong|an?\s+error\s+(?:occurred|happened)|"
    r"i\s+encountered\s+an\s+error|an?\s+unexpected\s+error|"
    r"could\s+you\s+try\s+again|please\s+try\s+again|try\s+again\s+later|"
    r"unable\s+to\s+(?:complete|process|generate)|"
    r"you(?:'ve|\s+have)\s+reached\s+(?:the|your)\s+limit|rate\s+limit|quota\s+exceeded|"
    r"đã\s+xảy\s+ra\s+lỗi|có\s+lỗi\s+xảy\s+ra|đã\s+đạt\s+giới\s+hạn|"
    r"vui\s+lòng\s+thử\s+lại\s+sau|hiện\s+không\s+thể\s+trả\s+lời)",
    re.IGNORECASE,
)


def clean(s: object) -> str:
    return re.sub(r"\s+", " ", str(s or "").replace("\xa0", " ")).strip()


def normalize_ai_text(s: object) -> str:
    if not s:
        return ""
    t = str(s)
    for bad in ("\u00a0", "\u200b", "\u200c", "\u200d", "\ufeff", "\u2060"):
        t = t.replace(bad, " ")
    t = t.replace("\uff1a", ":").replace("\u2192", "->").replace("\u21d2", "=>")
    t = t.replace("**", "").replace("__", "").replace("`", "")
    t = re.sub(r"(?m)^\s*#+\s*", "", t)
    return re.sub(r"[ \t]+", " ", t)


def is_refusal_response(text: object) -> bool:
    if not text:
        return False
    normalized = normalize_ai_text(text).strip()
    if _REFUSAL_RE.match(normalized):
        return True
    if any(_REFUSAL_RE.match(line.strip()) for line in normalized.splitlines() if line.strip()):
        return True
    if len(normalized) <= 400 and re.search(
        r"(?:không\s+thể|cannot|can't|unable\s+to)\s+(?:trả\s+lời|answer|help|assist)",
        normalized,
        re.IGNORECASE,
    ):
        return True
    return bool(
        re.search(
            r"(?:học sinh|students?)\s+(?:cần\s+phải|cần|phải|must|should)\s+(?:tuân thủ|follow|comply)|"
            r"(?:please\s+)?(?:follow|comply with)\s+(?:the\s+)?(?:exam|test|assignment)\s+(?:rules|instructions)",
            normalized,
            re.IGNORECASE,
        )
    )


def extract_rewrite_cue(question: object) -> str:
    if not question:
        return ""
    for line in str(question).replace("\r", "").split("\n"):
        m = re.match(r"^\s*(?:→|->|=>)\s*(.*?)\s*$", line)
        if not m:
            continue
        cue = re.sub(r"(?:_{2,}|\.{3,})\s*$", "", m.group(1)).strip(" \t:;")
        if cue and len(cue) <= 120:
            return cue
    return ""


def clean_rewrite_answer(text: object, question: object = "") -> str:
    if not text or is_refusal_response(text):
        return ""
    t = normalize_ai_text(text).strip()
    t = re.sub(r"(?m)^\s*```(?:\w+)?\s*$", "", t).strip()
    lines = [line.strip() for line in t.splitlines() if line.strip()]
    while lines and re.match(
        r"^(?:the rewritten sentence is|rewritten sentence|missing phrase|text for the blank|answer)\s*:\s*$",
        lines[0],
        re.IGNORECASE,
    ):
        lines.pop(0)
    if not lines:
        return ""
    answer = re.sub(
        r"^(?:answer|the missing phrase|text for the blank|rewritten sentence)\s*:\s*",
        "",
        lines[0],
        flags=re.IGNORECASE,
    ).strip()
    answer = answer.strip(" \t\"'“”‘’")
    cue = extract_rewrite_cue(question).strip()
    if cue and answer[: len(cue)].casefold() == cue.casefold():
        tail = answer[len(cue) :]
        if not tail or not tail[0].isalnum() or cue[-1:].isspace():
            answer = tail.lstrip(" \t:,-–—")
    return answer.strip()


def extract_mcq_letter(raw: object) -> str | None:
    text = normalize_ai_text(raw)
    if not text.strip():
        return None
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    def match_set(pat: str) -> set[str]:
        return {m.group(1).upper() for m in re.finditer(pat, text, re.IGNORECASE)}

    tiers = [
        (
            r"đáp\s*án\s*đúng(?:\s*là)?\s*[:\-]?\s*\(?([A-D])\b\)?",
            r"đáp\s*án\s*chính\s*xác(?:\s*là)?\s*[:\-]?\s*\(?([A-D])\b\)?",
            r"phương\s*án\s*đúng(?:\s*là)?\s*[:\-]?\s*\(?([A-D])\b\)?",
            r"câu\s*trả\s*lời\s*(?:đúng\s*)?(?:là)?\s*[:\-]?\s*\(?([A-D])\b\)?",
            r"correct\s*answer\s*(?:is)?\s*[:\-]?\s*\(?([A-D])\b\)?",
            r"the\s*answer\s*is\s*[:\-]?\s*\(?([A-D])\b\)?",
        ),
        (
            r"đáp\s*án\s*(?:là)?\s*[:\-]\s*\(?([A-D])\b\)?",
            r"đáp\s*án\s*là\s*\(?([A-D])\b\)?",
            r"answer\s*[:\-]\s*\(?([A-D])\b\)?",
            r"(?:correct\s+)?option\s*(?:is)?\s*[:\-]?\s*\(?([A-D])\b\)?",
            r"(?:selected\s+option|my\s+choice)\s*(?:is)?\s*[:\-]\s*\(?([A-D])\b\)?",
            r"(?:lựa\s+chọn|phương\s+án)\s*(?:của\s+tôi\s*)?(?:là)?\s*[:\-]\s*\(?([A-D])\b\)?",
            r"chọn\s*đáp\s*án\s*\(?([A-D])\b\)?(?!\s*(?:hay|hoặc|or)\b)",
            r"chọn\s*\(?([A-D])\b\)?(?!\s*(?:hay|hoặc|or)\b)",
            r"(?:mình|tôi)\s*chọn\s*(?:đáp\s*án\s*)?\(?([A-D])\b\)?",
            r"i\s*choose\s*\(?([A-D])\b\)?",
            r"phương\s*án\s*\(?([A-D])\b\)?\s*(?:là\s*)?(?:đúng|chính\s*xác)",
        ),
        (r"(?:=>|->)\s*\(?([A-D])\b\)?",),
    ]
    for pats in tiers:
        found: set[str] = set()
        for p in pats:
            found |= match_set(p)
        if found:
            return next(iter(found)) if len(found) == 1 else None

    standalone: set[str] = set()
    for ln in lines:
        m = re.match(r"^\s*\(?([A-D])\)?\s*[.):]?\s*$", ln, re.IGNORECASE)
        if m:
            standalone.add(m.group(1).upper())
    if standalone:
        return next(iter(standalone)) if len(standalone) == 1 else None

    marks: set[str] = set()
    for pat in (r"\b([A-D])\s*(?:là\s*)?đúng\b", r"\b([A-D])\s*(?:là\s*)?chính\s*xác\b"):
        marks |= match_set(pat)
    if marks:
        return next(iter(marks)) if len(marks) == 1 else None
    return None


def parse_tf(answer: object) -> dict[str, str]:
    out: dict[str, str] = {}
    text = normalize_ai_text(answer or "")
    for m in re.finditer(
        r"(?:^|[\s,;])?\(?([a-d])\)?\s*(?:[).:\-]+|=|->|=>)?\s*(đúng|sai|dung|true|false)\b",
        text,
        re.IGNORECASE,
    ):
        k = m.group(1).lower()
        raw = m.group(2).lower()
        out[k] = "Đúng" if raw in ("đúng", "dung", "true") else "Sai"
    if not all(out.get(k) for k in ("a", "b", "c", "d")):
        return {}
    return out


def flip_truefalse(value: object) -> str:
    text = str(value or "").strip().lower()
    if text in ("đúng", "dung", "true", "1", "t") or "đúng" in text:
        return "Sai"
    return "Đúng"


def clean_ai_answer(text: object, kind: str, question: object = "") -> str:
    if not text or is_refusal_response(text):
        return ""
    t = normalize_ai_text(text).strip()
    t = re.sub(r"(?m)^\s*```(?:\w+)?\s*$", "", t).strip()
    if kind == "rewrite":
        return clean_rewrite_answer(t, question)
    if kind == "mcq":
        letter = extract_mcq_letter(t)
        return f"Đáp án: {letter}" if letter else ""
    if kind == "truefalse":
        pairs = parse_tf(t)
        if not all(pairs.get(k) for k in ("a", "b", "c", "d")):
            return ""
        return ", ".join(f"{k}) {pairs[k]}" for k in ("a", "b", "c", "d"))

    lines = [line.strip() for line in t.splitlines() if line.strip()]
    while lines and re.match(
        r"^(?:dưới đây là(?: câu trả lời)?|câu trả lời|nội dung trả lời|here is(?: the answer)?|answer)\s*[:\-]?\s*$",
        lines[0],
        re.IGNORECASE,
    ):
        lines.pop(0)
    if lines:
        lines[0] = re.sub(
            r"^(?:câu trả lời|nội dung trả lời|answer)\s*:\s*",
            "",
            lines[0],
            flags=re.IGNORECASE,
        ).strip()
    for i, line in enumerate(lines):
        if re.match(r"^(?:nguồn|sources?|references?)\s*:", line, re.IGNORECASE):
            lines = lines[:i]
            break
        if re.match(
            r"^(?:nếu bạn muốn|nếu (?:bạn )?cần(?: thêm)?|let me know if|if you need more)",
            line,
            re.IGNORECASE,
        ):
            lines = lines[:i]
            break
    if lines:
        lines[-1] = re.sub(r"\s+(?:Hocmai|VietJack|Loigiaihay|Wikipedia)\s*$", "", lines[-1], flags=re.IGNORECASE).rstrip()
    return "\n".join(line for line in lines if line).strip()


def is_transient_ai_message(text: object) -> bool:
    if not text:
        return True
    t = str(text).strip()
    if len(t) < 3:
        return True
    if _TRANSIENT_RE.match(t):
        return True
    if len(t) < 80 and re.match(r"^(?:searching|thinking|loading|generating|connecting|working)\b", t, re.IGNORECASE):
        return True
    if len(t) < 80 and re.match(r"^(?:đang\s+tìm|đang\s+suy|đang\s+tải|đang\s+xử|vui\s+lòng)", t, re.IGNORECASE):
        return True
    return False


def is_partial_ai_response(text: object, kind: str = "", question: str = "") -> bool:
    t = normalize_ai_text(text or "").strip()
    if not t:
        return True
    core = t.strip(" \t\r\n*`.,;:-–—")
    if not core:
        return True
    if _PARTIAL_HEAD_RE.match(core):
        return True
    if len(core) <= 40 and _PARTIAL_HEAD_RE.match(core + ":"):
        return True
    return False


def looks_like_ai_error(text: object) -> bool:
    t = normalize_ai_text(text or "").strip()
    if not t or len(t) > 200:
        return False
    return bool(_AI_ERROR_RE.match(t))


def looks_incomplete_ai_text(text: object, kind: str = "") -> bool:
    value = normalize_ai_text(text or "").strip()
    if not value:
        return True
    if value[-1] in ",;:-–—([{":
        return True
    if kind in ("essay", "rewrite") and len(value) < 20:
        return True
    return False


def is_valid_final_response(text: object, kind: str, question: object = "") -> bool:
    if not text or is_refusal_response(text):
        return False
    if looks_like_ai_error(text) or looks_incomplete_ai_text(text, kind):
        return False
    if kind == "rewrite":
        if _TRANSIENT_RE.match(str(text).strip()):
            return False
    elif is_transient_ai_message(text):
        return False
    answer = clean_ai_answer(text, kind, question)
    if not answer:
        return False
    if kind == "mcq":
        return bool(extract_mcq_letter(answer))
    if kind == "truefalse":
        pairs = parse_tf(answer)
        return all(pairs.get(k) for k in ("a", "b", "c", "d"))
    if kind == "rewrite":
        return len(answer) <= 600
    return len(answer.strip()) >= 8
