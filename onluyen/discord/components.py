"""Discord action executor, embed formatters (QA/Stats/Users), and interactive buttons."""

from __future__ import annotations

import re
import secrets
import time
from pathlib import Path
from typing import Any

from onluyen.ai.filters import clean, extract_mcq_letter, parse_tf
from onluyen.core.question_map import extract_options_block, extract_options_from_state
from onluyen.core.scoring import compute_account_score, score_question_entry
from onluyen.core.submit import end_account_for_submit, submit_account, submit_now
from onluyen.discord.channels import (
    CHANNEL_CATEGORIES,
    ChannelMessenger,
    DiscordRestClient,
    DiscordStateStore,
    DiscordSyncWorker,
    auto_map_guild_channels,
    bot_invite_url,
    bot_user_id_from_token,
    normalize_discord_category,
    primary_bot_channel_id,
    resolve_discord_channel,
)
from onluyen.discord.prefix import DiscordCommandQueue, match_accounts_by_short_name
from onluyen.export.xlsx import build_accounts_snapshot_xlsx
from onluyen.utils.net import NetError


def _option_text(options_block: str, target_key: str) -> str:
    if not options_block or not target_key:
        return ""
    key = str(target_key).strip()
    lines = [line.strip() for line in str(options_block).splitlines() if line.strip()]
    if key.lower() in ("a", "b", "c", "d") and any(re.match(r"^[a-d]\s*[.):]", ln) for ln in lines):
        pat = re.compile(rf"^\s*{re.escape(key.lower())}\s*[.):]\s*(.+)$")
    else:
        pat = re.compile(rf"^\s*{re.escape(key.upper())}\s*[.):]\s*(.+)$", re.I)
    for ln in lines:
        m = pat.match(ln)
        if m:
            return clean(m.group(1))[:140]
    return ""


def format_qa_for_discord(account: Any) -> str:
    if account is None:
        return "Không tìm thấy tài khoản này."
    dname = clean(account.display_name or "") or f"Tài khoản {account.number}"
    with account.lock:
        items = list(account.question_history)
        total_q = int(getattr(account, "total_questions", 0) or 0)
    if not items:
        return f"📋 **{dname}** chưa có câu hỏi / đáp án nào được lưu."
    sc = compute_account_score(items, total_questions=total_q)
    score_header = f" · 🎯 **{sc['summary_text']}** ({sc['breakdown_text']})" if sc.get("score_10") is not None else ""
    lines = [f"📋 **Danh sách Hỏi & Đáp — {dname} ({len(items)} câu){score_header}:**"]
    for q in items[-8:]:
        num = q.get("number") or "?"
        q_txt = clean(q.get("question") or "")[:100]
        kind = str(q.get("kind") or "")
        q_sc = score_question_entry(q)
        pts_tag = "[Bỏ qua]" if q_sc["skipped"] else f"[+{q_sc['points']:.2f}đ]"
        options = q.get("options") or extract_options_block(q.get("question") or "") or extract_options_from_state({"text": q.get("question") or ""})
        if kind == "mcq":
            letter = extract_mcq_letter(q.get("answer") or "") or ""
            content = _option_text(options, letter)
            ans_text = f"{letter or clean(q.get('answer') or '')[:40]}{(' — ' + content) if content else ''}"
        elif kind == "truefalse":
            pairs = parse_tf(q.get("answer") or "")
            ans_text = "; ".join(
                f"{k}: {pairs.get(k, '?')}{(' — ' + _option_text(options, k)[:80]) if _option_text(options, k) else ''}"
                for k in ("a", "b", "c", "d")
            )
        else:
            ans_text = clean(q.get("answer") or ("(Đã bỏ qua)" if q.get("skipped") else "(Chưa có)"))[:120]
        if kind in ("mcq", "truefalse") and options and " — " not in ans_text:
            ans_text += "\n  📎 " + clean(options)[:280]
        lines.append(f"• **Câu {num}** {pts_tag}: {q_txt}\n  ➜ **Đáp án:** {ans_text}")
    return "\n".join(lines)[:1950]


def format_stats_for_discord(registry: Any, account_id: int | None = None) -> str:
    if account_id is not None:
        acc = registry.get(account_id)
        if acc is None:
            return f"Không tìm thấy tài khoản #{account_id}."
        targets = [acc]
    else:
        targets = registry.list_accounts()
    if not targets:
        return "📊 Chưa có tài khoản làm bài nào."
    lines = ["📊 **Thống kê & Điểm tạm tính (Thang 10 · GDPT 2025)**"]
    for acc in targets:
        with acc.lock:
            dname = clean(getattr(acc, "display_name", "") or "") or f"Tài khoản #{acc.number}"
            gmail = clean(getattr(acc, "username", "") or "") or "Chưa nhập Gmail"
            state = str(getattr(acc, "state", "stopped") or "stopped")
            done = int(getattr(acc, "completed_questions", 0) or 0)
            total = int(getattr(acc, "total_questions", 0) or 0)
            items = list(getattr(acc, "question_history", []) or [])
            sc = compute_account_score(items, total_questions=total)
        mcq, tf, short = sc["mcq"], sc["truefalse"], sc["short"]
        score_str = f"**{sc['score_10']:.2f} / 10** ({sc['earned_points']:.2f}/{sc['max_points']:.2f}đ)" if sc.get("score_10") is not None else "Chưa có câu được chấm"
        skip_str = f" · ⏭️ Bỏ qua: {sc['skipped_count']}" if sc.get("skipped_count") else ""
        lines.append(
            f"• **{dname}** (#{acc.number} · `{gmail}`) — `{state}` · {done}/{sc['total_questions'] or total or '?'} câu\n"
            f"  🎯 Điểm bài: {score_str}\n"
            f"  📝 Trắc nghiệm: **{mcq['count']}** câu (đúng {mcq['correct']} · {mcq['points']:.2f}đ) · "
            f"☑️ Đúng/Sai: **{tf['count']}** câu ({tf['items_correct']}/{tf['count'] * 4} ý · {tf['points']:.2f}đ) · "
            f"✍️ Tự luận: **{short['count']}** câu (đúng {short['correct']} · {short['points']:.2f}đ){skip_str}"
        )
    return "\n".join(lines)[:1950]


