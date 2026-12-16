"""Safe completion, end-exam, single-click confirmation, submission, and screenshot archive."""

from __future__ import annotations

import base64
import re
import time
from pathlib import Path
from typing import Any, Callable

from onluyen.ai.filters import clean
from onluyen.core.browser import terminate_process_tree
from onluyen.core.cdp import CDP, CDPTransportError, bring_tab_to_front, cdp_read, dispatch_mouse_click
from onluyen.core.question_map import get_page_state, get_question_signature, is_assignment_in_progress
from onluyen.core.selectors import JS_FIND_END, JS_SUBMISSION_SUCCESS
from onluyen.core.selectors_submit import (
    JS_FINAL_SUBMIT_CONFIRM_CLICK,
    JS_FIND_FINAL_SKIP,
    JS_SUBMIT_CANDIDATES,
    JS_SUBMIT_MODAL_CLICK,
    JS_VISIBLE_ACTION_LABELS,
)
from onluyen.utils.atomic import atomic_write_bytes
from onluyen.utils.logging_setup import log_event
from onluyen.utils.paths import AppPaths, get_paths

SUBMIT_OUTCOME_TIMEOUT = 12.0
SUBMIT_TOTAL_BUDGET = 60.0

NotifierFn = Callable[..., None]
StopCheckFn = Callable[[], None]


def _noop(*_args: Any, **_kwargs: Any) -> None:
    return None


def submit_candidates(cdp: CDP) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return every visible submit-like control with its zone and a stable signature."""
    state = cdp_read(cdp, JS_SUBMIT_CANDIDATES) or {}
    items = [item for item in (state.get("candidates") or []) if isinstance(item, dict)]
    for item in items:
        if item.get("stage") == "confirm":
            item["stage"] = "confirm"
        elif item.get("zone") == "dialog":
            item["stage"] = "dialog"
        else:
            item["stage"] = "summary"
        item.setdefault("present", True)
        item.setdefault("sig", "|".join(str(item.get(k, "")) for k in ("label", "zone", "x", "y")))
    return state, items


def is_dialog_control(item: dict[str, Any]) -> bool:
    """Return True if a submit control proves the end/confirmation dialog is really open."""
    return item.get("zone") in ("dialog", "panel") or item.get("stage") == "confirm"


def submit_confirmation_state(cdp: CDP) -> dict[str, Any]:
    """Return the best enabled submit control inside the confirmation UI."""
    state, items = submit_candidates(cdp)
    dialog_items = [item for item in items if is_dialog_control(item)]
    ready = [item for item in dialog_items if item.get("enabled") and item.get("hitOk", True)]
    if ready:
        best = dict(sorted(ready, key=lambda item: item.get("priority", 9))[0])
        best["ok"] = True
        best["exact"] = True
        return best
    if dialog_items:
        best = dict(sorted(dialog_items, key=lambda item: item.get("priority", 9))[0])
        best["ok"] = False
        best["exact"] = False
        best["present"] = True
        best["reason"] = "SUBMIT_CONTROL_DISABLED_OR_COVERED"
        return best
    return {
        "ok": False,
        "present": False,
        "exact": False,
        "reason": "CONFIRM_MODAL_NOT_FOUND",
        "url": state.get("url", ""),
    }


def wait_for_completion_control(
    cdp: CDP, timeout: float = 8.0, stop_check: StopCheckFn = _noop
) -> dict[str, Any]:
    """Wait for the page's global end action or a verified submit dialog."""
    deadline = time.monotonic() + max(0.0, timeout)
    last_end: dict[str, Any] = {}
    last_modal: dict[str, Any] = {}
    labels: list[str] = []
    while time.monotonic() < deadline:
        stop_check()
        try:
            last_modal = submit_confirmation_state(cdp)
            if last_modal.get("ok") and last_modal.get("exact") and last_modal.get("enabled"):
                return {"ready_to_submit": True}
            last_end = cdp.evaluate(JS_FIND_END) or {}
            if last_end.get("ok") and last_end.get("exact") and last_end.get("enabled") and last_end.get("hitOk"):
                return {"ready_to_end": True}
            labels = cdp.evaluate(JS_VISIBLE_ACTION_LABELS) or labels
        except Exception:
            pass
        time.sleep(0.25)
    reason = last_end.get("reason") or last_modal.get("reason") or "completion_control_timeout"
    return {"reason": reason, "buttons": labels}


