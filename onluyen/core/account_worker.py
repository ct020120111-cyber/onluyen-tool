"""AccountSession state machine, persistent storage, registry, browser lifecycle, and ThreadSupervisor."""

from __future__ import annotations

import hashlib
import json
import secrets
import threading
import time
from typing import Any, Callable

from onluyen.ai.filters import clean
from onluyen.config import ConfigStore, get_config
from onluyen.core.browser import (
    clear_stale_browser_locks,
    find_browser,
    find_free_port,
    launch_isolated_browser,
    read_devtools_active_port,
    terminate_process_tree,
)
from onluyen.core.cdp import (
    CDP,
    CDPTransportError,
    bring_tab_to_front,
    cdp_new_tab,
    connect_browser_port,
    prepare_background_page,
)
from onluyen.core.navigation import (
    DEFAULT_ONLUYEN_URL,
    page_has_login_form,
    run_assignment,
    try_onluyen_login,
    wait_for_assignment_forever,
)
from onluyen.core.question_map import (
    QuestionLogger,
    get_completion_progress,
    get_page_state,
    is_assignment_completed,
    is_assignment_in_progress,
    is_login_page,
)
from onluyen.core.recorder import record_loop
from onluyen.core.scoring import compute_account_score
from onluyen.core.submit import end_account_for_submit, submit_after_end
from onluyen.utils.atomic import atomic_write_json
from onluyen.utils.logging_setup import log_event
from onluyen.utils.net import http_get_json
from onluyen.utils.paths import AppPaths, get_paths
from onluyen.utils.redact import redact_message

_HISTORY_LOCK = threading.RLock()
_STATS_LOCK = threading.RLock()
_BROWSER_START_LOCK = threading.Lock()
_RESERVED_CDP_PORTS: set[int] = set()
_ASSIGNMENT_CURSORS: dict[int, int] = {}

NotifierFn = Callable[..., None]

STATE_TRANSITIONS: dict[str, set[str]] = {
    "stopped": {"starting", "stopping"},
    "starting": {"running", "needs_attention", "stopping", "stopped"},
    "running": {"ready_to_end", "ready_to_submit", "finished", "needs_attention", "stopping", "stopped"},
    "ready_to_end": {"ready_to_submit", "submitted", "needs_attention", "stopping", "stopped"},
    "ready_to_submit": {"submitted", "submission_unconfirmed", "needs_attention", "stopping", "stopped"},
    "submission_unconfirmed": {"submitted", "ready_to_submit", "needs_attention", "stopping", "stopped"},
    "submitted": {"starting", "stopped"},
    "finished": {"starting", "stopped"},
    "needs_attention": {"starting", "stopping", "stopped"},
    "stopping": {"stopped"},
}


class AccountStopped(Exception):
    """Raised immediately inside worker loops when stop_event is set."""


def _noop(*_args: Any, **_kwargs: Any) -> None:
    return None


def _extract_tf_verified_items(entry: dict[str, Any]) -> int | None:
    result_text = str(entry.get("result") or "")
    matches = re_findall_tf(result_text)
    return sum(1 for val in matches if val.lower() == "true") if matches else None


def re_findall_tf(text: str) -> list[str]:
    import re

    return re.findall(r"verified=(True|False)", str(text or ""), re.I)


def account_profile_key(username: str) -> str:
    return hashlib.sha256(clean(str(username or "")).casefold().encode("utf-8")).hexdigest()[:16]


def load_question_history(number: int, paths: AppPaths | None = None) -> list[dict[str, Any]]:
    target = (paths or get_paths()).dashboard_history_file
    with _HISTORY_LOCK:
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            items = data.get(str(number), []) if isinstance(data, dict) else []
            return [dict(item) for item in items[-300:] if isinstance(item, dict)]
        except (OSError, ValueError):
            return []


def save_question_history(number: int, items: list[dict[str, Any]], paths: AppPaths | None = None) -> None:
    target = (paths or get_paths()).dashboard_history_file
    with _HISTORY_LOCK:
        try:
            data = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {}
            if not isinstance(data, dict):
                data = {}
        except (OSError, ValueError):
            data = {}
        data[str(number)] = [dict(item) for item in items[-300:]]
        atomic_write_json(target, data)


def clear_question_history_file(
    account_id: int | None = None,
    clear_all: bool = False,
    registry: AccountRegistry | None = None,
    paths: AppPaths | None = None,
) -> None:
    target = (paths or get_paths()).dashboard_history_file
    with _HISTORY_LOCK:
        try:
            data = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {}
            if not isinstance(data, dict):
                data = {}
        except (OSError, ValueError):
            data = {}
        if clear_all:
            if registry is not None:
                for acc in registry.list_accounts():
                    with acc.lock:
                        acc.question_history.clear()
            data = {}
        elif account_id is not None:
            if registry is not None:
                acc = registry.get(account_id)
                if acc is not None:
                    with acc.lock:
                        acc.question_history.clear()
            data.pop(str(int(account_id)), None)
        atomic_write_json(target, data)


def load_account_stats(number: int, paths: AppPaths | None = None) -> dict[str, Any]:
    target = (paths or get_paths()).dashboard_stats_file
    with _STATS_LOCK:
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            rec = data.get(str(number), {}) if isinstance(data, dict) else {}
            return dict(rec) if isinstance(rec, dict) else {}
        except (OSError, ValueError):
            return {}