def build_tool_account_payload(auth_service: Any, uname_key: str, event: str = "", password: str = "") -> dict[str, Any] | None:
    snap = auth_service.user_snapshot(uname_key)
    if not snap:
        return None
    user = snap["user"]
    status = snap["status"]
    lic = user.get("license") or {}
    titles = {
        "register": "🆕 Tài khoản đăng nhập mới", "login": "🔓 Đăng nhập",
        "logout": "🔒 Đăng xuất", "grant": "🎁 Cấp key",
        "request": "📩 Yêu cầu cấp key",
        "activate": "✅ Kích hoạt key", "revoke": "⛔ Thu hồi key",
        "delete_key": "🗑️ Đã xóa key", "reset": "🔑 Đổi mật khẩu", "update": "ℹ️ Cập nhật tài khoản",
    }
    uname_disp = str(user.get("username") or uname_key)
    uk_canon = uname_disp.strip().casefold() or str(uname_key).strip().casefold()
    fields: list[dict[str, Any]] = [{"name": "👤 Tên đăng nhập", "value": f"`{uname_disp}`", "inline": True}]
    if user.get("email"):
        fields.append({"name": "📧 Email Google", "value": f"`{str(user['email'])[:100]}`", "inline": True})
    if password:
        fields.append({"name": "🔐 Mật khẩu", "value": f"||`{password}`||", "inline": True})
    lic_state = (
        f"🗑️ Đã xóa bởi Admin ({status.get('delete_reason', '')})" if status.get("deleted_by_admin")
        else ("⛔ Thu hồi" if status.get("revoked") else ("✅ Hoạt động" if status.get("active") else ("⏳ Chờ kích hoạt" if lic.get("pending_activation") else "❌ Chưa có/hết hạn")))
    )[:200]
    exp_text = "Vĩnh viễn [VIP]" if status.get("permanent") else (status.get("expires_at_str") or "—")
    fields.extend([
        {"name": "🛡️ Vai trò", "value": str(user.get("role") or "user"), "inline": True},
        {"name": "🔑 Key", "value": f"`{lic.get('key') or lic.get('deleted_key')}`" if (lic.get("key") or lic.get("deleted_key")) else "—", "inline": False},
        {"name": "📌 Trạng thái key", "value": lic_state, "inline": True},
        {"name": "💻 Thiết bị", "value": status.get("bound_device_summary") or "—", "inline": True},
        {"name": "🕒 Dùng key / Hết hạn", "value": f"{lic.get('activated_at_str') or '—'} → {exp_text}"[:200], "inline": False},
    ])
    buttons = [
        {"type": 2, "style": 2, "label": "Xác minh key", "custom_id": f"uverify:{uk_canon}", "emoji": {"name": "🔐"}},
        {"type": 2, "style": 4, "label": "Thu hồi key", "custom_id": f"urevoke:{uk_canon}", "emoji": {"name": "⛔"}},
        {"type": 2, "style": 4, "label": "Xóa key (Admin)", "custom_id": f"udelkey:{uk_canon}", "emoji": {"name": "🗑️"}},
        {"type": 2, "style": 1, "label": "Khóa tài khoản", "custom_id": f"ulock:{uk_canon}", "emoji": {"name": "🔒"}},
        {"type": 2, "style": 3, "label": "Mở khóa", "custom_id": f"uunlock:{uk_canon}", "emoji": {"name": "🔓"}},
    ]
    grant_row = [
        {
            "type": 3,
            "custom_id": f"ugrant:{uk_canon}",
            "placeholder": "Cấp key cho tài khoản đăng nhập này…",
            "min_values": 1,
            "max_values": 1,
            "options": [
                {"label": "Cấp 1 giờ", "value": "1", "emoji": {"name": "⏱️"}},
                {"label": "Cấp 24 giờ", "value": "24", "emoji": {"name": "🌤️"}},
                {"label": "Cấp 7 ngày", "value": "168", "emoji": {"name": "📅"}},
                {"label": "Cấp 30 ngày", "value": "720", "emoji": {"name": "🗓️"}},
                {"label": "Cấp vĩnh viễn [VIP]", "value": "0", "emoji": {"name": "♾️"}},
            ],
        }
    ]
    return {
        "embeds": [
            {
                "title": f"{titles.get(event, 'ℹ️ Tài khoản')} — {uname_key}",
                "description": "Thông báo **tài khoản đăng nhập** (không phải ô làm bài).",
                "color": 0x16A34A if event in ("register", "grant", "activate") else 0x3158C8,
                "fields": fields,
                "footer": {"text": f"OnLuyen · Tài khoản đăng nhập · {time.strftime('%H:%M:%S %d/%m/%Y')}"},
            }
        ],
        "components": [{"type": 1, "components": buttons}, {"type": 1, "components": grant_row}],
    }