def click_final_skip_to_reveal_end(
    cdp: CDP, timeout: float = 9.0, stop_check: StopCheckFn = _noop
) -> dict[str, Any]:
    """On a completed screen, click one exact BỎ QUA control to reveal KẾT THÚC or confirmation."""
    try:
        skip = cdp.evaluate(JS_FIND_FINAL_SKIP) or {}
    except Exception as exc:
        return {"reason": f"skip_lookup_error: {exc}"}
    if not (skip.get("ok") and skip.get("exact") and skip.get("enabled") and skip.get("hitOk")):
        return {"reason": skip.get("reason", "skip_control_not_verified")}
    time.sleep(0.2)
    try:
        confirm = cdp.evaluate(JS_FIND_FINAL_SKIP) or {}
    except Exception as exc:
        return {"reason": f"skip_recheck_error: {exc}"}
    if not (confirm.get("ok") and confirm.get("exact") and confirm.get("enabled") and confirm.get("hitOk")):
        return {"reason": confirm.get("reason", "skip_control_changed_before_click")}
    try:
        dispatch_mouse_click(cdp, confirm["x"], confirm["y"])
    except Exception as exc:
        return {"reason": f"skip_click_error: {exc}"}
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        stop_check()
        try:
            modal = submit_confirmation_state(cdp)
            if modal.get("ok") and modal.get("exact") and modal.get("enabled"):
                return {"ready_to_submit": True}
            end = cdp.evaluate(JS_FIND_END) or {}
            if end.get("ok") and end.get("exact") and end.get("enabled") and end.get("hitOk"):
                return {"ready_to_end": True}
        except Exception:
            pass
        time.sleep(0.3)
    return {"reason": "exact_skip_clicked_once_but_no_end_or_confirmation_appeared"}


def wait_for_submit_confirmation(
    account: Any,
    cdp: CDP,
    initial_wait: float = 0.0,
    timeout: float = 12.0,
    stop_check: StopCheckFn = _noop,
    notify_discord: NotifierFn = _noop,
) -> tuple[bool, str]:
    """Wait until a verified 'Nộp bài' control inside the modal becomes enabled."""
    started = time.monotonic()
    if initial_wait > 0:
        time.sleep(initial_wait)
    deadline = started + initial_wait + timeout
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        stop_check()
        try:
            success = cdp_read(cdp, JS_SUBMISSION_SUCCESS) or {}
            if success.get("success"):
                return True, "already_submitted"
            _state, items = submit_candidates(cdp)
            ready = [item for item in items if is_dialog_control(item) and item.get("enabled") and item.get("hitOk", True)]
            if ready:
                best = sorted(ready, key=lambda item: item.get("priority", 9))[0]
                with account.lock:
                    account.state = "ready_to_submit"
                account.add_log(
                    f"[END] Submission control is ready after {time.monotonic() - started:.1f}s "
                    f"({best.get('stage')}/{best.get('zone')})."
                )
                return True, "confirmation_dialog_ready"
            last = {
                "reason": "SUBMIT_BUTTON_STILL_DISABLED" if any(is_dialog_control(item) for item in items) else "CONFIRM_MODAL_NOT_FOUND"
            }
        except Exception as exc:
            last = {"reason": f"confirmation_check_error: {type(exc).__name__}"}
        time.sleep(0.25)
    with account.lock:
        account.state = "needs_attention"
    reason = last.get("reason", "confirmation_dialog_not_ready")
    account.add_log(f"[END] No enabled 'Nộp bài' control appeared; no submit action was taken ({reason}).")
    notify_discord(account, "needs_attention", detail=f"Hộp xác nhận nộp bài chưa sẵn sàng ({reason}).")
    return False, reason


