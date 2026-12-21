"""Assignment navigation, OnLuyen login, question solving loop, and reply verification."""

from __future__ import annotations

import hashlib
import json
import re
import time
from typing import Any, Callable

from onluyen.ai.clients import ask_gemini_api, ask_openai_api
from onluyen.ai.filters import clean, is_refusal_response, is_valid_final_response
from onluyen.ai.web_ai import ask_web_ai
from onluyen.config import ConfigStore, get_config
from onluyen.core.cdp import CDP, CDPTransportError, bring_tab_to_front, dispatch_mouse_click, prepare_background_page
from onluyen.core.listening import augment_question_with_listening
from onluyen.core.question_map import (
    QuestionLogger,
    best_question_text,
    classify_question_text,
    detect_kind,
    extract_options_block,
    extract_options_from_state,
    get_answer_progress,
    get_current_question,
    get_page_state,
    get_question_signature,
    has_answer_marker,
    has_question_content,
    is_assignment_completed,
    is_assignment_in_progress,
    is_assignment_not_open,
    is_login_page,
    is_question_screen_text,
    record_question_time,
    update_account_progress,
    verify_answer_committed_without_reply,
)
from onluyen.core.selectors import (
    JS_CLICK_START,
    JS_FIND_END,
    JS_LOCATE_REPLY,
    JS_NEXT,
    JS_ONLUYEN_LOGIN,
    JS_PAGE_HAS_LOGIN_FORM,
    JS_SCROLL_FOR_REPLY,
    JS_SCROLL_REPLY_DOWN,
    JS_SKIP,
    JS_SKIP_DOM_CLICK,
)
from onluyen.core.selectors_submit import JS_CLICK_ASSIGNMENT, JS_FIND_SUBMIT
from onluyen.core.solvers import EssaySolver, MCQSolver, SolveResult, TrueFalseSolver
from onluyen.core.solvers.wrong_answer import WrongAnswerPlanner
from onluyen.core.submit import click_final_skip_to_reveal_end, wait_for_completion_control

DEFAULT_ONLUYEN_URL = "https://app.onluyen.vn/home-student"

NotifierFn = Callable[..., None]
StopCheckFn = Callable[[], None]


def _noop(*_args: Any, **_kwargs: Any) -> None:
    return None


def _alog(account: Any, msg: str) -> None:
    if account is not None and hasattr(account, "add_log"):
        try:
            account.add_log(msg)
        except Exception:
            pass


def page_has_login_form(cdp: CDP) -> bool:
    try:
        return bool(cdp.evaluate(JS_PAGE_HAS_LOGIN_FORM))
    except Exception:
        return False


def try_onluyen_login(cdp: CDP, username: str, password: str, stop_check: StopCheckFn = _noop) -> str:
    """Fill OnLuyen credentials into the active browser page and confirm login."""
    deadline = time.monotonic() + 25.0
    while time.monotonic() < deadline:
        stop_check()
        state = get_page_state(cdp)
        text = clean(state.get("text") or "")
        low = text.casefold()
        if re.search(r"captcha|mfa|two.factor|xác minh.*(mã|danh tính)|nhập mã xác minh", low, re.I):
            return "verification_required"
        if not is_login_page(state) and not page_has_login_form(cdp):
            return "already_signed_in"
        if state.get("url") and "onluyen.vn" not in str(state.get("url") or "").lower():
            return "unexpected_login_page"
        js = JS_ONLUYEN_LOGIN.replace("__CREDS_JSON__", json.dumps({"username": username, "password": password}, ensure_ascii=False))
        try:
            result = cdp.evaluate(js) or {}
        except Exception as exc:
            return f"form_error_{type(exc).__name__}"
        status = result.get("status")
        if status == "submitted":
            confirm_until = time.monotonic() + 35.0
            while time.monotonic() < confirm_until:
                stop_check()
                check = get_page_state(cdp)
                body = clean(check.get("text") or "").casefold()
                signed_in_marker = re.search(r"đăng xuất|\blogout\b|lớp học|bài tập", body, re.I)
                if not is_login_page(check) or (signed_in_marker and not page_has_login_form(cdp)):
                    return "login_succeeded"
                if re.search(r"captcha|mfa|two.factor|xác minh.*(mã|danh tính)|nhập mã xác minh", body, re.I):
                    return "verification_required"
                time.sleep(0.4)
            return "login_not_confirmed"
        if status == "field_verification_failed":
            return status
        if status in ("form_not_recognized", "login_button_not_exact"):
            time.sleep(0.5)
            continue
        time.sleep(0.4)
    return "login_form_not_ready"