class DiscordActionExecutor:
    """Executes Discord slash, prefix, and button actions against Registry, Supervisor, Auth, and Config."""

    def __init__(
        self,
        registry: Any,
        supervisor: Any,
        auth_service: Any,
        client: DiscordRestClient,
        messenger: ChannelMessenger,
        state_store: DiscordStateStore,
        sync_worker: DiscordSyncWorker,
        command_queue: DiscordCommandQueue,
        command_count: int = 55,
    ) -> None:
        self.registry = registry
        self.supervisor = supervisor
        self.auth_service = auth_service
        self.client = client
        self.config = client.config
        self.messenger = messenger
        self.state_store = state_store
        self.sync_worker = sync_worker
        self.command_queue = command_queue
        self.command_count = command_count

    def _slot_payload(self, account: Any) -> dict[str, Any]:
        creds = self.config.get("account_credentials") or {}
        item = creds.get(str(getattr(account, "number", ""))) or {}
        return {
            "username": str(item.get("username") or ""),
            "password": str(item.get("password") or ""),
            "display_name": clean(str(getattr(account, "display_name", "") or "")),
            "ai_mode": self.config.get("ai_mode") or "web",
            "provider": self.config.get("provider") or "gemini",
            "submit_mode": self.config.get("submit_mode") or "manual",
        }

    def upsert_tool_account_message(self, uname_key: str, event: str = "", password: str = "") -> bool:
        if not self.client.token():
            return False
        key_ch = resolve_discord_channel("key", self.config)
        login_ch = resolve_discord_channel("dangnhap", self.config)
        if not (key_ch or login_ch):
            return False
        payload = build_tool_account_payload(self.auth_service, uname_key, event=event, password=password)
        if not payload:
            return False
        snap = self.auth_service.user_snapshot(uname_key)
        uk_canon = str((snap or {}).get("user", {}).get("username") or uname_key).strip().casefold()
        email_val = str((snap or {}).get("user", {}).get("email") or "").strip()
        match_terms = tuple(t for t in (f"`{uk_canon}`", f"— {uk_canon}", f"`{email_val}`" if email_val else "") if t)
        cat = "key" if key_ch else "dangnhap"
        if event == "request":
            mention = str(self.config.get("discord_admin_mention") or "@rukya_ria").strip() or "@rukya_ria"
            payload.setdefault("content", f"📩 {mention} **`{uk_canon}`** vừa gửi yêu cầu cấp key — chọn thao tác bên dưới:")
        ok, _, new_id = self.messenger.upsert_category_message(
            cat,
            f"uacct:{uk_canon}",
            payload,
            match_terms=match_terms,
            category_markers=("tài khoản đăng nhập",),
            dedupe=True,
            repost_bottom=(event == "request"),
        )
        if ok and new_id:
            st = self.state_store.load()
            st.setdefault("user_messages", {})[uk_canon] = new_id
            self.state_store.save(st)
        return ok

    def record_request(self, req_type: str, account: Any, requested_by: str, source: str = "web", note: str = "") -> dict[str, Any]:
        dname = clean(account.display_name or "") or f"Tài khoản {account.number}"
        gmail = clean(account.username or "") or clean(((self.config.get("account_credentials") or {}).get(str(account.number)) or {}).get("username", ""))
        entry = {
            "id": secrets.token_hex(6),
            "type": req_type,
            "account_id": account.number,
            "account_name": dname,
            "gmail": gmail or "Chưa nhập Gmail",
            "requested_by": clean(str(requested_by or "Ẩn danh"))[:80],
            "source": source,
            "status": "pending",
            "created_at": time.strftime("%H:%M:%S %d/%m/%Y"),
            "confirmed_by": "",
            "confirmed_at": "",
            "note": clean(str(note or ""))[:240],
        }
        st = self.state_store.load()
        st["requests"].insert(0, entry)
        del st["requests"][150:]
        self.state_store.save(st)
        return entry

    def handle_ping_submit(self, account_id: int, pinged_by: str = "Discord", source: str = "discord") -> tuple[bool, str, dict[str, Any] | None]:
        acc = self.registry.get(account_id)
        if acc is None:
            return False, f"Không tìm thấy tài khoản #{account_id}.", None
        who = clean(str(pinged_by or "Discord"))[:80]
        when = time.strftime("%H:%M:%S %d/%m/%Y")
        with acc.lock:
            acc.discord_pinged_by = f"{who} ({source})"
            acc.discord_pinged_at = when
        acc.add_log(f"[DISCORD] {who} đã ping yêu cầu nộp bài ({source}).")
        entry = self.record_request("finished_submit", acc, who, source=source, note="Yêu cầu nộp bài")
        mention = str(self.config.get("discord_admin_mention") or "@rukya_ria").strip() or "@rukya_ria"
        dname = clean(acc.display_name or "") or f"Tài khoản {acc.number}"
        ping_msg = f"🔔 {mention} Tài khoản **{dname}** (`{acc.username or 'Chưa có Gmail'}`) đã xong — ping bởi **{who}**!"
        self.sync_worker.notify(acc, detail=f"Ping nộp bài bởi {who}", content_ping=ping_msg)
        return True, f"Đã ping {mention} cho {dname}!", entry

    def confirm_request(self, request_id: str | None = None, account_id: int | None = None, confirmed_by: str = "@rukya_ria") -> tuple[bool, str, list[dict[str, Any]]]:
        when = time.strftime("%H:%M:%S %d/%m/%Y")
        target_acc_id = account_id
        updated: list[dict[str, Any]] = []
        st = self.state_store.load()
        for item in st["requests"]:
            if (request_id and item.get("id") == request_id) or (
                account_id is not None and int(item.get("account_id") or 0) == int(account_id) and item.get("status") != "confirmed"
            ):
                item["status"] = "confirmed"
                item["confirmed_by"] = confirmed_by
                item["confirmed_at"] = when
                target_acc_id = item.get("account_id")
                updated.append(dict(item))
        self.state_store.save(st)
        if target_acc_id is not None:
            acc = self.registry.get(int(target_acc_id))
            if acc is not None:
                with acc.lock:
                    acc.discord_confirmed = True
                    acc.discord_confirmed_by = confirmed_by
                    acc.discord_confirmed_at = when
                acc.add_log(f"[DISCORD] Đã xác nhận yêu cầu bởi {confirmed_by}.")
                self.sync_worker.notify(acc, detail=f"Đã xác nhận bởi {confirmed_by} lúc {when}")
        return True, "Đã xác nhận!", updated

    def handle_lambai(self, command_text: str, requested_by: str = "Discord", source: str = "discord") -> tuple[bool, str, list[dict[str, Any]]]:
        raw = clean(str(command_text or ""))
        m = re.match(r"^!lambai\b[\s+:]*(.+)$", raw, re.I)
        query = clean(m.group(1)) if m else clean(raw)
        if not query:
            return False, "Hãy nhập tên tài khoản sau `!lambai` (ví dụ: `!lambai minh`).", []
        matches = match_accounts_by_short_name(query, self.registry, config=self.config)
        if not matches:
            return False, f'Không tìm thấy tài khoản nào khớp với "{query}".', []
        mention = str(self.config.get("discord_admin_mention") or "@rukya_ria").strip() or "@rukya_ria"
        entries: list[dict[str, Any]] = []
        for acc in matches:
            entries.append(self.record_request("do_homework", acc, requested_by, source=source, note=f"Lệnh: !lambai {query}"))
            acc.add_log(f'[DISCORD] Nhận yêu cầu !lambai "{query}" từ {requested_by}.')
            dname = clean(acc.display_name or "") or f"TK {acc.number}"
            ping_msg = f"📝 {mention} Có yêu cầu **làm bài** (`!lambai {query}`) cho **{dname}** từ **{requested_by}**!"
            self.sync_worker.notify(acc, content_ping=ping_msg)
        names_text = ", ".join(f"{clean(a.display_name or '') or ('TK ' + str(a.number))} (#{a.number})" for a in matches)
        return True, "Đã gửi yêu cầu làm bài cho: " + names_text, entries

    def execute_action(self, action: str, payload: dict[str, Any] | None = None, by: str = "Discord", source: str = "discord") -> tuple[bool, str]:
        p = dict(payload or {})
        simple = self._exec_info_or_channel(action, p, by, source)
        if simple is not None:
            return simple
        acc_res = self._exec_account_action(action, p)
        if acc_res is not None:
            return acc_res
        usr_res = self._exec_user_or_key_action(action, p, by)
        if usr_res is not None:
            return usr_res
        return False, f"Lệnh không được hỗ trợ: {action}"

    def _exec_info_or_channel(self, action: str, p: dict[str, Any], by: str, source: str) -> tuple[bool, str] | None:
        if action == "invalid":
            return False, str(p.get("text") or "Lệnh không hợp lệ.")
        if action == "status":
            return True, self._status_text()
        if action == "ping":
            return True, f"🏓 Pong! Tool đang chạy · {time.strftime('%H:%M:%S %d/%m/%Y')}"
        if action == "help":
            return True, "Dùng `/tro_giup` để xem danh sách lệnh Tiếng Việt."
        if action == "lambai":
            ok, msg, _ = self.handle_lambai("!lambai " + str(p.get("query") or ""), requested_by=by, source=source)
            return ok, msg
        if action == "backup":
            return self._send_excel_snapshot()
        if action == "invite":
            url = bot_invite_url(self.client.token())
            return bool(url), url or "Không tạo được link mời bot."
        if action == "accounts":
            return True, self._accounts_text()
        if action == "workers":
            return True, self._workers_text()
        if action == "users":
            return True, self._users_text()
        if action == "keys":
            return True, self._keys_text()
        if action == "key_requests":
            return True, self._key_requests_text()
        if action == "settings":
            return True, self._settings_text()
        if action == "logs_system":
            return True, self._system_log_text(p.get("lines", 20))
        if action == "bot_info":
            return True, self._bot_info_text()
        if action == "stats":
            aid = p.get("account_id")
            if p.get("username") and aid is None:
                return False, f'Không tìm thấy tài khoản "{p.get("username")}".'
            return True, format_stats_for_discord(self.registry, int(aid) if aid is not None else None)
        if action == "discord_test":
            return self._send_test_message()
        if action == "set_channel":
            return self._set_channel(p)
        if action == "list_channels":
            return True, self._list_channels_text()
        if action == "auto_map_channels":
            ok_m, msg_m, _ = auto_map_guild_channels(self.client, force=bool(p.get("force", True)))
            return ok_m, msg_m
        if action == "standardize":
            return self._standardize(p)
        if action == "add_account":
            na = self.registry.add_account()
            return bool(na), f"Đã thêm tài khoản #{na.number}."
        if action in ("start_all", "stop_all", "restart_all", "submit_all", "end_all"):
            return self._bulk_accounts(action)
        return None

    def _exec_account_action(self, action: str, p: dict[str, Any]) -> tuple[bool, str] | None:
        slot_actions = {
            "start", "stop", "restart", "submit", "end", "logs", "qa",
            "clear_log", "clear_history", "delete_account", "set_name", "set_credentials", "hold", "resume",
        }
        if action not in slot_actions:
            return None
        try:
            acc = self.registry.get(int(p.get("account_id")))
        except (TypeError, ValueError):
            acc = None
        if acc is None:
            return False, f"Không tìm thấy tài khoản #{p.get('account_id')}."
        if action == "start":
            return self.supervisor.start_account(acc, self._slot_payload(acc))
        if action == "stop":
            ok = self.supervisor.stop_account(acc)
            return ok, f"Đã dừng #{acc.number}." if ok else f"Không dừng được #{acc.number}."
        if action == "restart":
            if not self.supervisor.stop_account(acc, close_browser=False):
                return False, "Worker đang dừng; thử lại sau."
            return self.supervisor.start_account(acc, self._slot_payload(acc))
        if action == "submit":
            ok, reason = submit_now(acc, notify_discord=self.sync_worker.notify, paths=self.config.paths)
            return ok, f"Đã xác minh nộp bài #{acc.number}." if ok else f"Nộp bài chưa xác minh ({reason})."
        if action == "end":
            ok, reason = end_account_for_submit(acc, notify_discord=self.sync_worker.notify, paths=self.config.paths)
            return ok, f"Đã mở KẾT THÚC cho #{acc.number}." if ok else f"Không mở được KẾT THÚC ({reason})."
        if action == "qa":
            return True, format_qa_for_discord(acc)
        if action == "logs":
            count = max(5, min(50, int(p.get("lines") or 15)))
            items = list(acc.logs)[-count:]
            txt = "\n".join(f"[{x.get('time', '')}] {x.get('message', '')}" for x in items) if items else "Chưa có log."
            return True, f"📜 **Log #{acc.number}**\n```\n{txt[-1700:]}\n```"
        if action == "clear_log":
            acc.clear_logs()
            return True, f"Đã xóa log hiển thị của #{acc.number}."
        if action == "clear_history":
            from onluyen.core.account_worker import clear_question_history_file
            clear_question_history_file(account_id=acc.number, registry=self.registry, paths=self.config.paths)
            return True, f"Đã xóa lịch sử câu hỏi của #{acc.number}."
        if action == "delete_account":
            deleted = self.registry.delete_accounts([acc.number])
            return bool(deleted), f"Đã xóa ô tài khoản #{acc.number}." if deleted else f"Không xóa được #{acc.number}."
        if action == "set_name":
            new_name = clean(str(p.get("name") or ""))[:80]
            if not new_name:
                return False, "Thiếu tên hiển thị mới."
            names = dict(self.config.get("account_names") or {})
            names[str(acc.number)] = new_name
            self.config.update({"account_names": names})
            with acc.lock:
                acc.display_name = new_name
            return True, f"Đã đổi tên #{acc.number} thành **{new_name}**."
        if action == "set_credentials":
            login, pwd = clean(str(p.get("login") or "")), str(p.get("password") or "")
            if not login or not pwd:
                return False, "Thiếu tên đăng nhập hoặc mật khẩu mới."
            creds = dict(self.config.get("account_credentials") or {})
            creds[str(acc.number)] = {"username": login, "password": pwd}
            self.config.update({"account_credentials": creds, "account_credentials_initialized": True})
            with acc.lock:
                acc.username = login
            return True, f"Đã cập nhật tài khoản đăng nhập cho #{acc.number}."
        if action == "hold":
            secs = max(1, min(86400, int(p.get("seconds") or 60)))
            acc.hold_until = time.time() + secs
            return True, f"⏸️ Đã đặt tạm treo #{acc.number} trong {secs}s."
        if action == "resume":
            acc.hold_until = 0.0
            return True, f"▶️ Đã bỏ treo #{acc.number}."
        return None

    def _exec_user_or_key_action(self, action: str, p: dict[str, Any], by: str) -> tuple[bool, str] | None:
        if action in ("user_verify", "verify_key"):
            uname = clean(str(p.get("username") or ""))
            snap = self.auth_service.user_snapshot(uname)
            if not snap:
                return False, f"Không tìm thấy tài khoản Tool `{uname}`."
            st = snap["status"]
            return True, f"🔐 `{uname}` — {'Hoạt động' if st.get('active') else 'Hết hạn/Chưa kích hoạt'} · {st.get('expires_at_str') or 'VIP'}"
        if action in ("user_grant", "grant_key", "grant_vip"):
            uname = clean(str(p.get("username") or ""))
            hours = 0.0 if action == "grant_vip" else float(p.get("hours", 24))
            ok, msg, _ = self.auth_service.admin_grant_user_key(uname, hours=hours, granted_by=by)
            if ok:
                self.upsert_tool_account_message(uname, "grant")
            return ok, msg
        if action in ("user_revoke", "revoke_key"):
            uname = clean(str(p.get("username") or ""))
            ok, msg, _ = self.auth_service.admin_revoke_license(target=uname, reason=f"Discord ({by}) thu hồi")
            if ok:
                self.upsert_tool_account_message(uname, "revoke")
            return ok, msg
        if action == "user_delete_key":
            uname = clean(str(p.get("username") or ""))
            ok, msg, _ = self.auth_service.admin_delete_license(target=uname, reason=str(p.get("reason") or ""), deleted_by=by)
            if ok:
                self.upsert_tool_account_message(uname, "delete_key")
            return ok, msg
        if action in ("user_renew", "renew"):
            ok, msg, _ = self.auth_service.admin_renew_license(clean(str(p.get("username") or "")), float(p.get("hours", 24)))
            return ok, msg
        if action in ("user_lock", "user_unlock"):
            ok, msg = self.auth_service.admin_set_user_status(clean(str(p.get("username") or "")), "locked" if action == "user_lock" else "active")
            return ok, msg
        if action == "user_add":
            ok, msg, user_rec = self.auth_service.register_user(str(p.get("username") or ""), str(p.get("password") or ""), require_key=False)
            if ok and user_rec:
                uname_val = user_rec.get("username_key") or user_rec.get("username") or clean(str(p.get("username") or ""))
                self.upsert_tool_account_message(str(uname_val), "register", password=str(p.get("password") or ""))
            return ok, msg
        if action == "user_delete":
            return self.auth_service.admin_delete_user(clean(str(p.get("username") or "")))
        if action == "user_reset_password":
            ok, msg = self.auth_service.admin_reset_password(clean(str(p.get("username") or "")), str(p.get("password") or ""))
            if ok:
                self.upsert_tool_account_message(clean(str(p.get("username") or "")), "reset", password=str(p.get("password") or ""))
            return ok, msg
        if action == "approve_device":
            ok, msg, _ = self.auth_service.approve_device_change(req_id=clean(str(p.get("request_id") or "")) or None, username=clean(str(p.get("username") or "")), approved_by=by)
            return ok, msg
        return None

    def apply_queued(self, entry: dict[str, Any]) -> tuple[bool, str]:
        try:
            ok, msg = self.execute_action(
                str(entry.get("action") or ""),
                entry.get("payload"),
                by=str(entry.get("by") or "Discord"),
                source=str(entry.get("source") or "discord"),
            )
        except Exception as exc:
            ok, msg = False, f"{type(exc).__name__}: {str(exc)[:240]}"
        self.command_queue.mark(str(entry.get("id") or ""), ok, msg)
        return ok, msg

    def _bulk_accounts(self, action: str) -> tuple[bool, str]:
        accounts = self.registry.list_accounts()
        ok_count = 0
        for acc in accounts:
            try:
                if action == "start_all":
                    ok, _ = self.supervisor.start_account(acc, self._slot_payload(acc))
                elif action == "stop_all":
                    ok = self.supervisor.stop_account(acc)
                elif action == "restart_all":
                    ok = self.supervisor.stop_account(acc, close_browser=False) and self.supervisor.start_account(acc, self._slot_payload(acc))[0]
                elif action == "submit_all":
                    ok, _ = submit_account(acc, notify_discord=self.sync_worker.notify, paths=self.config.paths)
                else:
                    ok, _ = end_account_for_submit(acc, notify_discord=self.sync_worker.notify, paths=self.config.paths)
            except Exception:
                ok = False
            ok_count += 1 if ok else 0
        labels = {"start_all": "bắt đầu", "stop_all": "dừng", "restart_all": "khởi động lại", "submit_all": "nộp bài", "end_all": "mở KẾT THÚC"}
        return ok_count > 0, f"Đã {labels[action]} {ok_count}/{len(accounts)} tài khoản."

    def _send_excel_snapshot(self) -> tuple[bool, str]:
        tok = self.client.token()
        cid = resolve_discord_channel("danhsach", self.config)
        if not tok or not cid:
            return False, "Chưa cấu hình kênh danh sách (`/dat_kenh muc:danhsach`)."
        from onluyen.discord.snapshot import DEFAULT_QUIZPEEK_USERPASS_CHANNEL_ID, merge_quizpeek_users_for_export

        auth = merge_quizpeek_users_for_export(self.auth_service.load_auth(), self.auth_service)
        xlsx = build_accounts_snapshot_xlsx(auth, self.registry.list_accounts(), config=self.config)
        fname = f"OnLuyen_QuizPeek_danh_sach_{time.strftime('%Y%m%d_%H%M%S')}.xlsx"
        payload = {"content": f"📊 File Excel chung **OnLuyen + QuizPeek tool** (TK/MK/Key) — {time.strftime('%H:%M:%S %d/%m/%Y')}"}
        status, _ = self.client.upload_file(cid, payload, fname, xlsx, bot_token=tok)
        qp_cid = str(self.config.get("discord_quizpeek_userpass_channel_id") or DEFAULT_QUIZPEEK_USERPASS_CHANNEL_ID).strip()
        if qp_cid and qp_cid != cid:
            try:
                self.client.upload_file(qp_cid, payload, fname, xlsx, bot_token=tok)
            except Exception:
                pass
        ok = 200 <= int(status) < 300
        return ok, "📊 Đã xuất và gửi file Excel chung (.xlsx) tới #user-pass & #user-pass-qp." if ok else f"Upload HTTP {status}"

    def _send_test_message(self) -> tuple[bool, str]:
        tok = self.client.token()
        if not tok:
            return False, "Chưa cấu hình Discord Bot Token. Hãy dán token mới vào Cài đặt → Discord Bot Token."
        try:
            me = self.client.request("GET", "/users/@me", None, tok, timeout=10.0) or {}
        except NetError as exc:
            if exc.status == 401:
                return False, (
                    "Token Bot Discord không hợp lệ hoặc đã bị thu hồi (HTTP 401). "
                    "Vào Discord Developer Portal → Bot → Reset Token, rồi dán token mới vào Cài đặt → Discord Bot Token và bấm Lưu."
                )
            return False, f"Không xác thực được Bot với Discord (HTTP {exc.status}): {exc}"
        except OSError as exc:
            return False, f"Lỗi mạng khi kết nối Discord API ({type(exc).__name__}): {exc}"
        bot_name = str(me.get("username") or "bot")
        guilds = self.client.guild_ids(tok, force_refresh=True)
        if not guilds:
            err = getattr(self.client, "last_guilds_error", "")
            if err:
                return False, f"Bot @{bot_name} xác thực OK nhưng lỗi đọc danh sách server: {err}"
            from onluyen.discord.channels import bot_invite_url

            inv = bot_invite_url(tok)
            hint = f" Mời Bot vào server: {inv}" if inv else ""
            return False, f"Bot @{bot_name} đăng nhập OK nhưng chưa tham gia server Discord nào.{hint}"
        ch = resolve_discord_channel("tiendo", self.config)
        if not ch:
            return True, f"Bot @{bot_name} đã xác thực ({len(guilds)} server). Chưa đặt kênh thông báo — hãy bấm \"Tự ghép kênh server\"."
        accounts = self.registry.list_accounts()
        if accounts:
            ok, info = self.sync_worker.push_account(accounts[0], event="test", detail="Kiểm tra kết nối Bot & cập nhật 1 tin nhắn.")
            return ok, (
                f"Bot @{bot_name} hoạt động tốt! Đã gửi/cập nhật tin thử vào kênh `{ch}` ({info})."
                if ok
                else f"Bot @{bot_name} xác thực OK nhưng lỗi gửi vào kênh `{ch}`: {info}"
            )
        return True, f"Bot @{bot_name} sẵn sàng ({len(guilds)} server) tại kênh `{ch}`."

    def _set_channel(self, p: dict[str, Any]) -> tuple[bool, str]:
        cat_raw = str(p.get("category") or "").strip()
        cat = normalize_discord_category(cat_raw)
        if not cat:
            opts = ", ".join(f"`{k}`" for k in CHANNEL_CATEGORIES) + ", `all`"
            return False, f"Mục `{cat_raw or '—'}` chưa đúng. Các mục: {opts}."
        cid = clean(str(p.get("target_channel") or p.get("channel_id") or "")).strip("<#> ")
        if not re.fullmatch(r"\d{15,25}", cid):
            return False, f"Channel ID `{cid}` không hợp lệ."
        channels = dict(self.config.get("discord_channels") or {})
        if cat == "all":
            for k in CHANNEL_CATEGORIES:
                channels[k] = cid
            self.config.update({"discord_channels": channels, "discord_channel_id": cid})
            return True, f"Đã đặt tất cả mục về <#{cid}> (`{cid}`)."
        channels[cat] = cid
        changes: dict[str, Any] = {"discord_channels": channels}
        if not self.config.get("discord_channel_id"):
            changes["discord_channel_id"] = cid
        self.config.update(changes)
        return True, f"Đã đặt mục **{CHANNEL_CATEGORIES.get(cat, cat)}** (`{cat}`) → <#{cid}> (`{cid}`)."

    def _standardize(self, p: dict[str, Any]) -> tuple[bool, str]:
        cat_raw = clean(str(p.get("category") or ""))
        if re.fullmatch(r"\d{15,25}", cat_raw):
            return self.messenger.standardize_channel(channel_id=cat_raw)
        if cat_raw:
            cat = normalize_discord_category(cat_raw)
            if not cat:
                return False, f"Không nhận diện được mục `{cat_raw}`."
            return self.messenger.standardize_channel(category=cat)
        return self.messenger.standardize_channel(channel_id=str(p.get("channel_id") or ""))

    def _list_channels_text(self) -> str:
        channels = self.config.get("discord_channels") or {}
        prim = primary_bot_channel_id(self.config)
        lines = ["📡 **Danh sách Kênh thông báo Bot Discord**", f"• Kênh mặc định: {'<#' + prim + '>' if prim else '`Chưa đặt`'}"]
        for ck, desc in CHANNEL_CATEGORIES.items():
            cid = str(channels.get(ck) or "").strip()
            lines.append(f"• **`{ck}`** ({desc}): {'<#' + cid + '>' if cid else '_mặc định_'}")
        return "\n".join(lines)

    def _status_text(self) -> str:
        accs = self.registry.list_accounts()
        users = (self.auth_service.load_auth().get("users") or {})
        if not accs:
            return f"Chưa có ô làm bài. Tài khoản đăng nhập: {len(users)}."
        lines = [f"📊 **Trạng thái tool** — {time.strftime('%H:%M:%S %d/%m/%Y')}", f"• Tài khoản đăng nhập: **{len(users)}** · Ô làm bài: **{len(accs)}**"]
        for acc in accs:
            with acc.lock:
                st, name, done, total = acc.state, clean(acc.display_name or "") or f"TK #{acc.number}", acc.completed_questions, acc.total_questions
                sc = compute_account_score(acc.question_history, total_questions=total)
            sc_p = f" · 🎯 {sc['score_10']:.2f}/10 ({sc['breakdown_text']})" if sc.get("score_10") is not None else ""
            lines.append(f"• **{name}** (#{acc.number}): `{st}` · {done}/{total or '?'} câu{sc_p}")
        return "\n".join(lines)[:1900]

    def _accounts_text(self) -> str:
        accs = self.registry.list_accounts()
        if not accs:
            return "Chưa có ô làm bài nào."
        lines = [f"📋 **Ô làm bài ({len(accs)})**"]
        for acc in accs:
            with acc.lock:
                lines.append(f"• **{clean(acc.display_name or '') or f'TK #{acc.number}'[:40]}** (#{acc.number}) `{clean(acc.username or '') or 'chưa nhập'}` — `{acc.state}` · {acc.completed_questions}/{acc.total_questions or '?'} câu")
        return "\n".join(lines)[:1900]

    def _workers_text(self) -> str:
        lines = ["⚙️ **Worker đang chạy**"]
        running = [f"• #{a.number} — `{a.state}`" for a in self.registry.list_accounts() if a.worker and a.worker.is_alive()]
        return "\n".join(lines + (running or ["Không có worker nào đang chạy."]))[:1900]

    def _users_text(self) -> str:
        users = (self.auth_service.load_auth().get("users") or {})
        lines = [f"👥 **Tài khoản đăng nhập ({len(users)})**"]
        for k, u in list(users.items())[:30]:
            lic = u.get("license") or {}
            st = "revoked" if lic.get("revoked") else ("active" if lic.get("bound_device_id") or lic.get("pending_activation") else "no-key")
            lines.append(f"• `{u.get('username') or k}` — {st} · key={str(lic.get('key') or '—')[:36]}")
        return "\n".join(lines)[:1900]

    def _keys_text(self) -> str:
        data = self.auth_service.load_auth()
        issued, used = data.get("issued_keys") or {}, data.get("used_keys") or {}
        return f"🗝️ **Kho key**\n• Đã cấp: {len(issued)} · Đã dùng: {len(used)}"

    def _key_requests_text(self) -> str:
        reqs = [r for r in (self.auth_service.load_auth().get("key_requests") or []) if isinstance(r, dict)][:10]
        if not reqs:
            return "Không có yêu cầu cấp key nào."
        return "\n".join(["📨 **Yêu cầu key gần đây**"] + [f"• `{r.get('username') or '?'}` — {r.get('status') or '?'}" for r in reqs])[:1900]

    def _settings_text(self) -> str:
        return (
            f"⚙️ **Cấu hình hiện tại**\n• AI: `{self.config.get('ai_mode') or 'web'}` / `{self.config.get('provider') or 'gemini'}`\n"
            f"• Nộp bài: `{self.config.get('submit_mode') or 'manual'}` · Kênh bot: `{primary_bot_channel_id(self.config) or '—'}`"
        )

    def _system_log_text(self, lines_cnt: Any = 20) -> str:
        try:
            text = Path(self.config.paths.system_log_file).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return "Chưa có log hệ thống."
        n = max(5, min(50, int(lines_cnt or 20)))
        tail = [ln for ln in text.splitlines() if ln.strip()][-n:]
        return f"📜 **Log hệ thống**\n```\n{chr(10).join(tail)[-1700:]}\n```"

    def _bot_info_text(self) -> str:
        tok = self.client.token()
        return (
            f"🤖 **Bot** `onluyen bot`\n• ID: `{bot_user_id_from_token(tok) or '?'}` · Server: {len(self.client.guild_ids(tok))}\n"
            f"• MESSAGE CONTENT: {'bật' if self.client.message_content_enabled(tok) else 'tắt'} · Lệnh: {self.command_count}"
        )