def save_account_stats(number: int, stats: dict[str, Any], paths: AppPaths | None = None) -> None:
    target = (paths or get_paths()).dashboard_stats_file
    with _STATS_LOCK:
        try:
            data = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {}
            if not isinstance(data, dict):
                data = {}
        except (OSError, ValueError):
            data = {}
        data[str(number)] = dict(stats or {})
        atomic_write_json(target, data)


class AccountSession:
    """Thread-safe session model representing one OnLuyen student slot."""

    def __init__(
        self,
        number: int,
        config: ConfigStore | None = None,
        paths: AppPaths | None = None,
        on_sync: Callable[..., None] | None = None,
    ) -> None:
        self.number = int(number)
        self.config = config or get_config()
        self.paths = paths or self.config.paths
        self._on_sync = on_sync
        self.lock = threading.RLock()
        self.submit_lock = threading.Lock()
        self.stop_event = threading.Event()
        self.worker: threading.Thread | None = None
        self.browser_proc: Any = None
        self.cdp_port: int | None = None
        self.cdp: CDP | None = None
        self.web_cdp: CDP | None = None
        self.profile: Any = None
        self.profile_key: str | None = None
        self.preserve_browser_on_stop = False
        self.state = "stopped"
        self.logs: list[dict[str, str]] = []
        self.submitted_screenshot = ""
        self.username = ""
        saved_names = self.config.get("account_names") or {}
        self.display_name = str(saved_names.get(str(self.number), "") or "").strip()
        self.completed_at = ""
        self.completed_questions = 0
        self.total_questions = 0
        self.current_question = ""
        self.current_question_text = ""
        self.current_section = ""
        self.question_map: dict[str, Any] = {"total": 0, "done": 0, "remaining": 0, "current": 0, "items": [], "updated_at": ""}
        self.question_times: list[dict[str, Any]] = []
        self.started_at = 0.0
        self.started_at_str = ""
        self.ended_at = 0.0
        self.discord_confirmed = False
        self.discord_confirmed_by = ""
        self.discord_confirmed_at = ""
        self.discord_pinged_by = ""
        self.discord_pinged_at = ""
        self.question_history = load_question_history(self.number, paths=self.paths)
        saved_stats = load_account_stats(self.number, paths=self.paths)
        self.session_id = str(saved_stats.get("session_id") or "")
        if saved_stats.get("username"):
            self.username = str(saved_stats.get("username") or "")
        if isinstance(saved_stats.get("question_times"), list):
            self.question_times = [dict(x) for x in saved_stats["question_times"][-200:] if isinstance(x, dict)]
        if isinstance(saved_stats.get("question_map"), dict):
            qm = saved_stats["question_map"]
            self.question_map = {
                "total": int(qm.get("total") or 0),
                "done": int(qm.get("done") or 0),
                "remaining": int(qm.get("remaining") or 0),
                "current": int(qm.get("current") or 0),
                "items": list(qm.get("items") or []),
                "updated_at": str(qm.get("updated_at") or ""),
            }
        self.completed_questions = int(saved_stats.get("completed_questions") or 0)
        self.total_questions = int(saved_stats.get("total_questions") or 0)
        self.current_question = str(saved_stats.get("current_question") or "")
        self.current_section = str(saved_stats.get("current_section") or "")
        self.started_at = float(saved_stats.get("started_at") or 0.0)
        self.started_at_str = str(saved_stats.get("started_at_str") or "")
        self.ended_at = float(saved_stats.get("ended_at") or 0.0)
        self.completed_at = str(saved_stats.get("completed_at") or "")
        self.submit_mode = "manual"
        wrong_cfg = (self.config.get("account_wrong") or {}).get(str(self.number)) or {}
        try:
            self.wrong_answer_count = max(0, min(200, int(wrong_cfg.get("count") or 0)))
        except (TypeError, ValueError):
            self.wrong_answer_count = 0
        self.wrong_answer_enabled = bool(wrong_cfg.get("enabled")) and self.wrong_answer_count > 0
        self.wrong_answer_used = 0
        self.hold_until = 0.0
        self.hold_announced = False
        self.recording = False
        self.recording_stop: threading.Event | None = None
        self.recording_thread: threading.Thread | None = None
        self.recording_file = ""
        self.recording_error = ""

    def set_state(self, new_state: str) -> None:
        with self.lock:
            self.state = new_state

    def add_log(self, message: str) -> None:
        safe = redact_message(str(message or "")).replace("\x00", "")[:2500]
        with self.lock:
            self.logs.append({"time": time.strftime("%H:%M:%S"), "message": safe})
            del self.logs[:-500]
        if not safe.startswith("[DISCORD]") and self._on_sync is not None:
            self._on_sync(self, immediate=False)

    def persist_stats(self) -> None:
        with self.lock:
            payload = {
                "session_id": self.session_id,
                "username": self.username,
                "completed_questions": int(self.completed_questions or 0),
                "total_questions": int(self.total_questions or 0),
                "current_question": self.current_question,
                "current_section": self.current_section,
                "started_at": float(self.started_at or 0.0),
                "started_at_str": self.started_at_str,
                "ended_at": float(self.ended_at or 0.0),
                "completed_at": self.completed_at,
                "question_map": dict(self.question_map),
                "question_times": list(self.question_times[-200:]),
            }
        save_account_stats(self.number, payload, paths=self.paths)

    def _session_history_items(self) -> list[dict[str, Any]]:
        with self.lock:
            items = list(self.question_history)
            sid = str(getattr(self, "session_id", "") or "")
        if sid:
            return [x for x in items if str(x.get("session_id") or "") == sid]
        return items

    def record_question(
        self,
        number: Any,
        kind: str,
        qid: str,
        question: str,
        options: str,
        answer: Any,
        result: Any,
        verified: bool,
        skipped: bool = False,
        skip_reason: str = "",
    ) -> None:
        entry: dict[str, Any] = {
            "number": str(number or ""),
            "kind": str(kind or ""),
            "qid": str(qid or ""),
            "question": str(question or "")[:5000],
            "options": str(options or "")[:2500],
            "answer": "" if skipped else str(answer or "")[:2500],
            "result": str(result or "")[:500],
            "verified": bool(verified),
            "skipped": bool(skipped),
            "skip_reason": str(skip_reason or "")[:300],
            "session_id": str(getattr(self, "session_id", "") or ""),
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        if entry["kind"].strip().lower() == "truefalse":
            tf_cnt = _extract_tf_verified_items(entry)
            if tf_cnt is not None and "cố tình sai" not in entry["answer"].lower():
                entry["tf_correct_items"] = tf_cnt
                if tf_cnt == 4:
                    entry["verified"] = True
        with self.lock:
            same = next(
                (
                    i
                    for i, old in enumerate(self.question_history)
                    if (entry["qid"] and old.get("qid") == entry["qid"])
                    or (not entry["qid"] and old.get("number") == entry["number"] and old.get("question") == entry["question"])
                ),
                None,
            )
            if same is None:
                self.question_history.append(entry)
            else:
                old_entry = self.question_history.pop(same)
                if skipped and old_entry.get("verified") and old_entry.get("answer"):
                    old_entry["time"] = entry["time"]
                    if entry["session_id"]:
                        old_entry["session_id"] = entry["session_id"]
                    self.question_history.append(old_entry)
                else:
                    self.question_history.append(entry)
            del self.question_history[:-300]
            saved_history = [dict(item) for item in self.question_history]
        save_question_history(self.number, saved_history, paths=self.paths)
        self.persist_stats()

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            now = time.time()
            end_time = now if self.worker and self.worker.is_alive() else (self.ended_at or now)
            elapsed = max(0.0, end_time - self.started_at) if self.started_at else 0.0
            speed = self.completed_questions / (elapsed / 60.0) if elapsed > 0 else 0.0
            percent = min(100.0, self.completed_questions * 100.0 / self.total_questions) if self.total_questions else 0.0
            remaining = max(0, self.total_questions - self.completed_questions) if self.total_questions else None
            eta_seconds = int(remaining / speed * 60) if remaining is not None and speed > 0 else None
            finish_at = time.strftime("%H:%M", time.localtime(now + eta_seconds)) if eta_seconds is not None else ""
            return {
                "id": self.number,
                "state": self.state,
                "logs": list(self.logs[-200:]),
                "submitted_screenshot": self.submitted_screenshot,
                "username": self.username,
                "display_name": self.display_name,
                "completed_at": self.completed_at,
                "completed_questions": self.completed_questions,
                "total_questions": self.total_questions,
                "current_question": self.current_question,
                "current_question_text": self.current_question_text,
                "current_section": self.current_section,
                "question_map": dict(self.question_map),
                "question_times": list(self.question_times[-120:]),
                "wrong_answer_enabled": self.wrong_answer_enabled,
                "wrong_answer_count": self.wrong_answer_count,
                "wrong_answer_used": self.wrong_answer_used,
                "started_at_str": self.started_at_str,
                "discord_confirmed": self.discord_confirmed,
                "discord_confirmed_by": self.discord_confirmed_by,
                "discord_confirmed_at": self.discord_confirmed_at,
                "discord_pinged_by": self.discord_pinged_by,
                "discord_pinged_at": self.discord_pinged_at,
                "progress_percent": round(percent, 1),
                "speed_per_minute": round(speed, 2),
                "eta_seconds": eta_seconds,
                "estimated_finish_at": finish_at,
                "question_count": len(self.question_history),
                "score": compute_account_score(self._session_history_items(), total_questions=self.total_questions),
                "hold_remaining": max(0, int(self.hold_until - time.time() + 0.999)),
                "recording": self.recording,
                "recording_file": self.recording_file,
                "recording_error": self.recording_error,
            }

    def clear_logs(self) -> None:
        with self.lock:
            self.logs.clear()


class AccountRegistry:
    """Thread-safe container and CRUD helper for OnLuyen AccountSession slots."""

    def __init__(self, config: ConfigStore | None = None, on_sync: Callable[..., None] | None = None) -> None:
        self.config = config or get_config()
        self.paths = self.config.paths
        self.on_sync = on_sync
        self._lock = threading.RLock()
        self._accounts: list[AccountSession] = []
        self._init_from_config()

    def _init_from_config(self) -> None:
        creds = self.config.get("account_credentials") or {}
        names = self.config.get("account_names") or {}
        raw_count = self.config.get("account_count")
        saved_count = 3 if raw_count is None else int(raw_count)
        ids = set(range(1, max(0, min(100, saved_count)) + 1))
        for src in (creds, names):
            for k in src:
                try:
                    num = int(k)
                    if 1 <= num <= 100:
                        ids.add(num)
                except (TypeError, ValueError):
                    pass
        with self._lock:
            self._accounts = [
                AccountSession(i, config=self.config, paths=self.paths, on_sync=self.on_sync) for i in sorted(ids)
            ]

    def list_accounts(self) -> list[AccountSession]:
        with self._lock:
            return list(self._accounts)

    def get(self, number: int) -> AccountSession | None:
        with self._lock:
            return next((a for a in self._accounts if a.number == int(number)), None)

    def add_account(self) -> AccountSession:
        with self._lock:
            next_num = max((a.number for a in self._accounts), default=0) + 1
            account = AccountSession(next_num, config=self.config, paths=self.paths, on_sync=self.on_sync)
            self._accounts.append(account)
            return account

    def delete_accounts(self, account_ids: list[int] | None = None, empty_only: bool = False) -> list[int]:
        deleted_ids: list[int] = []
        creds = dict(self.config.get("account_credentials") or {})
        names = dict(self.config.get("account_names") or {})
        holds = dict(self.config.get("account_hold_seconds") or {})
        with self._lock:
            remaining: list[AccountSession] = []
            for acc in self._accounts:
                with acc.lock:
                    alive = bool(acc.worker and acc.worker.is_alive())
                    is_stopped = (not alive) and acc.state in ("stopped", "needs_attention", "finished", "submitted")
                    cred = creds.get(str(acc.number)) or {}
                    u_val = clean(acc.username or "") or clean(cred.get("username") or "")
                    p_val = str(cred.get("password") or "").strip()
                    has_cred = bool(u_val or p_val)
                    has_name = bool(clean(acc.display_name or "") or clean(names.get(str(acc.number)) or ""))
                    has_logs = bool(acc.logs)
                should_delete = False
                if empty_only and (not alive) and not has_cred and not has_name:
                    should_delete = True
                elif account_ids is not None and acc.number in account_ids and (not alive):
                    should_delete = True
                if should_delete:
                    deleted_ids.append(acc.number)
                else:
                    remaining.append(acc)
            self._accounts[:] = remaining
        if deleted_ids:
            for aid in deleted_ids:
                creds.pop(str(aid), None)
                names.pop(str(aid), None)
                holds.pop(str(aid), None)
            self.config.update(
                {
                    "account_credentials": creds,
                    "account_names": names,
                    "account_hold_seconds": holds,
                    "account_count": len(remaining),
                }
            )
            for aid in deleted_ids:
                clear_question_history_file(account_id=aid, paths=self.paths)
        return deleted_ids


def _release_port(port: int) -> None:
    with _BROWSER_START_LOCK:
        _RESERVED_CDP_PORTS.discard(int(port))


def open_account_browser(account: AccountSession, url: str, username: str) -> tuple[CDP, str, int, Any]:
    """Open or safely reuse an isolated Chrome/Edge profile (or embedded Android WebView tab)."""
    from .android_webview_cdp import is_android_webview_bridge_available, open_webview_tab

    profile_key = f"account_{account.number}_{account_profile_key(username)}"
    if is_android_webview_bridge_available():
        existing_proc = account.browser_proc
        if existing_proc is not None and existing_proc.poll() is None and account.profile_key == profile_key and account.cdp is not None:
            return account.cdp, "android-webview", int(account.cdp_port or 0), existing_proc
        for conn in (account.web_cdp, account.cdp):
            try:
                if conn:
                    conn.close()
            except Exception:
                pass
        if existing_proc is not None:
            terminate_process_tree(existing_proc)
        account.profile = account.paths.browser_sessions_dir / profile_key
        account.profile_key = profile_key
        proc_wv, bound_port, cdp_wv = open_webview_tab(profile_key, url)
        account.browser_proc = proc_wv  # type: ignore[assignment]
        account.cdp_port = bound_port
        account.cdp = cdp_wv  # type: ignore[assignment]
        account.add_log("[BROWSER] Đang dùng WebView tích hợp sẵn trên Android (không cần Termux/Chromium).")
        return cdp_wv, "android-webview", int(bound_port), proc_wv  # type: ignore[return-value]

    existing_proc = account.browser_proc
    existing_port = account.cdp_port
    if existing_proc is not None and existing_proc.poll() is None and existing_port:
        if account.profile_key == profile_key:
            tabs = http_get_json(f"http://127.0.0.1:{existing_port}/json/list", timeout=2.0) or []
            tab = next(
                (t for t in tabs if t.get("type") == "page" and t.get("webSocketDebuggerUrl") and "onluyen.vn" in str(t.get("url") or "").lower()),
                None,
            )
            if tab:
                cdp = CDP(tab["webSocketDebuggerUrl"])
                cdp.target_host = "app.onluyen.vn"
                cdp.connect()
                cdp.call("Page.enable")
                account.cdp = cdp
                return cdp, (find_browser() or "browser"), int(existing_port), existing_proc
        for conn in (account.web_cdp, account.cdp):
            try:
                if conn:
                    conn.close()
            except Exception:
                pass
        terminate_process_tree(existing_proc)
        account.browser_proc = None
        account.cdp_port = None
        account.cdp = None
        account.web_cdp = None

    account.profile = account.paths.browser_sessions_dir / profile_key
    account.profile_key = profile_key
    last_err: Exception | None = None
    for attempt in range(1, 4):
        if account.stop_event.is_set():
            raise AccountStopped()
        port = 0
        try:
            with _BROWSER_START_LOCK:
                port = find_free_port(9222, 9300)
                while port in _RESERVED_CDP_PORTS:
                    port = find_free_port(port + 1, 9300)
                _RESERVED_CDP_PORTS.add(port)
            proc, bound_port, cdp = launch_isolated_browser(profile_key, url, port=port, paths=account.paths)
            account.browser_proc = proc
            account.cdp_port = bound_port
            account.cdp = cdp
            cdp.call("Page.enable")
            return cdp, (find_browser() or "browser"), bound_port, proc
        except Exception as exc:
            last_err = exc
            active = read_devtools_active_port(account.profile, timeout=0.2)
            if active:
                reused = connect_browser_port(active[0], "onluyen.vn")
                if reused:
                    _release_port(port)
                    account.cdp = reused
                    account.cdp_port = active[0]
                    return reused, (find_browser() or "browser"), active[0], account.browser_proc
            _release_port(port)
            clear_stale_browser_locks(account.profile)
            if attempt < 3:
                time.sleep(min(4.0, 0.8 * attempt))
    raise RuntimeError(f"Could not start private browser after 3 attempts: {last_err}")


def set_account_hold(account: AccountSession, seconds: Any) -> tuple[bool, str]:
    """Pause worker activity for an account slot for 1..86400 seconds."""
    try:
        secs = int(seconds)
    except (TypeError, ValueError):
        return False, "Thời gian treo không hợp lệ."
    if secs < 1 or secs > 86400:
        return False, "Thời gian treo phải từ 1 đến 86400 giây."
    with account.lock:
        worker = account.worker
        if not worker or not worker.is_alive() or account.stop_event.is_set():
            return False, "Tài khoản chưa chạy; hãy Start trước khi treo."
        account.hold_until = time.time() + secs
        account.hold_announced = False
    account.add_log(f"[HOLD] Đã đặt treo {secs} giây.")
    return True, f"Đã treo tài khoản {account.number} trong {secs} giây."


def clear_account_hold(account: AccountSession) -> tuple[bool, str]:
    """Resume a held account slot immediately."""
    with account.lock:
        was_held = account.hold_until > time.time()
        account.hold_until = 0.0
        account.hold_announced = False
    if was_held:
        account.add_log("[HOLD] Đã bỏ treo theo yêu cầu.")
    return True, f"Đã bỏ treo tài khoản {account.number}."


def _run_account_recording(account: AccountSession, cdp: CDP, stop_event: threading.Event, target: Any) -> None:
    error = ""
    saved = None
    try:
        cdp.call("Page.enable", timeout=5)
        saved = record_loop(cdp, target, stop_event, fps=1.0)
    except Exception as exc:
        error = f"{type(exc).__name__}: {str(exc)[:180]}"
    finally:
        with account.lock:
            account.recording = False
            account.recording_stop = None
            account.recording_thread = None
            account.recording_file = str(saved) if saved else ""
            account.recording_error = error
        if saved:
            account.add_log(f"[RECORD] Đã lưu video màn hình trình duyệt: {saved}")
        elif error:
            account.add_log(f"[RECORD] Không tạo được video ({error}).")
        else:
            account.add_log("[RECORD] Đã dừng; chưa có khung hình để lưu.")


def start_screen_recording(account: AccountSession) -> tuple[bool, str]:
    """Start MJPEG screen recording for an account's open OnLuyen tab."""
    with account.lock:
        cdp = account.cdp
        if cdp is None:
            return False, "Tài khoản chưa mở trình duyệt OnLuyen."
        if account.recording and account.recording_thread and account.recording_thread.is_alive():
            return False, "Tài khoản này đang quay màn hình."
        if account.recording_thread and account.recording_thread.is_alive():
            return False, "Video trước vẫn đang được ghi."
        target_dir = account.paths.root / "OnLuyen_Recordings"
        account.recording = True
        account.recording_file = ""
        account.recording_error = ""
        account.recording_stop = threading.Event()
        ms = (time.time_ns() // 1_000_000) % 1000
        target = target_dir / f"OnLuyen_account_{account.number}_{time.strftime('%Y%m%d_%H%M%S')}_{ms:03d}.avi"
        thread = threading.Thread(
            target=_run_account_recording,
            args=(account, cdp, account.recording_stop, target),
            name=f"screen-recording-{account.number}",
            daemon=True,
        )
        account.recording_thread = thread
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        thread.start()
    except Exception as exc:
        with account.lock:
            account.recording = False
            account.recording_stop = None
            account.recording_thread = None
            account.recording_error = f"{type(exc).__name__}: {str(exc)[:180]}"
        return False, "Không thể bắt đầu quay: " + type(exc).__name__
    account.add_log(f"[RECORD] Bắt đầu quay cửa sổ trang OnLuyen; video sẽ lưu tại {target}.")
    return True, "Recording started."


def stop_screen_recording(account: AccountSession) -> tuple[bool, str]:
    """Stop active screen recording for an account and return saved file path or message."""
    with account.lock:
        event = account.recording_stop
        thread = account.recording_thread
        was_recording = account.recording or bool(thread and thread.is_alive())
        if event:
            event.set()
    if thread and thread.is_alive() and thread is not threading.current_thread():
        thread.join(timeout=15)
    with account.lock:
        still_running = bool(account.recording_thread and account.recording_thread.is_alive())
        path, error = account.recording_file, account.recording_error
    if still_running:
        return False, "Đang chờ khung hình hiện tại hoàn tất."
    if not was_recording:
        return True, "Không có bản quay đang chạy."
    if path:
        return True, path
    return False, error or "Chưa tạo được video."


def request_account_stop(account: AccountSession, close_browser: bool = True) -> None:
    account.stop_event.set()
    with account.lock:
        account.state = "stopping"
        account.preserve_browser_on_stop = not close_browser
        proc, cdp, web = account.browser_proc, account.cdp, account.web_cdp
    for conn in (web, cdp):
        try:
            if conn:
                conn.close()
        except Exception:
            pass
    if close_browser and proc is not None and proc.poll() is None:
        terminate_process_tree(proc)


def account_worker_loop(
    account: AccountSession,
    username: str,
    password: str,
    ai_mode: str,
    provider: str,
    notify_discord: NotifierFn = _noop,
    notify_native: NotifierFn = _noop,
    schedule_sync: Callable[..., None] | None = None,
) -> None:
    def _stop_check() -> None:
        while True:
            if account.stop_event.is_set():
                raise AccountStopped()
            with account.lock:
                remaining = account.hold_until - time.time()
                announce = remaining > 0 and not account.hold_announced
                if announce:
                    account.hold_announced = True
                expired = remaining <= 0 and account.hold_until > 0
                if expired:
                    account.hold_until = 0.0
                    account.hold_announced = False
            if expired:
                account.add_log("[HOLD] Treo đã hết thời gian; tiếp tục chạy.")
            if remaining <= 0:
                return
            if announce:
                account.add_log(f"[HOLD] Tạm dừng thao tác trong {remaining:.0f} giây theo yêu cầu.")
            account.stop_event.wait(min(1.0, remaining))

    worker_id = f"account_{account.number}"
    log_event("WORKER", f"Worker starting (ai_mode={ai_mode}, provider={provider})", worker=worker_id, paths=account.paths)
    with account.lock:
        account.username = username.strip()
        account.state = "starting"
    account.add_log(f"[START] Bắt đầu chạy {username.strip()} (chế độ AI: {ai_mode}, nguồn: {provider}).")
    logger: QuestionLogger | None = None
    try:
        cfg = account.config
        model = str(cfg.get("gemini_model") or "gemini-2.0-flash") if provider == "gemini" else str(cfg.get("openai_model") or "gpt-4o-mini")
        key = cfg.read_api_key_file("gemini") if provider == "gemini" else cfg.read_api_key_file("openai")
        if ai_mode == "api" and not key:
            account.add_log("[AI] Required API key is not configured.")
            account.set_state("needs_attention")
            return
        account.add_log("[BROWSER] Đang mở trình duyệt OnLuyen...")
        cdp, _browser, port, _proc = open_account_browser(account, DEFAULT_ONLUYEN_URL, username)
        prepare_background_page(cdp)
        account.add_log("[PAGE] Đang chờ trang OnLuyen tải xong...")
        state: dict[str, Any] = {}
        readable = 0
        for _ in range(60):
            _stop_check()
            state = get_page_state(cdp)
            if is_login_page(state) or page_has_login_form(cdp):
                break
            readable = readable + 1 if len(clean(state.get("text") or "")) >= 20 else 0
            if readable >= 5:
                break
            time.sleep(0.25)
        loaded_url = str(state.get("url") or "").strip()
        if loaded_url:
            account.add_log(f"[PAGE] Đã mở: {loaded_url[:140]}")
        if is_login_page(state) or page_has_login_form(cdp):
            account.add_log("[LOGIN] Phát hiện trang đăng nhập — đang tự điền tài khoản...")
            res = try_onluyen_login(cdp, username, password, stop_check=_stop_check)
            if res not in ("login_succeeded", "already_signed_in"):
                account.add_log(f"[LOGIN] {res}")
                account.set_state("needs_attention")
                return
            account.add_log("[LOGIN] Đăng nhập OnLuyen thành công!" if res == "login_succeeded" else "[LOGIN] Phiên đã đăng nhập sẵn.")
        else:
            account.add_log("[LOGIN] Đã vào phiên OnLuyen (không hiện form đăng nhập).")
        if ai_mode == "web":
            _stop_check()
            target_url = "https://chatgpt.com/" if provider == "chatgpt" else "https://gemini.google.com/app"
            account.add_log(f"[AI] Đang mở tab Web AI ({provider}): {target_url}")
            account.web_cdp = cdp_new_tab(port, target_url)
            if not account.web_cdp:
                account.add_log("[AI] Could not open web AI tab.")
                account.set_state("needs_attention")
                return
            bring_tab_to_front(cdp)
            account.add_log(f"[AI] Đã kết nối tab {provider} (nếu chưa đăng nhập {provider}, có thể chọn API Key ở Cài đặt).")
        stamp = time.strftime("%Y%m%d_%H%M%S")
        logger = QuestionLogger(
            account.paths.answers_dir / f"onluyen_ai_answers_account_{account.number}_{stamp}.txt",
            account=account,
            paths=account.paths,
        )
        with account.lock:
            account.state = "running"
            account.current_section = "Đang quét bài tập"
        account.add_log("[SCAN] Đang quét danh sách bài tập trên OnLuyen...")
        if schedule_sync:
            schedule_sync(account, immediate=True)

        while not account.stop_event.is_set():
            _stop_check()
            state = get_page_state(cdp)
            if is_assignment_completed(state):
                try:
                    cdp.evaluate("location.href=" + json.dumps(DEFAULT_ONLUYEN_URL, ensure_ascii=False))
                except Exception:
                    pass
                time.sleep(1.0)
                continue
            ready = True if is_assignment_in_progress(state) else wait_for_assignment_forever(
                cdp,
                account=account,
                cursors=_ASSIGNMENT_CURSORS,
                interval=30,
                stop_check=_stop_check,
                notify_native=notify_native,
                stop_error_cls=AccountStopped,
            )
            if ready == "completed_screen":
                continue
            if ready == "no_work_left":
                with account.lock:
                    account.state = "finished"
                    account.completed_at = time.strftime("%H:%M:%S %d/%m/%Y")
                account.add_log("[DONE] Tài khoản không còn bài tập chưa làm.")
                notify_discord(account, "finished", detail="Tài khoản không còn bài tập chưa làm.")
                return
            if not ready:
                continue
            result = run_assignment(
                cdp,
                key,
                model,
                ai_mode,
                provider,
                account.web_cdp,
                logger=logger,
                account=account,
                config=cfg,
                stop_check=_stop_check,
                schedule_sync=schedule_sync,
                notify_discord=notify_discord,
            )
            if result == "completed_screen":
                continue
            if result == "ready_to_end":
                prog = get_completion_progress(cdp)
                with account.lock:
                    account.state = "ready_to_end"
                    account.completed_questions = prog["completed"]
                    account.total_questions = prog["total"]
                account.add_log(f"[DONE] Đã làm xong ({prog['completed']}/{prog['total']} câu); đang mở KẾT THÚC.")
                notify_discord(account, "ready_to_end", detail="Đã hoàn thành; đang mở KẾT THÚC.")
                end_account_for_submit(
                    account,
                    stop_check=_stop_check,
                    notify_discord=notify_discord,
                    notify_native=notify_native,
                    on_port_release=_release_port,
                    paths=account.paths,
                )
                return
            if result == "ready_to_submit":
                prog = get_completion_progress(cdp)
                with account.lock:
                    account.state = "ready_to_submit"
                    account.completed_questions = prog["completed"]
                    account.total_questions = prog["total"]
                account.add_log(f"[DONE] Đã sẵn sàng nộp bài ({prog['completed']}/{prog['total']} câu).")
                submit_after_end(
                    account,
                    cdp,
                    stop_check=_stop_check,
                    notify_discord=notify_discord,
                    notify_native=notify_native,
                    on_port_release=_release_port,
                    paths=account.paths,
                )
                return
            if result in ("finished", True):
                with account.lock:
                    account.state = "finished"
                    account.completed_at = time.strftime("%H:%M:%S %d/%m/%Y")
                account.add_log("[DONE] Bài tập đã hoàn thành.")
                notify_discord(account, "finished", detail="Bài tập đã hoàn thành.")
                return
            if result == "stuck":
                account.add_log("[STUCK] Worker dừng ở bước kiểm tra an toàn — hãy mở tab Hỏi & đáp hoặc Termux:X11 để kiểm tra.")
                account.set_state("needs_attention")
                notify_discord(account, "needs_attention", detail="Worker dừng ở bước kiểm tra an toàn.")
                return
            try:
                cdp.evaluate("location.href=" + json.dumps(DEFAULT_ONLUYEN_URL, ensure_ascii=False))
            except Exception:
                pass
            time.sleep(1.0)
    except AccountStopped:
        account.add_log("[STOP] Stop requested.")
    except CDPTransportError as exc:
        log_event("CDP", "Worker hit CDP transport error", worker=worker_id, error=exc, paths=account.paths)
        account.add_log(f"[CDP] Mất kết nối trình duyệt: {str(exc)[:180]}")
        account.set_state("needs_attention")
    except Exception as exc:
        log_event("ERROR", "Worker stopped safely", worker=worker_id, error=exc, paths=account.paths)
        account.add_log(f"[ERROR] Worker stopped ({type(exc).__name__}): {str(exc)[:200]}")
        account.set_state("needs_attention")
    finally:
        if logger:
            logger.close()
        if account.stop_event.is_set():
            request_account_stop(account, close_browser=not account.preserve_browser_on_stop)
        with account.lock:
            account.ended_at = time.time()
            if account.state not in ("finished", "needs_attention", "ready_to_end", "ready_to_submit", "submitted", "submission_unconfirmed"):
                account.state = "stopped"
        log_event("WORKER", f"Worker finished with state={account.state}", worker=worker_id, paths=account.paths)
        account.persist_stats()
        if schedule_sync:
            schedule_sync(account, immediate=True)


class ThreadSupervisor:
    """Supervises active worker threads and ensures clean shutdown within <= 10s (L4)."""

    def __init__(
        self,
        registry: AccountRegistry,
        notify_discord: NotifierFn = _noop,
        notify_native: NotifierFn = _noop,
        schedule_sync: Callable[..., None] | None = None,
    ) -> None:
        self.registry = registry
        self.notify_discord = notify_discord
        self.notify_native = notify_native
        self.schedule_sync = schedule_sync

    def start_account(self, account: AccountSession, payload: dict[str, Any]) -> tuple[bool, str]:
        username = payload.get("username")
        password = payload.get("password")
        display_name = payload.get("display_name")
        ai_mode, provider = payload.get("ai_mode"), payload.get("provider")
        submit_mode = payload.get("submit_mode", "manual")
        if not isinstance(username, str) or not username.strip() or len(username) > 320:
            return False, "Enter a username first."
        if not isinstance(password, str) or not password or len(password) > 2048:
            return False, "Enter a password first."
        if ai_mode not in ("api", "web") or provider not in ("gemini", "chatgpt"):
            return False, "Choose a supported AI mode and provider."
        if submit_mode not in ("auto", "manual"):
            return False, "Choose automatic submission or dashboard confirmation."
        try:
            wrong_count = max(0, min(200, int(payload.get("wrong_count") or 0)))
        except (TypeError, ValueError):
            wrong_count = 0
        wrong_enabled = bool(payload.get("wrong_enabled")) and wrong_count > 0 and bool(payload.get("wrong_confirmed"))
        wrong_cfg = dict(account.config.get("account_wrong") or {})
        wrong_cfg[str(account.number)] = {"enabled": wrong_enabled, "count": wrong_count}
        account.config.update({"account_wrong": wrong_cfg})
        if ai_mode == "api":
            key = account.config.read_api_key_file("gemini" if provider == "gemini" else "openai")
            if not key:
                return False, "Chưa cấu hình API key. Chọn Web AI hoặc cấu hình API key."
        with account.lock:
            if account.worker and account.worker.is_alive():
                return False, "This account is already running."
            if isinstance(display_name, str):
                account.display_name = clean(display_name)[:80]
            account.username = username.strip()
            account.submit_mode = submit_mode
            account.wrong_answer_enabled = wrong_enabled
            account.wrong_answer_count = wrong_count
            account.wrong_answer_used = 0
            account.submitted_screenshot = ""
            account.completed_at = ""
            now_ts = time.time()
            account.session_id = time.strftime("%Y%m%d_%H%M%S_", time.localtime(now_ts)) + secrets.token_hex(2)
            account.started_at = now_ts
            account.started_at_str = time.strftime("%H:%M:%S %d/%m/%Y", time.localtime(now_ts))
            account.ended_at = 0.0
            account.completed_questions = 0
            account.total_questions = 0
            account.current_question = ""
            account.current_question_text = ""
            account.current_section = "Đang khởi động"
            account.question_times = []
            account.question_map = {"total": 0, "done": 0, "remaining": 0, "current": 0, "items": [], "updated_at": ""}
            account.stop_event = threading.Event()
            account.state = "starting"
            account.worker = threading.Thread(
                target=account_worker_loop,
                args=(account, username, password, ai_mode, provider),
                kwargs={
                    "notify_discord": self.notify_discord,
                    "notify_native": self.notify_native,
                    "schedule_sync": self.schedule_sync,
                },
                name=f"account-worker-{account.number}",
                daemon=False,
            )
            account.worker.start()
        if self.schedule_sync:
            self.schedule_sync(account, immediate=True)
        return True, "Started."

    def stop_account(self, account: AccountSession, close_browser: bool = True, timeout: float = 10.0) -> bool:
        stop_screen_recording(account)
        with account.lock:
            worker = account.worker
            alive = bool(worker and worker.is_alive())
            if not alive and account.state == "stopped" and not account.browser_proc and not account.cdp and not account.web_cdp:
                return True
        request_account_stop(account, close_browser=close_browser)
        if alive and worker is not None:
            worker.join(timeout=timeout)
            if worker.is_alive():
                account.add_log("[STOP] Worker is unwinding a bounded request.")
                return False
        with account.lock:
            account.state = "stopped"
            account.worker = None
            account.cdp = None
            account.web_cdp = None
            if close_browser:
                account.browser_proc = None
                account.cdp_port = None
            account.preserve_browser_on_stop = not close_browser
        return True

    def restart_account(self, account: AccountSession, payload: dict[str, Any]) -> tuple[bool, str]:
        """Stop an account keeping or relaunching its browser session, then start cleanly."""
        if not self.stop_account(account, close_browser=False, timeout=10.0):
            return False, "Account did not finish stopping in time."
        return self.start_account(account, payload)

    def shutdown_all(self, close_browser: bool = False, timeout: float = 10.0) -> bool:
        """Stop all active account threads in parallel within <= ``timeout`` seconds."""
        accounts = self.registry.list_accounts()
        for acc in accounts:
            request_account_stop(acc, close_browser=close_browser)
        deadline = time.monotonic() + float(timeout)
        all_done = True
        for acc in accounts:
            with acc.lock:
                worker = acc.worker
            if worker is not None and worker.is_alive():
                remaining = max(0.05, deadline - time.monotonic())
                worker.join(timeout=remaining)
                if worker.is_alive():
                    all_done = False
            with acc.lock:
                if worker is None or not worker.is_alive():
                    acc.state = "stopped"
                    acc.worker = None
        return all_done