def submit_after_end(
    account: Any,
    cdp: CDP,
    initial_wait: float = 0.0,
    stop_check: StopCheckFn = _noop,
    notify_discord: NotifierFn = _noop,
    notify_native: NotifierFn = _noop,
    stop_recording: Callable[[Any], None] = _noop,
    on_port_release: Callable[[int], None] = _noop,
    paths: AppPaths | None = None,
) -> tuple[bool, str]:
    ready, reason = wait_for_submit_confirmation(
        account, cdp, initial_wait=initial_wait, stop_check=stop_check, notify_discord=notify_discord
    )
    if not ready:
        return False, reason
    if account.submit_mode == "manual":
        with account.lock:
            account.state = "ready_to_submit"
        account.add_log("[SUBMIT] Manual mode: confirmation is open; waiting for selection in the dashboard.")
        notify_native(
            "OnLuyen · chờ bạn nộp bài",
            "Hộp xác nhận đã sẵn sàng. Chọn tài khoản này trong dashboard rồi bấm Nộp bài.",
        )
        notify_discord(account, "ready_to_submit", detail="Hộp xác nhận nộp bài đang mở, chờ bấm Nộp bài trên Dashboard.")
        return True, "awaiting_manual_submission"
    account.add_log("[SUBMIT] Clicking the verified 'Nộp bài' button after confirmation.")
    return submit_account(
        account,
        stop_check=stop_check,
        notify_discord=notify_discord,
        notify_native=notify_native,
        stop_recording=stop_recording,
        on_port_release=on_port_release,
        paths=paths,
    )


def finish_exam_once(cdp: CDP, stop_check: StopCheckFn = _noop) -> tuple[bool, str]:
    state = get_page_state(cdp)
    if not is_assignment_in_progress(state):
        return False, "not_in_active_assignment"
    button = cdp_read(cdp, JS_FIND_END) or {}
    if not button.get("ok") or not button.get("exact") or not button.get("enabled") or not button.get("hitOk"):
        return False, button.get("reason", "end_button_not_verified")
    time.sleep(0.25)
    confirm = cdp_read(cdp, JS_FIND_END) or {}
    if not confirm.get("ok") or not confirm.get("exact") or not confirm.get("enabled"):
        return False, "end_button_changed_before_click"
    before = get_question_signature(cdp)
    dispatch_mouse_click(cdp, confirm["x"], confirm["y"])
    deadline = time.monotonic() + 12.0
    while time.monotonic() < deadline:
        stop_check()
        current = get_page_state(cdp)
        body = clean(current.get("text") or "").casefold()
        if re.search(r"(bạn đã hoàn thành|đã làm xong|hoàn thành bài|hoàn tất bài|kết thúc thành công)", body, re.I):
            return True, "completion_confirmed"
        again = cdp.evaluate(JS_FIND_END) or {}
        after = get_question_signature(cdp)
        if not again.get("ok") and before and after and after.get("url") != before.get("url"):
            return True, "assignment_view_changed_after_end"
        time.sleep(0.4)
    return False, "completion_not_confirmed_after_single_click"