def defer_interaction(client: DiscordRestClient, interaction: dict[str, Any]) -> bool:
    try:
        client.request("POST", f"/interactions/{interaction['id']}/{interaction['token']}/callback", {"type": 5, "data": {"flags": 64}})
        return True
    except Exception:
        return False


def followup_interaction(client: DiscordRestClient, interaction: dict[str, Any], content: str) -> bool:
    app_id = str(interaction.get("application_id") or "")
    if not app_id:
        return False
    try:
        client.request("PATCH", f"/webhooks/{app_id}/{interaction['token']}/messages/@original", {"content": str(content)[:1950]})
        return True
    except Exception:
        return False


def reply_interaction(client: DiscordRestClient, interaction: dict[str, Any], payload: dict[str, Any]) -> bool:
    try:
        client.request("POST", f"/interactions/{interaction['id']}/{interaction['token']}/callback", {"type": 4, "data": dict(payload, flags=64)})
        return True
    except Exception:
        return False


def run_queued_interaction(executor: DiscordActionExecutor, interaction: dict[str, Any], action: str, payload: dict[str, Any], by_tag: str) -> None:
    entry, created = executor.command_queue.enqueue(
        action, payload, by=by_tag, source="discord-button", dedupe_key=f"interaction:{interaction.get('id')}"
    )
    if not created:
        followup_interaction(executor.client, interaction, "ℹ️ Thao tác này đã được xử lý trước đó.")
        return
    ok, msg = executor.apply_queued(entry)
    followup_interaction(executor.client, interaction, ("✅ " if ok else "❌ ") + msg)


def identity_is_admin(event: dict[str, Any], client: DiscordRestClient) -> bool:
    if not isinstance(event, dict) or event.get("guild_id") in (None, ""):
        return False
    member = event.get("member") or {}
    user = member.get("user") or event.get("user") or {}
    uid = str(user.get("id") or "")
    cfg_users = {p.strip() for p in str(client.config.get("discord_admin_user_ids") or "").split(",") if p.strip()}
    cfg_roles = {p.strip() for p in str(client.config.get("discord_admin_role_ids") or "").split(",") if p.strip()}
    if uid and uid in cfg_users:
        return True
    try:
        if int(member.get("permissions") or 0) & (1 << 3):
            return True
    except (TypeError, ValueError):
        pass
    meta = client.guild_meta(str(event.get("guild_id") or ""))
    if uid and meta.get("owner_id") and uid == meta["owner_id"]:
        return True
    roles = {str(r) for r in (member.get("roles") or [])}
    return bool(roles & (cfg_roles | set(meta.get("admin_roles") or [])))