def find_reply_control(cdp: CDP, timeout: float = 14.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last: dict[str, Any] | None = None
    scroll_count = 0
    while time.monotonic() < deadline:
        try:
            last = cdp.evaluate(JS_LOCATE_REPLY) or {}
        except Exception as exc:
            last = {"ok": False, "error": str(exc)}
        if last.get("ok"):
            return last
        if last.get("reason") == "REPLY_NOT_FOUND" and scroll_count < 8:
            try:
                progress = cdp.evaluate(JS_SCROLL_REPLY_DOWN) or {}
                if progress.get("scrolled"):
                    scroll_count += 1
                    print(f"[REPLY] Button not visible yet; scrolled down ({scroll_count}/8).")
                elif progress.get("atBottom"):
                    return last
            except Exception:
                pass
        elif last.get("reason") == "REPLY_NOT_FOUND":
            return last
        time.sleep(0.25)
    return last or {"ok": False, "reason": "REPLY_NOT_FOUND"}


def is_exact_reply_label(value: Any) -> bool:
    return isinstance(value, str) and clean(value).casefold() == "trả lời"


def navigate_next_question(cdp: CDP) -> dict[str, Any]:
    try:
        n = cdp.evaluate(JS_NEXT) or {}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    if not n.get("ok"):
        return n
    try:
        dispatch_mouse_click(cdp, n["x"], n["y"])
        return {"ok": True, "method": n.get("method")}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def skip_current_question(cdp: CDP, verification_timeout: float = 3.5) -> dict[str, Any]:
    """Click the explicit BỎ QUA control and confirm the active question changed."""
    before = get_question_signature(cdp)
    try:
        n = cdp.evaluate(JS_SKIP) or {}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    method = "skip-button"
    if not n.get("ok"):
        next_ctrl = navigate_next_question(cdp)
        if not next_ctrl.get("ok"):
            return {
                "ok": False,
                "reason": n.get("reason", "SKIP_NOT_FOUND"),
                "next_reason": next_ctrl.get("reason", next_ctrl.get("error", "NO_NEXT_CONTROL")),
                "at_end": before.get("done", False),
            }
        method = str(next_ctrl.get("method", "next-control"))
    else:
        try:
            dispatch_mouse_click(cdp, n["x"], n["y"])
        except Exception as exc:
            return {"ok": False, "clicked": False, "error": str(exc)}
    start_time = time.monotonic()
    deadline = start_time + max(0.0, verification_timeout)
    dom_fallback_sent = False
    while time.monotonic() < deadline:
        time.sleep(min(0.2, max(0.01, deadline - time.monotonic())))
        try:
            end = cdp.evaluate(JS_FIND_END) or {}
            if end.get("ok") and end.get("exact") and end.get("enabled") and end.get("hitOk"):
                return {"ok": True, "verified": True, "method": method, "done": True, "reason": "FINAL_SKIP_REVEALED_END"}
            modal = cdp.evaluate(JS_FIND_SUBMIT) or {}
            if modal.get("ok") and modal.get("exact") and modal.get("enabled") and modal.get("hitOk"):
                return {"ok": True, "verified": True, "method": method, "done": True, "reason": "FINAL_SKIP_REVEALED_SUBMIT"}
        except Exception:
            pass
        after = get_question_signature(cdp)
        if after.get("done"):
            return {"ok": True, "verified": True, "method": method, "done": True}
        if before and after and (after.get("qnum") != before.get("qnum") or after.get("sig") != before.get("sig")):
            return {"ok": True, "verified": True, "method": method, "qnum": after.get("qnum")}
        if method == "skip-button" and not dom_fallback_sent and (time.monotonic() - start_time) >= 1.5 and verification_timeout >= 1.8:
            dom_fallback_sent = True
            try:
                cdp.evaluate(JS_SKIP_DOM_CLICK)
            except Exception:
                pass
    return {"ok": False, "clicked": True, "method": method, "reason": "NAV_SENT_BUT_QUESTION_UNCHANGED"}


def click_start(cdp: CDP) -> dict[str, Any]:
    try:
        return cdp.evaluate(JS_CLICK_START) or {}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def collapse_onluyen_hover_sidebar(cdp: CDP) -> bool:
    """Move pointer over left navigation and back to content so hover drawers close."""
    try:
        vp = cdp.evaluate("({w: window.innerWidth, h: window.innerHeight})") or {}
        width = max(1, int(vp.get("w") or 1))
        height = max(1, int(vp.get("h") or 1))
        nav_x = min(width - 1, max(12, min(125, int(width * 0.12))))
        nav_y = min(height - 1, max(40, min(240, int(height * 0.30))))
        page_x = min(width - 1, max(nav_x + 180, int(width * 0.88)))
        page_y = min(height - 1, max(20, int(height * 0.72)))
        cdp.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": nav_x, "y": nav_y})
        time.sleep(0.12)
        cdp.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": page_x, "y": page_y})
        time.sleep(0.45)
        return True
    except Exception:
        return False


def click_assignment_waiting(cdp: CDP, attempt: int = 0) -> dict[str, Any]:
    prepare_background_page(cdp)
    collapse_onluyen_hover_sidebar(cdp)
    js = JS_CLICK_ASSIGNMENT.replace("__ATTEMPT__", str(max(0, min(int(attempt), 5))))
    result: dict[str, Any] = {}
    try:
        result = cdp.evaluate(js) or {}
        if not result.get("ok"):
            return result
        dispatch_mouse_click(cdp, result["x"], result["y"])
        return result
    except CDPTransportError as exc:
        try:
            state = get_page_state(cdp)
            text = clean((state.get("text") or "") + " " + (state.get("body") or ""))
            if (
                state.get("url") != result.get("beforeUrl")
                or is_assignment_in_progress(state)
                or re.search(r"\bBắt\s*đầu\b", text, re.I)
            ):
                return {
                    "ok": True,
                    "method": "click-navigation-recovered",
                    "label": result.get("label", ""),
                    "beforeUrl": result.get("beforeUrl"),
                    "afterUrl": state.get("url"),
                    "transport": str(exc)[:180],
                }
        except Exception:
            pass
        return {"ok": False, "error": str(exc)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def wait_for_login(cdp: CDP, stop_check: StopCheckFn = _noop) -> None:
    print("\n[*] WAITING FOR LOGIN...")
    while True:
        stop_check()
        state = get_page_state(cdp)
        if not is_login_page(state):
            time.sleep(2.0)
            check = get_page_state(cdp)
            if not is_login_page(check):
                print("[+] LOGGED IN: session change confirmed.")
                return
        time.sleep(1.0)


def _scan_assignment_cards(
    cdp: CDP,
    account: Any,
    cursor_map: dict[int, int],
    interval: int,
    last_not_open_notice: float,
    stop_check: StopCheckFn,
    notify_native: NotifierFn,
) -> tuple[Any, float]:
    cursor = cursor_map.get(account.number, 0) if account else 0
    for attempt in range(4):
        stop_check()
        r = click_assignment_waiting(cdp, cursor + attempt)
        if not r.get("ok"):
            if r.get("reason") == "NO_PENDING_ASSIGNMENTS":
                completed = int(r.get("completedCount") or 0)
                email = getattr(account, "username", "") if account else ""
                msg = f"Tài khoản {email or (account.number if account else '')} không còn bài tập ({completed} bài đã xong)."
                if account:
                    account.add_log(f"[ASSIGNMENT] No work remains ({completed} completed).")
                notify_native("OnLuyen · không còn bài cần làm", msg)
                return "no_work_left", last_not_open_notice
            if r.get("reason") == "ASSIGNMENT_NOT_OPEN":
                if account:
                    account.add_log(f"[ASSIGNMENT] Bài chưa mở; chờ {interval}s.")
                if time.monotonic() - last_not_open_notice >= 300:
                    notify_native("OnLuyen · bài chưa mở", f"Bài tập chưa mở. Đang chờ {interval} giây.")
                    last_not_open_notice = time.monotonic()
            else:
                reason = str(r.get("reason") or r.get("error") or "NO_CARD")
                _alog(account, f"[ASSIGNMENT] Chưa thấy bài tập đang mở ({reason}) — kiểm tra lại sau {interval}s.")
            return None, last_not_open_notice
        _alog(account, f"[ASSIGNMENT] Đã bấm vào bài tập: {str(r.get('label') or r.get('method') or 'card')[:80]}")
        if account:
            cursor_map[account.number] = cursor + 1
        deadline = time.monotonic() + 6.0
        not_open_after = False
        while time.monotonic() < deadline:
            stop_check()
            st = get_page_state(cdp)
            tx_cur = clean(st.get("text") or st.get("body") or "")
            new_url = st.get("url") or ""
            if is_assignment_completed(st):
                try:
                    cdp.evaluate("location.href=" + json.dumps(DEFAULT_ONLUYEN_URL, ensure_ascii=False))
                except Exception:
                    pass
                time.sleep(1.0)
                return "completed_screen", last_not_open_notice
            if is_assignment_not_open(st):
                if time.monotonic() - last_not_open_notice >= 300:
                    notify_native("OnLuyen · bài chưa mở", f"Bài tập chưa mở. Đang chờ {interval} giây.")
                    last_not_open_notice = time.monotonic()
                try:
                    cdp.evaluate("location.href=" + json.dumps(DEFAULT_ONLUYEN_URL, ensure_ascii=False))
                except Exception:
                    pass
                not_open_after = True
                break
            if re.search(r"\bBắt\s*đầu\b", tx_cur, re.I) or is_question_screen_text(tx_cur) or (new_url and "/home-student" not in new_url):
                _alog(account, f"[ASSIGNMENT] Đã vào màn hình bài tập: {new_url[:120] or 'đang tải...'}")
                time.sleep(0.5)
                return True, last_not_open_notice
            time.sleep(0.4)
        if not_open_after or r.get("method") == "assignment-status":
            break
        time.sleep(0.5)
    return None, last_not_open_notice


def wait_for_assignment_forever(
    cdp: CDP,
    account: Any = None,
    cursors: dict[int, int] | None = None,
    interval: int = 30,
    stop_check: StopCheckFn = _noop,
    notify_native: NotifierFn = _noop,
    stop_error_cls: type[BaseException] = InterruptedError,
) -> Any:
    """Scan `/home-student` for pending assignments until one opens or none remain."""
    print(f"\n[*] Monitoring assignments ({interval}s interval).")
    _alog(account, f"[MONITOR] Đang theo dõi bài tập trên OnLuyen (quét mỗi {interval}s).")
    last_not_open_notice = 0.0
    cursor_map = cursors if cursors is not None else {}
    while True:
        stop_check()
        try:
            state = get_page_state(cdp)
            if is_login_page(state):
                _alog(account, "[LOGIN] Phiên bị đăng xuất — đang chờ đăng nhập lại...")
                wait_for_login(cdp, stop_check=stop_check)
                continue
            url = str(state.get("url") or "")
            tx = clean((state.get("text") or "") + " " + (state.get("body") or ""))
            if is_assignment_completed(state):
                try:
                    cdp.evaluate("location.href=" + json.dumps(DEFAULT_ONLUYEN_URL, ensure_ascii=False))
                except Exception:
                    pass
                time.sleep(1.0)
                continue
            if is_assignment_not_open(state) and "/home-student" not in url:
                if time.monotonic() - last_not_open_notice >= 300:
                    notify_native("OnLuyen · bài chưa mở", f"Bài tập chưa mở. Sẽ kiểm tra lại sau {interval} giây.")
                    last_not_open_notice = time.monotonic()
                try:
                    cdp.evaluate("location.href=" + json.dumps(DEFAULT_ONLUYEN_URL, ensure_ascii=False))
                except Exception:
                    pass
                for _remain in range(interval):
                    stop_check()
                    time.sleep(1.0)
                continue
            if "/home-student" not in url:
                if is_question_screen_text(tx) or re.search(r"\b(?:Bắt\s*đầu|Tiếp\s*tục)\b", tx, re.I):
                    return True
                try:
                    cdp.evaluate("location.href=" + json.dumps(DEFAULT_ONLUYEN_URL, ensure_ascii=False))
                except Exception:
                    pass
                time.sleep(1.0)
                continue

            scan_res, last_not_open_notice = _scan_assignment_cards(
                cdp, account, cursor_map, interval, last_not_open_notice, stop_check, notify_native
            )
            if scan_res is not None:
                return scan_res
            for _remain in range(interval):
                stop_check()
                time.sleep(1.0)
            try:
                cdp.evaluate("location.reload()")
            except Exception:
                pass
            time.sleep(2.0)
        except (KeyboardInterrupt, stop_error_cls):
            raise
        except Exception as exc:
            print("[!] monitor err:", type(exc).__name__)
            _alog(account, f"[ERROR] Lỗi quét bài tập ({type(exc).__name__}): {str(exc)[:140]}")
            time.sleep(3.0)


def _ask_question_ai(
    ai_mode: str,
    provider: str,
    api_key: str,
    model: str,
    web_cdp: CDP | None,
    qtext_ai: str,
    kind: str,
) -> tuple[str | None, Exception | None]:
    ans: str | None = None
    ai_error: Exception | None = None
    for attempt in range(1, 4):
        prompt = (
            qtext_ai + "\n\n(Lưu ý: hãy trả lời trực tiếp câu hỏi trên; không từ chối, không giải thích.)"
            if attempt > 1
            else qtext_ai
        )
        try:
            if ai_mode == "api":
                prov = str(provider or "gemini").lower()
                if prov in ("openai", "chatgpt"):
                    res = ask_openai_api(api_key, prompt, kind, model=model or "gpt-4o-mini")
                else:
                    res = ask_gemini_api(api_key, model or "gemini-2.0-flash", prompt, kind)
                ans = res.text
            else:
                if web_cdp is None:
                    raise RuntimeError("Web AI tab is not attached")
                ans = ask_web_ai(web_cdp, prompt, kind)
            return ans, None
        except Exception as exc:
            ai_error = exc
            msg = str(exc).lower()
            if "refusal" in msg or "từ chối" in msg:
                break
            time.sleep(1.5 * attempt)
    return ans, ai_error


def _commit_and_advance(
    cdp: CDP,
    account: Any,
    qnum: str,
    kind: str,
    qid: str,
    qtext: str,
    opts_block: str,
    ans: str,
    solve_res: SolveResult,
    before_prog: dict[str, Any],
    logger: QuestionLogger | None,
    stop_check: StopCheckFn,
) -> tuple[str, float]:
    """Scroll to Trả lời, click once, verify advancement, or confirm auto-commit."""
    if kind in ("essay", "rewrite"):
        try:
            cdp.evaluate(JS_SCROLL_FOR_REPLY)
            time.sleep(0.5)
        except Exception:
            pass
    if not solve_res.verified:
        return "retry_or_stuck", 0.0
    rep = find_reply_control(cdp, timeout=14.0)
    if not rep.get("ok") and kind in ("essay", "rewrite"):
        try:
            cdp.evaluate(JS_SCROLL_FOR_REPLY)
            time.sleep(0.6)
        except Exception:
            pass
        rep = find_reply_control(cdp, timeout=6.0)
    if not rep.get("ok"):
        auto = verify_answer_committed_without_reply(cdp, before_prog)
        if auto.get("ok"):
            if logger:
                logger.log_question(
                    qnum,
                    kind,
                    qid,
                    qtext,
                    opts_block,
                    ans,
                    solve_res.answer,
                    str(solve_res.details.get("result") or solve_res.reason),
                    True,
                    extra=f"Auto-committed; verified by {auto.get('reason')}.",
                )
            time.sleep(1.0)
            return "advanced", time.monotonic()
        if logger:
            logger.log_question(
                qnum, kind, qid, qtext, opts_block, ans, solve_res.answer, solve_res.reason, False, extra="No reply/commit."
            )
        return "stuck", 0.0
    if not (rep.get("exact") and is_exact_reply_label(rep.get("label")) and rep.get("enabled") and rep.get("hitOk")):
        return "stuck", 0.0
    before_sig = get_question_signature(cdp)
    time.sleep(0.2)
    verify_rep = cdp.evaluate(JS_LOCATE_REPLY) or {}
    if not (
        verify_rep.get("ok")
        and verify_rep.get("exact")
        and is_exact_reply_label(verify_rep.get("label"))
        and verify_rep.get("enabled")
        and verify_rep.get("hitOk")
    ):
        return "stuck", 0.0
    try:
        dispatch_mouse_click(cdp, verify_rep["x"], verify_rep["y"])
    except Exception:
        return "stuck", 0.0
    deadline = time.monotonic() + 3.5
    while time.monotonic() < deadline:
        stop_check()
        time.sleep(0.25)
        sig = get_question_signature(cdp)
        if sig.get("done") or (
            before_sig and sig and (sig.get("qnum") != before_sig.get("qnum") or sig.get("sig") != before_sig.get("sig"))
        ):
            if logger:
                logger.log_question(
                    qnum, kind, qid, qtext, opts_block, ans, solve_res.answer, solve_res.reason, True
                )
            _alog(account, f"[Q{qnum}] Đã bấm Trả lời và chuyển câu tiếp.")
            return "advanced", time.monotonic()
    if logger:
        logger.log_question(qnum, kind, qid, qtext, opts_block, ans, solve_res.answer, solve_res.reason, False, extra="No advance.")
    _alog(account, f"[Q{qnum}] Đã bấm Trả lời nhưng chưa thấy chuyển câu.")
    return "stuck", 0.0


def _wait_question_ready(cdp: CDP, stop_check: StopCheckFn, account: Any = None) -> str | bool:
    deadline = time.monotonic() + 30.0
    while time.monotonic() < deadline:
        stop_check()
        st = get_page_state(cdp)
        tx = clean((st.get("text") or "") + " " + (st.get("body") or ""))
        if is_assignment_completed(st):
            try:
                cdp.evaluate("location.href=" + json.dumps(DEFAULT_ONLUYEN_URL, ensure_ascii=False))
            except Exception:
                pass
            return "completed_screen"
        if is_question_screen_text(tx):
            _alog(account, "[RUN] Đã vào màn hình câu hỏi.")
            time.sleep(3.0)
            return True
        if click_start(cdp).get("ok"):
            _alog(account, "[RUN] Đã bấm nút Bắt đầu / Tiếp tục làm bài.")
            time.sleep(3.0)
            load_deadline = time.monotonic() + 25.0
            while time.monotonic() < load_deadline:
                st2 = get_page_state(cdp)
                tx2 = clean((st2.get("text") or "") + " " + (st2.get("body") or ""))
                if is_assignment_completed(st2):
                    try:
                        cdp.evaluate("location.href=" + json.dumps(DEFAULT_ONLUYEN_URL, ensure_ascii=False))
                    except Exception:
                        pass
                    return "completed_screen"
                if is_question_screen_text(tx2):
                    _alog(account, "[RUN] Câu hỏi đã tải xong.")
                    time.sleep(3.0)
                    return True
                time.sleep(0.5)
        time.sleep(0.5)
    _alog(account, "[STUCK] Hết 30s chờ màn hình câu hỏi sẵn sàng.")
    return False


def _solve_single_step(
    cdp: CDP,
    st: dict[str, Any],
    step: int,
    solvers: dict[str, Any],
    planner: WrongAnswerPlanner,
    api_key: str,
    model: str,
    ai_mode: str,
    provider: str,
    web_cdp: CDP | None,
    logger: QuestionLogger | None,
    account: Any,
    cfg: ConfigStore,
    stop_check: StopCheckFn,
    schedule_sync: Callable[..., None] | None,
    notify_discord: NotifierFn,
    timing: list[Any],
) -> str:
    cur = get_current_question(cdp) or {}
    qnum = str(cur.get("qnum") or step)
    qid = str(cur.get("qid") or "")
    qtext = best_question_text(cur.get("text"), st.get("text"), st.get("body"))
    for _ in range(20):
        if has_question_content(qtext):
            break
        time.sleep(0.6)
        st = get_page_state(cdp)
        cur = get_current_question(cdp) or {}
        qtext = best_question_text(cur.get("text"), st.get("text"), st.get("body"))
        qnum = str(cur.get("qnum") or qnum)
        qid = str(cur.get("qid") or qid)
    if not has_question_content(qtext):
        _alog(account, f"[Q{qnum}] Không đọc được nội dung câu hỏi — dừng để kiểm tra.")
        return "stuck"
    if account is not None:
        with account.lock:
            account.current_question = qnum
            account.current_question_text = qtext[:1800]
    if qnum != timing[0]:
        if timing[0] and timing[1]:
            now_t = time.monotonic()
            total_s = max(0.0, now_t - timing[1])
            ans_s = max(0.0, timing[2] - timing[1]) if timing[2] else total_s
            trans_s = max(0.0, now_t - timing[2]) if timing[2] else 0.0
            record_question_time(account, timing[0], total_s, ans_s, trans_s, schedule_sync=schedule_sync)
        timing[0], timing[1], timing[2] = qnum, time.monotonic(), 0.0

    dom_kind, dom_reason = detect_kind(cdp)
    kind = dom_kind if dom_kind and (dom_reason or {}).get("reason") not in ("DEFAULT", "NO_HEADER") else classify_question_text(qtext)
    if not kind:
        _alog(account, f"[Q{qnum}] Không nhận diện được dạng câu hỏi ({(dom_reason or {}).get('reason', 'unknown')}).")
        return "stuck"
    sec_label = {"mcq": "Trắc nghiệm", "truefalse": "Đúng / Sai", "essay": "Tự luận", "rewrite": "Viết lại câu"}.get(kind, str(kind))
    if account is not None:
        with account.lock:
            account.current_section = sec_label
        if schedule_sync:
            schedule_sync(account)
    _alog(account, f"[Q{qnum}] Phát hiện câu hỏi ({sec_label}).")

    before_prog = get_answer_progress(cdp)
    if has_answer_marker(cdp, kind).get("found"):
        _alog(account, f"[Q{qnum}] Đã có đáp án sẵn — bỏ qua.")
        if logger:
            logger.log_question(
                qnum, kind, qid, qtext, extract_options_block(qtext), "", "", "", False, skipped=True, skip_reason="already_answered"
            )
        if not skip_current_question(cdp).get("ok"):
            _alog(account, f"[Q{qnum}] Không bấm được nút Bỏ qua / Tiếp theo.")
            return "stuck"
        time.sleep(min(2.0, max(0.0, float(cfg.get("question_pause_seconds") or 0))))
        return "continue"

    qtext_ai = qtext
    try:
        qtext_ai, _tr = augment_question_with_listening(cdp, qtext, config=cfg)
    except Exception as exc:
        print(f"[LISTENING] error: {type(exc).__name__}: {str(exc)[:160]}")
        _alog(account, f"[LISTENING] Lỗi xử lý audio: {type(exc).__name__}")
    _alog(account, f"[Q{qnum}] Đang hỏi AI ({provider}/{ai_mode})...")
    ans, ai_error = _ask_question_ai(ai_mode, provider, api_key, model, web_cdp, qtext_ai, kind)
    if ans is None or not ans or is_refusal_response(ans) or not is_valid_final_response(ans, kind, qtext_ai):
        err_msg = str(ai_error or "invalid/refused response")[:160]
        print("[!] AI rejected/failed:", err_msg)
        _alog(account, f"[Q{qnum}] AI lỗi/từ chối: {err_msg}")
        if ai_mode == "web" and web_cdp is not None and ("NO_INPUT" in err_msg or "NO_SEND_BUTTON" in err_msg):
            try:
                bring_tab_to_front(web_cdp)
                _alog(account, f"[AI] Đã chuyển Termux:X11 sang tab {provider} — vui lòng đăng nhập hoặc chọn chế độ API Key.")
            except Exception:
                pass
        return "stuck"
    _alog(account, f"[Q{qnum}] AI trả lời: {clean(ans)[:90]}")
    bring_tab_to_front(cdp)
    time.sleep(0.35)

    opts_block = extract_options_block(qtext) or extract_options_from_state(st)
    wrong_this = kind in ("mcq", "truefalse") and planner.should_fail_next()
    if wrong_this and account is not None:
        with account.lock:
            account.wrong_answer_used += 1
        account.add_log(f"[WRONG] Câu {qnum}: kích hoạt chế độ cố tình làm sai.")
        notify_discord(account, "wrong_answer", detail=f"Câu {qnum}: cố tình làm sai theo cấu hình.")

    solver = solvers[kind]
    solve_res = solver.solve(cdp, ans, question=qtext, wrong_mode=wrong_this, kind=kind) if kind in ("essay", "rewrite") else solver.solve(cdp, ans, question=qtext, wrong_mode=wrong_this)
    if not solve_res.verified:
        _alog(account, f"[Q{qnum}] Không chọn/xác minh được đáp án ({solve_res.reason}).")
        if logger:
            logger.log_question(qnum, kind, qid, qtext, opts_block, ans, solve_res.answer or "UNVERIFIED", solve_res.reason, False)
        return "stuck"
    _alog(account, f"[Q{qnum}] Đã chọn & xác minh: {solve_res.answer}")

    outcome, ans_ts = _commit_and_advance(cdp, account, qnum, kind, qid, qtext, opts_block, ans, solve_res, before_prog, logger, stop_check)
    if outcome != "advanced":
        return "stuck"
    timing[2] = ans_ts
    time.sleep(max(0.0, float(cfg.get("question_pause_seconds") or 0)))
    return "continue"


def run_assignment(
    cdp: CDP,
    api_key: str,
    model: str,
    ai_mode: str,
    provider: str,
    web_cdp: CDP | None = None,
    logger: QuestionLogger | None = None,
    account: Any = None,
    config: ConfigStore | None = None,
    stop_check: StopCheckFn = _noop,
    schedule_sync: Callable[..., None] | None = None,
    notify_discord: NotifierFn = _noop,
) -> Any:
    """Solve every open question in an assignment cleanly until ready_to_end / ready_to_submit."""
    cfg = config or get_config()
    ready = _wait_question_ready(cdp, stop_check, account=account)
    if ready is not True:
        return ready
    solvers = {"mcq": MCQSolver(), "truefalse": TrueFalseSolver(), "essay": EssaySolver(), "rewrite": EssaySolver()}
    planner = WrongAnswerPlanner(
        enabled=bool(getattr(account, "wrong_answer_enabled", False)),
        count=int(getattr(account, "wrong_answer_count", 0)) if account else 0,
    )
    last_q: str | None = None
    unchanged = 0
    timing: list[Any] = ["", 0.0, 0.0]

    for step in range(1, 201):
        stop_check()
        st = get_page_state(cdp)
        tx = clean(st.get("text", ""))
        update_account_progress(cdp, account)
        if st.get("done") or re.search(r"(bạn đã hoàn thành|đã làm xong|hoàn thành bài|không còn câu)", tx, re.I):
            ctrl = wait_for_completion_control(cdp, timeout=1.0, stop_check=stop_check)
            if ctrl.get("ready_to_submit"):
                return "ready_to_submit"
            if ctrl.get("ready_to_end"):
                return "ready_to_end"
            if not (get_current_question(cdp) or {}).get("qnum"):
                reveal = click_final_skip_to_reveal_end(cdp, stop_check=stop_check)
                if reveal.get("ready_to_submit"):
                    return "ready_to_submit"
                if reveal.get("ready_to_end"):
                    return "ready_to_end"
                return "stuck"
        if len(tx) < 60:
            time.sleep(1.0)
            continue
        qkey = hashlib.sha1(tx[:12000].encode("utf-8")).hexdigest()
        if qkey == last_q:
            unchanged += 1
            if unchanged > 30:
                _alog(account, "[STUCK] Trang câu hỏi không thay đổi quá 30 lần kiểm tra.")
                return "stuck"
            time.sleep(0.4)
            continue
        last_q, unchanged = qkey, 0
        step_res = _solve_single_step(
            cdp, st, step, solvers, planner, api_key, model, ai_mode, provider, web_cdp, logger, account, cfg, stop_check, schedule_sync, notify_discord, timing
        )
        if step_res != "continue":
            return step_res
    return True