def end_account_for_submit(
    account: Any,
    stop_check: StopCheckFn = _noop,
    notify_discord: NotifierFn = _noop,
    notify_native: NotifierFn = _noop,
    stop_recording: Callable[[Any], None] = _noop,
    on_port_release: Callable[[int], None] = _noop,
    paths: AppPaths | None = None,
) -> tuple[bool, str]:
    with account.lock:
        if account.state != "ready_to_end":
            return False, "account_not_waiting_to_end"
        cdp = account.cdp
    if not cdp:
        return False, "browser_connection_missing"
    clicked = False
    try:
        try:
            bring_tab_to_front(cdp)
        except CDPTransportError as exc:
            account.add_log(f"[END] Tab focus response interrupted; continuing ({str(exc)[:160]}).")
        modal_state = submit_confirmation_state(cdp)
        if modal_state.get("ok") or modal_state.get("present"):
            account.add_log("[END] Existing confirmation dialog found; submitting as soon as enabled.")
            return submit_after_end(
                account,
                cdp,
                initial_wait=0.0,
                stop_check=stop_check,
                notify_discord=notify_discord,
                notify_native=notify_native,
                stop_recording=stop_recording,
                on_port_release=on_port_release,
                paths=paths,
            )
        button = cdp_read(cdp, JS_FIND_END) or {}
        if not button.get("ok") or not button.get("exact") or not button.get("enabled") or not button.get("hitOk"):
            modal_state = submit_confirmation_state(cdp)
            if modal_state.get("ok") or modal_state.get("present"):
                return submit_after_end(
                    account,
                    cdp,
                    initial_wait=0.0,
                    stop_check=stop_check,
                    notify_discord=notify_discord,
                    notify_native=notify_native,
                    stop_recording=stop_recording,
                    on_port_release=on_port_release,
                    paths=paths,
                )
            account.add_log(f"[END] Could not verify exact enabled 'KẾT THÚC' ({button.get('reason', 'control_not_verified')}).")
            return False, button.get("reason", "end_button_not_verified")
        time.sleep(0.2)
        confirm = cdp_read(cdp, JS_FIND_END) or {}
        if not confirm.get("ok") or not confirm.get("exact") or not confirm.get("enabled"):
            return False, "end_button_changed_before_click"
        clicked = True
        try:
            dispatch_mouse_click(cdp, confirm["x"], confirm["y"])
        except CDPTransportError as exc:
            account.add_log(f"[END] Click response interrupted; checking dialog ({str(exc)[:180]}).")
            ready, reason = wait_for_submit_confirmation(
                account, cdp, initial_wait=0.0, timeout=8.0, stop_check=stop_check, notify_discord=notify_discord
            )
            if ready:
                return submit_after_end(
                    account,
                    cdp,
                    initial_wait=0.0,
                    stop_check=stop_check,
                    notify_discord=notify_discord,
                    notify_native=notify_native,
                    stop_recording=stop_recording,
                    on_port_release=on_port_release,
                    paths=paths,
                )
            return False, f"end_click_interrupted:{reason}"
        account.add_log("[END] Clicked verified 'KẾT THÚC'; waiting for confirmation dialog.")
        return submit_after_end(
            account,
            cdp,
            initial_wait=0.0,
            stop_check=stop_check,
            notify_discord=notify_discord,
            notify_native=notify_native,
            stop_recording=stop_recording,
            on_port_release=on_port_release,
            paths=paths,
        )
    except Exception as exc:
        if clicked:
            try:
                ready, _reason = wait_for_submit_confirmation(
                    account, cdp, initial_wait=0.0, timeout=4.0, stop_check=stop_check, notify_discord=notify_discord
                )
                if ready:
                    return submit_after_end(
                        account,
                        cdp,
                        initial_wait=0.0,
                        stop_check=stop_check,
                        notify_discord=notify_discord,
                        notify_native=notify_native,
                        stop_recording=stop_recording,
                        on_port_release=on_port_release,
                        paths=paths,
                    )
            except Exception:
                pass
            with account.lock:
                account.state = "needs_attention"
        account.add_log(f"[END] Could not open confirmation dialog ({type(exc).__name__}).")
        return False, "end_click_failed"


def save_submission_screenshot(account: Any, cdp: CDP, paths: AppPaths | None = None) -> str:
    """Capture a viewport PNG proof after verified exam submission."""
    folder = (paths or get_paths()).screenshot_dir
    folder.mkdir(parents=True, exist_ok=True)
    label = clean(str(account.display_name or "")) or clean(str(account.username or "")) or f"account_{account.number}"
    label = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", label).strip(" .")[:60] or f"account_{account.number}"
    stamp = time.strftime("%Y%m%d_%H%M%S")
    target = folder / f"{label}_{stamp}.png"
    result = cdp.call("Page.captureScreenshot", {"format": "png", "fromSurface": True, "captureBeyondViewport": False})
    data = result.get("data")
    if not data:
        raise RuntimeError("Screenshot data was empty.")
    atomic_write_bytes(target, base64.b64decode(data, validate=True))
    return str(target)


def close_account_browser_after_submission(
    account: Any, on_port_release: Callable[[int], None] = _noop
) -> None:
    with account.lock:
        proc, cdp, web = account.browser_proc, account.cdp, account.web_cdp
        port = account.cdp_port
    for conn in (web, cdp):
        try:
            if conn:
                conn.close()
        except Exception:
            pass
    terminate_process_tree(proc)
    with account.lock:
        account.cdp = None
        account.web_cdp = None
        account.browser_proc = None
        account.cdp_port = None
    if port:
        on_port_release(int(port))
    account.add_log("[BROWSER] Screenshot saved; closed OnLuyen and AI browser tabs.")


