"""Page inspection, question extraction helpers, progress tracking, and QuestionLogger."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Callable

from onluyen.ai.filters import clean
from onluyen.core.cdp import CDP, cdp_read
from onluyen.core.selectors import (
    JS_ANSWER_PROGRESS,
    JS_ANSWERED_MARKER,
    JS_COMPLETION_PROGRESS,
    JS_CURRENT_QUESTION,
    JS_DETECT_KIND,
    JS_GET,
    JS_Q_SIG,
    JS_QUESTION_MAP,
)
from onluyen.utils.paths import AppPaths, get_paths
from onluyen.utils.redact import redact_message


class QuestionLogger:
    """Plain-text per-session audit log with redacted secrets + optional AccountSession sink."""

    def __init__(
        self,
        path: str | Path | None = None,
        account: Any = None,
        paths: AppPaths | None = None,
    ) -> None:
        if path is None:
            ts = time.strftime("%Y%m%d_%H%M%S")
            path = (paths or get_paths()).answers_dir / f"onluyen_ai_answers_{ts}.txt"
        self.path = Path(path)
        self.fh: Any = None
        self.account = account
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        try:
            self.fh = open(self.path, "w", encoding="utf-8")
            self.fh.write(f"OnLuyen AI run log - {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
            self.fh.write("Browser mode: ISOLATED CDP\n")
            self.fh.flush()
            print(f"[LOG] TXT log: {self.path}")
        except OSError as exc:
            print(f"[LOG] cannot open {self.path}: {exc!r}")
            self.fh = None

    def _w(self, text: str) -> None:
        if not self.fh:
            return
        try:
            self.fh.write(redact_message(text))
            self.fh.flush()
        except OSError as exc:
            print("[LOG] write err:", exc)

    def _header(self, idx: Any, kind: str, qid: str) -> None:
        bar = "=" * 60
        self._w(f"\n{bar}\nQUESTION {idx}\nTYPE: {str(kind).upper()}\n")
        if qid:
            self._w(f"ID: {qid}\n")
        self._w(f"{bar}\n\n")

    def log_question(
        self,
        idx: Any,
        kind: str,
        qid: str,
        question_text: str,
        options_text: str,
        ai_raw: str,
        parsed: Any,
        clicked: Any,
        verified: bool,
        extra: str = "",
        skipped: bool = False,
        skip_reason: str = "",
    ) -> None:
        self._header(idx, kind, qid)
        self._w("[ONLUYEN QUESTION]\n")
        self._w((question_text or "").strip() + "\n\n")
        if options_text:
            self._w("[OPTIONS / a/b/c/d]\n" + options_text.strip() + "\n\n")
        if skipped:
            self._w(f"[SKIP]\nstatus=skipped\nreason={skip_reason or 'already_answered'}\n\n")
            self._w("[AI CALL]\nSkipped.\n\n")
        else:
            self._w("[AI RAW RESPONSE]\n" + (ai_raw or "").strip() + "\n\n")
            self._w("[AI PARSED ANSWER]\n" + str(parsed) + "\n\n")
            if extra:
                self._w(extra + "\n\n")
            self._w("[CLICK RESULT]\n" + str(clicked) + "\n\n")
            self._w("[VERIFY]\n" + ("PASS\n" if verified else "FAIL\n"))
        self._w("=" * 60 + "\n")
        if self.account and hasattr(self.account, "record_question"):
            self.account.record_question(idx, kind, qid, question_text, options_text, parsed, clicked, verified, skipped, skip_reason)

    def close(self) -> None:
        if self.fh:
            try:
                self.fh.write(f"\nRun finished at {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
                self.fh.close()
            except OSError:
                pass
            self.fh = None


def get_page_state(cdp: CDP) -> dict[str, Any]:
    return cdp_read(cdp, JS_GET) or {}


def get_completion_progress(cdp: CDP) -> dict[str, int]:
    try:
        res = cdp.evaluate(JS_COMPLETION_PROGRESS) or {}
        return {
            "completed": int(res["completed"]) if res.get("completed") is not None else 0,
            "total": int(res["total"]) if res.get("total") is not None else 0,
            "remaining": int(res["remaining"]) if res.get("remaining") is not None else 0,
        }
    except Exception:
        return {"completed": 0, "total": 0, "remaining": 0}


def get_question_map(cdp: CDP) -> dict[str, Any]:
    try:
        data = cdp.evaluate(JS_QUESTION_MAP) or {}
        return data if isinstance(data, dict) else {"ok": False}
    except Exception:
        return {"ok": False}


def get_current_question(cdp: CDP) -> dict[str, Any]:
    try:
        data = cdp.evaluate(JS_CURRENT_QUESTION) or {}
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def detect_kind(cdp: CDP) -> tuple[str | None, dict[str, Any]]:
    try:
        res = cdp.evaluate(JS_DETECT_KIND) or {}
    except Exception as exc:
        print("[TYPE-DETECT] JS error:", exc)
        res = {"kind": None, "error": str(exc)}
    kind = res.get("kind")
    return (kind, res) if kind in ("mcq", "truefalse", "essay", "rewrite") else (None, res)


def has_answer_marker(cdp: CDP, kind: str | None = None) -> dict[str, Any]:
    script = JS_ANSWERED_MARKER.replace("KIND_PLACEHOLDER", json.dumps(kind or ""))
    try:
        return cdp.evaluate(script) or {"found": False}
    except Exception as exc:
        print("[ANSWERED-CHECK] JS error:", exc)
        return {"found": False, "error": str(exc)}


def get_answer_progress(cdp: CDP) -> dict[str, Any]:
    try:
        return cdp.evaluate(JS_ANSWER_PROGRESS) or {}
    except Exception:
        return {}


def get_question_signature(cdp: CDP) -> dict[str, Any]:
    try:
        return cdp.evaluate(JS_Q_SIG) or {}
    except Exception as exc:
        print("[Q-SIG] err:", exc)
        return {}


def verify_answer_committed_without_reply(cdp: CDP, before: dict[str, Any], timeout: float = 2.5) -> dict[str, Any]:
    """Confirm auto-save only from server-visible progress or a question transition."""
    deadline = time.monotonic() + max(0.0, timeout)
    after: dict[str, Any] = {}
    while time.monotonic() < deadline:
        after = get_answer_progress(cdp)
        if after.get("done"):
            return {"ok": True, "reason": "ASSIGNMENT_DONE", "after": after}
        if before.get("answered") is not None and after.get("answered") is not None and after["answered"] > before["answered"]:
            return {"ok": True, "reason": "ANSWERED_COUNT_INCREASED", "after": after}
        if before.get("qnum") and after.get("qnum") and after.get("qnum") != before.get("qnum"):
            return {"ok": True, "reason": "QUESTION_ADVANCED", "after": after}
        if before.get("sig") and after.get("sig") and after.get("sig") != before.get("sig"):
            return {"ok": True, "reason": "QUESTION_HEADER_CHANGED", "after": after}
        time.sleep(0.2)
    return {"ok": False, "reason": "NO_COMMIT_EVIDENCE", "after": after}


def update_account_progress(cdp: CDP, account: Any) -> None:
    """Sync live question map + completed/total counters onto an AccountSession."""
    if account is None:
        return
    progress = get_completion_progress(cdp)
    qmap = get_question_map(cdp)
    completed = progress.get("completed")
    remaining = progress.get("remaining")
    total = progress.get("total")
    if total is None and completed is not None and remaining is not None:
        total = completed + remaining
    with account.lock:
        if total:
            account.total_questions = int(total)
        if completed is not None:
            account.completed_questions = int(completed)
        elif qmap.get("ok") and qmap.get("total"):
            account.completed_questions = int(qmap.get("done") or 0)
        if not total and qmap.get("ok") and qmap.get("total"):
            account.total_questions = int(qmap.get("total") or 0)
        if qmap.get("ok"):
            account.question_map = {
                "total": int(qmap.get("total") or 0),
                "done": int(qmap.get("done") or 0),
                "remaining": int(qmap.get("remaining") or 0),
                "current": int(qmap.get("current") or 0),
                "items": qmap.get("items") or [],
                "updated_at": time.strftime("%H:%M:%S"),
            }
    if hasattr(account, "persist_stats"):
        account.persist_stats()


def record_question_time(
    account: Any,
    qnum: Any,
    seconds: float,
    answer_seconds: float | None = None,
    transition_seconds: float | None = None,
    schedule_sync: Callable[[Any], None] | None = None,
) -> None:
    if account is None:
        return
    try:
        value = max(0.0, min(3600.0, float(seconds)))
        ans_val = max(0.0, min(3600.0, float(answer_seconds if answer_seconds is not None else value)))
        trans_val = max(0.0, min(3600.0, float(transition_seconds or 0.0)))
    except (TypeError, ValueError):
        return
    with account.lock:
        account.question_times.append(
            {
                "q": str(qnum),
                "seconds": round(value, 1),
                "answer_seconds": round(ans_val, 1),
                "transition_seconds": round(trans_val, 1),
                "at": time.strftime("%H:%M:%S"),
            }
        )
        del account.question_times[:-200]
    if hasattr(account, "persist_stats"):
        account.persist_stats()
    if schedule_sync is not None:
        schedule_sync(account)


def is_login_page(state: dict[str, Any]) -> bool:
    url = str(state.get("url") or "").lower()
    text = clean(state.get("text") or "").lower()
    return ("/login" in url or "/dang-nhap" in url) or (
        "đăng nhập" in text and ("mật khẩu" in text or "tên đăng nhập" in text)
    )


def is_question_screen_text(tx: str) -> bool:
    norm = clean(tx)
    has_q = re.search(r"\bC(?:\u00e2|a)u\s*[:.]?\s*\d+", norm, re.I)
    has_ui = re.search(
        r"(Phi\u1ebfu tr\u1ea3 l\u1eddi|S\u1ed1 c\u00e2u (?:\u0111\u00e3 l\u00e0m|ch\u01b0a l\u00e0m)|"
        r"PH\u1ea6N\s+I\.|PH\u1ea6N\s+II\.|B\u1ece QUA|Tr\u1ea3 l\u1eddi)",
        norm,
        re.I,
    )
    return bool(has_q and has_ui and len(norm) >= 80)


def is_assignment_in_progress(state: dict[str, Any]) -> bool:
    url = str(state.get("url") or "").lower()
    page_text = clean((state.get("text") or "") + " " + (state.get("body") or ""))
    return (
        "/school/test/" in url
        or any(part in url for part in ("/assignment", "/exam", "/bai-tap"))
        or is_question_screen_text(page_text)
    )


def is_assignment_completed(state: dict[str, Any] | str) -> bool:
    text = clean((state.get("text") or "") + " " + (state.get("body") or "")) if isinstance(state, dict) else clean(str(state or ""))
    return bool(
        re.search(
            r"b\u00e0i\s+t\u1eadp\s+\u0111\u00e3\s+(?:\u0111\u01b0\u1ee3c\s+)?ho\u00e0n\s+th\u00e0nh|"
            r"b\u00e0i\s+l\u00e0m\s+\u0111\u00e3\s+ho\u00e0n\s+th\u00e0nh",
            text,
            re.I,
        )
    )


def is_assignment_not_open(state: dict[str, Any] | str) -> bool:
    text = clean((state.get("text") or "") + " " + (state.get("body") or "")) if isinstance(state, dict) else clean(str(state or ""))
    return bool(
        re.search(
            r"(?:b\u00e0i\s+)?ch\u01b0a\s+m\u1edf(?:\s+b\u00e0i)?|b\u00e0i\s+t\u1eadp\s+ch\u01b0a\s+\u0111\u01b0\u1ee3c\s+m\u1edf",
            text,
            re.I,
        )
    )


def classify_question_text(text: str) -> str | None:
    """Fallback question classifier when DOM clues are inconclusive."""
    if not text:
        return None
    low = text.lower()
    if re.search(r"rewrite the sentence|complete the sentence|sentence transformation|rewrite .*same meaning", text, re.I):
        return "rewrite"
    if re.search(r"(?i)(\bb\u00e0i\s*l\u00e0m\b|\b\u0111o\u1ea1n\s*v\u0103n\b)", text):
        return "essay"
    if re.search(r"ch\u1ecdn\s+\u0111\u00fang\s+ho\u1eb7c\s+sai|tr\u1eafc\s+nghi\u1ec7m\s+\u0111\u00fang\s+sai", text, re.I):
        return "truefalse"
    if re.search(r"PH\u1ea6N\s*II", text, re.I) and "đúng" in low and "sai" in low:
        return "truefalse"
    a_m = re.search(r"(?:^|[\s.;!?])a\s*[.)]\s", text)
    b_m = re.search(r"(?:^|[\s.;!?])b\s*[.)]\s", text)
    c_m = re.search(r"(?:^|[\s.;!?])c\s*[.)]\s", text)
    d_m = re.search(r"(?:^|[\s.;!?])d\s*[.)]\s", text)
    if a_m and b_m and "đúng" in low and "sai" in low:
        tf_count = len(re.findall(r"\b\u0111\u00fang\b", low)) + len(re.findall(r"\bsai\b", low))
        if tf_count >= 4 or (c_m and d_m):
            return "truefalse"
    if re.search(r"\bA\s*[.)]\s+\S", text) and re.search(r"\bB\s*[.)]\s+\S", text):
        return "mcq"
    return None


def clean_question_text(text: str) -> str:
    """Remove assignment UI chrome and controls from question text before sending to AI."""
    if not text:
        return ""
    raw = str(text).replace("\r", "").replace("\u00a0", " ")
    raw = re.sub(r"[\u200b-\u200d\ufeff\u2060]", "", raw)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in raw.split("\n")]
    lines = [line for line in lines if line]
    header = next(
        (
            (i, m)
            for i, line in enumerate(lines)
            if (m := re.search(r"(?:^|\s)C\u00e2u\s*[:.]?\s*\d+\b", line, re.I)) is not None
        ),
        None,
    )
    if header is not None:
        header_idx, header_match = header
        line = lines[header_idx][header_match.start() :].strip()
        m = re.match(r"^C\u00e2u\s*[:.]?\s*\d+\b(.*)$", line, re.I)
        rest = (m.group(1) if m else "").strip()
        rest = re.sub(r"#\d+", " ", rest)
        rest = re.sub(r"\s*(?:\|\s*)?(?:\u25b2\s*)?B\u00e1o l\u1ed7i\b", " ", rest, flags=re.I)
        rest = re.sub(r"\s*(?:\|\s*)?L\u01b0u \u00fd\b", " ", rest, flags=re.I)
        rest = re.sub(r"\s*\|\s*$", "", rest).strip(" :|\t")
        metadata_only = not rest or bool(re.fullmatch(r"(?:\u25b2\s*)?B\u00e1o l\u1ed7i", rest, re.I))
        lines = ([rest] if rest and not metadata_only else []) + lines[header_idx + 1 :]

    english_required = bool(
        re.search(
            r"(?:h\u1ecdc sinh.*(?:l\u00e0m b\u00e0i|tr\u1ea3 l\u1eddi).{0,80}b\u1eb1ng ti\u1ebfng Anh|l\u01b0u \u00fd.{0,100}b\u1eb1ng ti\u1ebfng Anh)",
            raw,
            re.I | re.S,
        )
    )
    ui_line = re.compile(
        r"^(?:B\u00e0i l\u00e0m\s*:?.*|G\u1eedi h\u00ecnh \u1ea3nh.*|"
        r"\u0110\u01b0\u1eddng d\u1eabn\s*\(?.*|B\u1ece qua\s*|Tr\u1ea3 l\u1eddi\s*|N\u1ed9p b\u00e0i\s*|"
        r"Phi\u1ebfu tr\u1ea3 l\u1eddi\s*|S\u1ed1 c\u00e2u (?:\u0111\u00e3 l\u00e0m|ch\u01b0a l\u00e0m)\s*:\s*\d+|"
        r"Ch\u01b0a l\u00e0m\s*|\u0110\u00e3 l\u00e0m\s*)$",
        re.I,
    )
    kept: list[str] = []
    for line in lines:
        if re.match(r"^(?:\u25b2\s*)?B\u00e1o l\u1ed7i\b.*$", line, re.I):
            continue
        if ui_line.match(line):
            break
        if re.match(r"^(?:L\u01b0u \u00fd\s*[|:,-]?\s*){1,2}H\u1ecdc sinh\b|^H\u1ecdc sinh .*b\u1eb1ng ti\u1ebfng Anh\b", line, re.I):
            continue
        if re.match(r"^(?:PH\u1ea6N\s+[IVX]+\.|KNTT\s*[-:])", line, re.I):
            continue
        kept.append(line)
    result = "\n".join(kept).strip()
    if english_required and result:
        result = "[Response language: English]\n" + result
    return result


def has_question_content(text: str) -> bool:
    if not text:
        return False
    lines = [line.strip() for line in str(text).splitlines() if line.strip()]
    lines = [line for line in lines if not re.match(r"^\[Response language:\s*English\]$", line, re.I)]
    if not lines:
        return False
    if all(re.match(r"^(?:[A-D][.)]?\s+\S.*)$", line, re.I) for line in lines) and len(lines) >= 2:
        return False
    content = clean(" ".join(lines))
    content = re.sub(r"^(?:C\u00e2u\s*[:.]?\s*\d+|#\d+|B\u00e1o l\u1ed7i|L\u01b0u \u00fd)\b.*$", "", content, flags=re.I)
    meaningful = re.sub(r"[^\w\u00c0-\u024f]+", "", content, flags=re.UNICODE)
    return len(meaningful) >= 2


def best_question_text(*raw_candidates: Any) -> str:
    for raw in raw_candidates:
        if not raw:
            continue
        cleaned = clean_question_text(str(raw))
        if has_question_content(cleaned):
            return cleaned
    for raw in raw_candidates:
        if not raw:
            continue
        fallback = str(raw).replace("\r", "").replace("\u00a0", " ")
        fallback = re.sub(r"[\u200b-\u200d\ufeff\u2060]", "", fallback)
        header = re.search(r"C\u00e2u\s*[:.]?\s*\d+\b", fallback, re.I)
        if header:
            fallback = fallback[header.end() :]
        fallback = re.sub(r"#\d{4,}", " ", fallback)
        fallback = re.sub(r"(?:\u25b2\s*)?B\u00e1o l\u1ed7i\b|L\u01b0u \u00fd\b", " ", fallback, flags=re.I)
        fallback = re.sub(r"\s*\|\s*", " ", fallback)
        kept: list[str] = []
        for line in fallback.splitlines():
            line = line.strip()
            if not line:
                continue
            if re.match(r"^(?:N\u1ed9p\s*b\u00e0i|Phi\u1ebfu\s*tr\u1ea3\s*l\u1eddi|B\u1ece\s*qua|Tr\u1ea3\s*l\u1eddi)\b", line, re.I):
                break
            if re.match(r"^(?:S\u1ed1\s*c\u00e2u|Ch\u01b0a\s*l\u00e0m|\u0110\u00e3\s*l\u00e0m)\b", line, re.I):
                continue
            kept.append(line)
        candidate = "\n".join(kept).strip(" :|\t")
        if has_question_content(candidate):
            return candidate
    return ""


def extract_options_block(qtext: str) -> str:
    if not qtext:
        return ""
    lines = [line.strip() for line in qtext.splitlines() if line.strip()]
    return "\n".join(line for line in lines if re.match(r"^\s*[A-Da-d][.)]\s", line))


def extract_options_from_state(state: dict[str, Any]) -> str:
    """Read A/B/C/D option rows from full body text when container missed them."""
    raw = str((state or {}).get("body") or (state or {}).get("text") or "")
    lines = [clean(line) for line in raw.splitlines() if clean(line)]
    ui_chrome = {"báo lỗi", "chưa làm", "đã làm", "đáp án của bạn", "đáp án đúng", "lưu ý", "xem lời giải", "nộp bài", "kết thúc"}
    marker_only_re = re.compile(r"^([A-Da-d])\s*[\.\):]?\s*$")
    inline_re = re.compile(r"^([A-Da-d])\s*[\.\):]\s*(.+)$")
    found: dict[str, str] = {}
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        m_only = marker_only_re.match(line)
        if m_only:
            letter = m_only.group(1).upper()
            if idx + 1 < len(lines):
                candidate = lines[idx + 1]
                if candidate and candidate.casefold() not in ui_chrome and not marker_only_re.match(candidate) and not inline_re.match(candidate):
                    found.setdefault(letter, candidate)
                    idx += 1
            idx += 1
            continue
        m_inline = inline_re.match(line)
        if m_inline:
            letter = m_inline.group(1).upper()
            val = m_inline.group(2).strip()
            if val and val.casefold() not in ui_chrome:
                found.setdefault(letter, val)
        idx += 1
    if len(found) >= 2:
        return "\n".join(f"{k}. {found[k]}" for k in sorted(found))
    return ""