def mark_account_submitted(
    account: Any,
    cdp: CDP,
    notify_discord: NotifierFn = _noop,
    notify_native: NotifierFn = _noop,
    stop_recording: Callable[[Any], None] = _noop,
    on_port_release: Callable[[int], None] = _noop,
    paths: AppPaths | None = None,
) -> str:
    screenshot = ""
    try:
        time.sleep(2.0)
        screenshot = save_submission_screenshot(account, cdp, paths=paths)
    except Exception as exc:
        account.add_log(f"[SCREENSHOT] Submission succeeded, but screenshot failed ({type(exc).__name__}).")
    with account.lock:
        account.state = "submitted"
        account.submitted_screenshot = screenshot
        account.completed_at = time.strftime("%H:%M:%S %d/%m/%Y")
    account.add_log("[SUBMIT] Submission verified." + (f" Screenshot: {screenshot}" if screenshot else ""))
    email = account.username or f"tài khoản {account.number}"
    count_text = (
        f"{account.completed_questions}/{account.total_questions} câu" if account.total_questions else "đã hoàn thành bài"
    )
    notify_discord(
        account,
        "submitted",
        detail=f"Đã xác nhận nộp bài ({count_text})." + (f" Ảnh chụp: {Path(screenshot).name}" if screenshot else ""),
    )
    if screenshot:
        stop_recording(account)
        close_account_browser_after_submission(account, on_port_release=on_port_release)
        notify_native(
            "OnLuyen · hoàn thành, cần kiểm tra",
            f"{email} đã nộp bài ({count_text}). Ảnh chụp đã lưu trong OnLuyen_Submitted.",
        )
    else:
        notify_native(
            "OnLuyen · cần kiểm tra ảnh",
            f"{email} đã nộp bài ({count_text}), nhưng chưa lưu được ảnh; giữ cửa sổ để kiểm tra.",
        )
    return screenshot


def dispatch_submit_click(
    cdp: CDP, account: Any, button: dict[str, Any], stage: str, mode: str = "auto"
) -> tuple[str, bool, bool]:
    """Click a verified submit or final-confirm control via mouse or DOM without replay duplicates."""
    label = "final confirmation" if stage == "confirm" else "'Nộp bài'"
    click_script = JS_FINAL_SUBMIT_CONFIRM_CLICK if stage == "confirm" else JS_SUBMIT_MODAL_CLICK
    can_mouse = bool(button.get("hitOk") and button.get("x") is not None and button.get("y") is not None)
    if mode in ("mouse", "auto") and can_mouse:
        try:
            dispatch_mouse_click(cdp, button["x"], button["y"])
            account.add_log(
                f"[SUBMIT] Clicked exact {label} via mouse ({float(button['x']):.0f},{float(button['y']):.0f})."
            )
            return "mouse", True, stage == "confirm"
        except CDPTransportError as exc:
            account.add_log(f"[SUBMIT] Mouse click interrupted; verifying ({str(exc)[:160]}).")
            return "mouse", False, True
        except Exception as exc:
            account.add_log(f"[SUBMIT] Mouse click failed ({type(exc).__name__}); falling back to DOM click.")
    try:
        click = cdp.evaluate(click_script) or {}
        if click.get("clicked"):
            account.add_log(f"[SUBMIT] Clicked exact {label} via DOM.")
            return "dom", True, False
    except CDPTransportError as exc:
        account.add_log(f"[SUBMIT] DOM click interrupted by navigation; checking result ({str(exc)[:180]}).")
        return "dom", False, True
    except Exception as exc:
        account.add_log(f"[SUBMIT] DOM click failed ({type(exc).__name__}).")
    return "dom", False, False


def wait_submit_outcome(
    cdp: CDP, clicked_sig: str = "", timeout: float = SUBMIT_OUTCOME_TIMEOUT, stop_check: StopCheckFn = _noop
) -> tuple[str, dict[str, Any]]:
    deadline = time.monotonic() + timeout
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        stop_check()
        try:
            last = cdp_read(cdp, JS_SUBMISSION_SUCCESS) or {}
        except CDPTransportError:
            time.sleep(0.35)
            continue
        if last.get("success"):
            return "success", last
        body = clean(str(last.get("text") or ""))
        if re.search(r"(đã xảy ra lỗi|something went wrong|không thể nộp|có lỗi xảy ra|lỗi hệ thống)", body, re.I):
            return "error", last
        try:
            _state, items = submit_candidates(cdp)
        except CDPTransportError:
            time.sleep(0.35)
            continue
        if clicked_sig and all(item.get("sig") != clicked_sig for item in items):
            return "changed", last
        if any(item.get("stage") == "confirm" and item.get("enabled") for item in items):
            return "changed", last
        if not items:
            return "closed", last
        time.sleep(0.35)
    return "timeout", last


def reopen_completion_dialog(cdp: CDP, account: Any, attempted: list[str]) -> bool:
    marker = "END|reopen"
    if marker in attempted:
        return False
    try:
        end_btn = cdp_read(cdp, JS_FIND_END) or {}
    except CDPTransportError:
        return False
    if not (end_btn.get("ok") and end_btn.get("exact") and end_btn.get("enabled") and end_btn.get("hitOk")):
        return False
    attempted.append(marker)
    try:
        dispatch_mouse_click(cdp, end_btn["x"], end_btn["y"])
        account.add_log("[SUBMIT] Confirmation dialog was gone; reopened once via 'KẾT THÚC'.")
        return True
    except Exception:
        return False


def submit_account_once(
    account: Any,
    stop_check: StopCheckFn = _noop,
    notify_discord: NotifierFn = _noop,
    notify_native: NotifierFn = _noop,
    stop_recording: Callable[[Any], None] = _noop,
    on_port_release: Callable[[int], None] = _noop,
    paths: AppPaths | None = None,
) -> tuple[bool, str]:
    with account.lock:
        if account.state not in ("ready_to_submit", "submission_unconfirmed"):
            return False, "account_not_waiting_to_submit"
        cdp = account.cdp
    if not cdp:
        return False, "browser_connection_missing"
    attempted: list[str] = []
    last_success: dict[str, Any] = {}
    last_reason = "SUBMIT_CONTROL_NOT_FOUND"
    worker_id = f"account_{account.number}"
    try:
        try:
            bring_tab_to_front(cdp)
        except CDPTransportError as exc:
            account.add_log(f"[SUBMIT] Tab focus response interrupted; continuing ({str(exc)[:160]}).")
        already = cdp_read(cdp, JS_SUBMISSION_SUCCESS) or {}
        if already.get("success"):
            mark_account_submitted(
                account,
                cdp,
                notify_discord=notify_discord,
                notify_native=notify_native,
                stop_recording=stop_recording,
                on_port_release=on_port_release,
                paths=paths,
            )
            return True, "submission_success_verified"
        started = time.monotonic()
        while time.monotonic() - started < SUBMIT_TOTAL_BUDGET and len(attempted) < 4:
            stop_check()
            state, items = submit_candidates(cdp)
            usable = [item for item in items if item.get("enabled") and item.get("hitOk", True)]
            fresh = [item for item in usable if item.get("sig") not in attempted]
            if not fresh:
                if usable:
                    last_reason = "SUBMIT_CONTROLS_ALREADY_TRIED"
                    break
                last_reason = "SUBMIT_CONTROL_DISABLED_OR_COVERED" if items else "CONFIRM_MODAL_NOT_FOUND"
                if reopen_completion_dialog(cdp, account, attempted):
                    time.sleep(0.6)
                    continue
                if time.monotonic() - started > 8.0:
                    break
                time.sleep(0.4)
                continue
            target = fresh[0]
            attempted.append(str(target.get("sig") or ""))
            account.add_log(
                f"[SUBMIT] Click {len(attempted)}/4: {target.get('label')!r} "
                f"({target.get('stage')}/{target.get('zone')}) at {float(target.get('x') or 0):.0f},{float(target.get('y') or 0):.0f}."
            )
            _method, sent, uncertain = dispatch_submit_click(
                cdp, account, target, str(target.get("stage") or "summary"), mode="auto"
            )
            if not sent and not uncertain:
                last_reason = "SUBMIT_CLICK_NOT_DISPATCHED"
                time.sleep(0.3)
                continue
            outcome, last_success = wait_submit_outcome(
                cdp, clicked_sig=str(target.get("sig") or ""), stop_check=stop_check
            )
            if outcome == "success":
                mark_account_submitted(
                    account,
                    cdp,
                    notify_discord=notify_discord,
                    notify_native=notify_native,
                    stop_recording=stop_recording,
                    on_port_release=on_port_release,
                    paths=paths,
                )
                return True, "submission_success_verified"
            if outcome == "error":
                last_reason = "SUBMIT_PAGE_ERROR"
                break
            if outcome == "timeout":
                last_reason = "SUBMIT_CLICK_HAD_NO_VISIBLE_EFFECT"
        try:
            labels = cdp_read(cdp, JS_VISIBLE_ACTION_LABELS) or []
            state, items = submit_candidates(cdp)
            account.add_log(
                f"[SUBMIT-DIAG] reason={last_reason} url={str((last_success or {}).get('url') or state.get('url') or '')[:120]} "
                f"controls={[(i.get('label'), i.get('zone'), bool(i.get('enabled'))) for i in items]} "
                f"buttons={','.join(labels[:10])}"
            )
        except Exception:
            pass
        with account.lock:
            account.state = "submission_unconfirmed"
        account.add_log(f"[SUBMIT] {len(attempted)} click(s) sent without verified success ({last_reason}).")
        log_event("SUBMIT", f"Submission unverified after {len(attempted)} click(s): {last_reason}", worker=worker_id, paths=paths)
        return False, "submission_success_not_verified"
    except Exception as exc:
        with account.lock:
            account.state = "submission_unconfirmed"
        account.add_log(f"[SUBMIT] Submission could not be confirmed ({type(exc).__name__}).")
        log_event("SUBMIT", f"Submission raised {type(exc).__name__}", worker=worker_id, error=exc, paths=paths)
        return False, "submission_click_or_verification_failed"


def submit_account(
    account: Any,
    stop_check: StopCheckFn = _noop,
    notify_discord: NotifierFn = _noop,
    notify_native: NotifierFn = _noop,
    stop_recording: Callable[[Any], None] = _noop,
    on_port_release: Callable[[int], None] = _noop,
    paths: AppPaths | None = None,
) -> tuple[bool, str]:
    if not account.submit_lock.acquire(blocking=False):
        account.add_log("[SUBMIT] Submission already in progress; skipped duplicate click.")
        return False, "submission_already_in_progress"
    try:
        return submit_account_once(
            account,
            stop_check=stop_check,
            notify_discord=notify_discord,
            notify_native=notify_native,
            stop_recording=stop_recording,
            on_port_release=on_port_release,
            paths=paths,
        )
    finally:
        account.submit_lock.release()


def submit_now(
    account: Any,
    stop_check: StopCheckFn = _noop,
    notify_discord: NotifierFn = _noop,
    notify_native: NotifierFn = _noop,
    stop_recording: Callable[[Any], None] = _noop,
    on_port_release: Callable[[int], None] = _noop,
    paths: AppPaths | None = None,
) -> tuple[bool, str]:
    """One-shot operation: open confirmation dialog if needed, wait, and submit."""
    with account.lock:
        state = account.state
    if state == "ready_to_end":
        ok, reason = end_account_for_submit(
            account,
            stop_check=stop_check,
            notify_discord=notify_discord,
            notify_native=notify_native,
            stop_recording=stop_recording,
            on_port_release=on_port_release,
            paths=paths,
        )
        with account.lock:
            new_state = account.state
        if not ok:
            return False, reason
        if new_state == "submitted":
            return True, "submission_success_verified"
        if new_state != "ready_to_submit":
            return True, reason
    return submit_account(
        account,
        stop_check=stop_check,
        notify_discord=notify_discord,
        notify_native=notify_native,
        stop_recording=stop_recording,
        on_port_release=on_port_release,
        paths=paths,
    )
