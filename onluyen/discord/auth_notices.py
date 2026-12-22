"""Discord notifications for tool registration, login, logout, licenses, key requests, and device transfers."""

from __future__ import annotations

import threading
import time
import urllib.parse
from typing import Any

from onluyen.ai.filters import clean
from onluyen.config import DISCORD_SUPPORT_INVITE_URL
from onluyen.utils.logging_setup import log_event

from .channels import (
    ChannelMessenger,
    auto_map_guild_channels,
    is_discord_disabled,
    resolve_discord_channel,
)


def _fmt_duration_vi(seconds: object) -> str:
    try:
        s = max(0, int(float(seconds or 0)))
    except (TypeError, ValueError):
        s = 0
    d, rem = divmod(s, 86400)
    h, rem = divmod(rem, 3600)
    m, sec = divmod(rem, 60)
    if d > 0:
        return f"{d} ngày {h:02d}:{m:02d}:{sec:02d}"
    return f"{h:02d}:{m:02d}:{sec:02d}"


def _is_public_http_url(url: str) -> bool:
    u = str(url or "").strip().lower()
    if not u.startswith(("http://", "https://")):
        return False
    return not any(host in u for host in ("://127.0.0.1", "://localhost", "://0.0.0.0"))


def _mask_recovery(password: str, mask_enabled: bool) -> str:
    pw = str(password or "")[:120]
    if not mask_enabled or len(pw) <= 2:
        return pw
    if len(pw) <= 4:
        return pw[0] + "*" * (len(pw) - 1)
    return pw[:2] + "*" * min(8, len(pw) - 3) + pw[-1]


def _device_block(dev: dict[str, Any], compact: bool = False) -> str:
    hostname = str(dev.get("hostname") or "?")
    local_ip = str(dev.get("local_ip") or "?")
    did = str(dev.get("device_id") or "?")
    if compact:
        return f"```{hostname}\nIP: {local_ip} | ID: {did}```"[:1000]
    os_name = str(dev.get("os") or "?")[:80]
    win_user = str(dev.get("win_user") or "?")
    return f"```{hostname}\nOS: {os_name}\nUser: {win_user} | IP: {local_ip}\nID: {did}```"[:1000]


class DiscordAuthNotifier:
    """Dispatches deduplicated 1-message-per-item Discord category notices for AuthService events."""

    def __init__(self, messenger: ChannelMessenger, key_menu_callback: Any = None) -> None:
        self.messenger = messenger
        self._key_menu_callback = key_menu_callback
        self._lock = threading.Lock()
        self._threads: set[threading.Thread] = set()
        self._auto_map_last_at = 0.0

    def set_key_menu_callback(self, callback: Any) -> None:
        self._key_menu_callback = callback

    def notify(self, event_type: str, data: dict[str, Any]) -> None:
        """Schedule a non-blocking notification dispatch for an auth or license lifecycle event."""
        if is_discord_disabled():
            return
        cfg = self.messenger.client.config
        if not cfg.get("discord_notify_enabled", True):
            return
        if not self.messenger.client.token():
            return

        payload_copy = dict(data or {})

        def _worker() -> None:
            try:
                self._dispatch(event_type, payload_copy)
            except Exception as exc:
                log_event("DISCORD", f"Auth notice dispatch error ({event_type})", error=exc, paths=cfg.paths)
            finally:
                with self._lock:
                    self._threads.discard(threading.current_thread())

        t = threading.Thread(target=_worker, name=f"discord-auth-{event_type}", daemon=True)
        with self._lock:
            self._threads.add(t)
        t.start()

    def flush(self, timeout: float = 3.0) -> None:
        """Wait for pending background notification threads (primarily for deterministic tests)."""
        deadline = time.monotonic() + max(0.1, float(timeout))
        while True:
            with self._lock:
                pending = [t for t in self._threads if t.is_alive() and t is not threading.current_thread()]
            if not pending or time.monotonic() >= deadline:
                break
            pending[0].join(timeout=max(0.05, deadline - time.monotonic()))

    def _ensure_channel_ready(self, category: str) -> None:
        cfg = self.messenger.client.config
        if resolve_discord_channel(category, cfg):
            return
        now = time.time()
        with self._lock:
            if now - self._auto_map_last_at < 30.0:
                return
            self._auto_map_last_at = now
        tok = self.messenger.client.token()
        if tok:
            ok, msg, _ = auto_map_guild_channels(self.messenger.client, tok, force=False)
            if not ok:
                log_event("DISCORD", f"Auto-map channels skipped for {category}: {msg}", paths=cfg.paths)

    def _dispatch(self, event_type: str, data: dict[str, Any]) -> None:
        if event_type == "registration":
            self._send_registration(data)
        elif event_type == "login":
            self._send_login(data)
        elif event_type == "logout":
            self._send_logout(data)
        elif event_type == "license":
            self._send_license(data)
        elif event_type == "key_request":
            self._send_key_request(data)
        elif event_type == "device_change":
            self._send_device_change(data)

    def _send_registration(self, data: dict[str, Any]) -> None:
        uname = str(data.get("username") or "").strip()
        if not uname:
            return
        cfg = self.messenger.client.config
        pw = _mask_recovery(str(data.get("password") or ""), bool(cfg.get("xlsx_mask_recovery_password", False)))
        dev = dict(data.get("device") or {})
        fields: list[dict[str, Any]] = [
            {"name": "👤 Tên đăng nhập", "value": f"`{uname[:120]}`", "inline": True},
            {"name": "🔑 Mật khẩu", "value": f"`{pw or '—'}`", "inline": True},
            {"name": "🕒 Thời gian đăng ký", "value": time.strftime("%H:%M:%S %d/%m/%Y"), "inline": True},
        ]
        email_s = clean(str(data.get("email") or ""))[:120]
        if email_s:
            fields.append({"name": "📧 Email khôi phục", "value": f"`{email_s}`", "inline": True})
        fields.append({"name": "💻 Thiết bị", "value": _device_block(dev), "inline": False})
        payload = {
            "embeds": [
                {
                    "title": "🆕 Tài khoản mới đăng ký trên Tool",
                    "description": f"Tài khoản **`{uname[:120]}`** vừa đăng ký (lưu khôi phục tài khoản).",
                    "color": 0x3B82F6,
                    "fields": fields,
                    "footer": {"text": "OnLuyen Tool · Khôi phục tài khoản"},
                }
            ]
        }
        self._ensure_channel_ready("dangky")
        self.messenger.upsert_category_message(
            "dangky",
            f"reg:{uname.casefold()}",
            payload,
            match_terms=(f"`{uname}`",),
            category_markers=("tài khoản mới đăng ký", "khôi phục tài khoản"),
            dedupe=True,
        )

    def _send_login(self, data: dict[str, Any]) -> None:
        uname = str(data.get("username") or "").strip()
        if not uname:
            return
        role = str(data.get("role") or "user")
        dev = dict(data.get("device") or {})
        lic = data.get("license")
        lic_txt = "Chưa kích hoạt"
        if isinstance(lic, dict) and lic.get("key"):
            if lic.get("deleted_by_admin"):
                lic_txt = f"Đã bị Admin xóa ({lic.get('delete_reason') or 'Không rõ lý do'})"
            elif lic.get("revoked"):
                lic_txt = f"Đã bị thu hồi ({lic.get('key', '')})"
            elif lic.get("paused"):
                lic_txt = f"Tạm dừng chuyển thiết bị ({_fmt_duration_vi(lic.get('paused_remaining_seconds', 0))})"
            elif lic.get("active"):
                exp_lbl = "Vĩnh viễn" if lic.get("permanent") else str(lic.get("expires_at_str") or "")
                lic_txt = f"Đang hoạt động ({exp_lbl})"
            else:
                lic_txt = f"Hết hạn / Khóa thiết bị ({lic.get('key', '')})"
        payload = {
            "embeds": [
                {
                    "title": "🔓 Đăng nhập vào Tool",
                    "description": f"Tài khoản **`{uname[:120]}`** vừa đăng nhập.",
                    "color": 0x0EA5E9,
                    "fields": [
                        {"name": "👤 Tài khoản", "value": f"`{uname[:120]}`", "inline": True},
                        {"name": "🏷️ Quyền", "value": role.upper(), "inline": True},
                        {"name": "🕒 Thời gian", "value": time.strftime("%H:%M:%S %d/%m/%Y"), "inline": True},
                        {"name": "🔑 Trạng thái khóa", "value": lic_txt[:220], "inline": False},
                        {"name": "💻 Thiết bị", "value": _device_block(dev), "inline": False},
                    ],
                    "footer": {"text": "OnLuyen Tool · Nhật ký đăng nhập (1 tin/TK)"},
                }
            ]
        }
        self._ensure_channel_ready("dangnhap")
        self.messenger.upsert_category_message(
            "dangnhap",
            f"auth:{uname.casefold()}",
            payload,
            match_terms=(f"`{uname}`",),
            category_markers=("đăng nhập vào tool", "đăng xuất khỏi tool", "nhật ký đăng"),
            dedupe=True,
        )

    def _send_logout(self, data: dict[str, Any]) -> None:
        uname = str(data.get("username") or "").strip()
        if not uname:
            return
        dev = dict(data.get("device") or {})
        lic = data.get("license")
        rem_txt = "Không có khóa"
        if isinstance(lic, dict) and lic.get("key"):
            if lic.get("permanent"):
                rem_txt = "Vĩnh viễn"
            elif lic.get("active"):
                rem_txt = _fmt_duration_vi(lic.get("remaining_seconds", 0))
            else:
                rem_txt = "Đã hết hạn"
        payload = {
            "embeds": [
                {
                    "title": "🚪 Đăng xuất khỏi Tool",
                    "description": f"Tài khoản **`{uname[:120]}`** đã đăng xuất.",
                    "color": 0xF97316,
                    "fields": [
                        {"name": "👤 Tài khoản", "value": f"`{uname[:120]}`", "inline": True},
                        {"name": "🕒 Thời gian đăng xuất", "value": time.strftime("%H:%M:%S %d/%m/%Y"), "inline": True},
                        {"name": "⏳ Thời gian khóa còn lại", "value": rem_txt, "inline": True},
                        {"name": "💻 Thiết bị", "value": _device_block(dev, compact=True), "inline": False},
                    ],
                    "footer": {"text": "OnLuyen Tool · Nhật ký đăng xuất (1 tin/TK)"},
                }
            ]
        }
        self._ensure_channel_ready("dangxuat")
        self.messenger.upsert_category_message(
            "dangxuat",
            f"logout:{uname.casefold()}",
            payload,
            match_terms=(f"`{uname}`",),
            category_markers=("đăng xuất khỏi tool", "nhật ký đăng xuất"),
            dedupe=True,
        )

    def _send_license(self, data: dict[str, Any]) -> None:
        uname = str(data.get("username") or "").strip()
        lic = dict(data.get("license") or {})
        dev = dict(data.get("device") or {})
        if not uname:
            return
        ktype = str(lic.get("key_type") or "")
        key_type_label = (
            "👑 Khóa cố định [VIP]"
            if ktype == "vip"
            else ("🎫 Khóa cấp theo yêu cầu" if ktype in ("issued", "signed") else "🔄 Khóa thay đổi liên tục")
        )
        exp_text = "Vĩnh viễn [VIP]" if lic.get("permanent") else str(lic.get("expires_at_str") or "—")
        title = str(data.get("title") or "").strip() or "🔐 Key Đã Kích Hoạt Thành Công"
        color = int(data.get("color") or 0) or (0x8B5CF6 if ktype == "vip" else 0x10B981)
        key_display = str(lic.get("key") or lic.get("deleted_key") or "—")[:120]
        fields: list[dict[str, Any]] = [
            {"name": "👤 Tài khoản", "value": f"`{uname[:120]}`", "inline": True},
            {"name": "🗝️ Mã Key", "value": f"`{key_display}`", "inline": True},
            {"name": "🏷️ Loại Key", "value": key_type_label, "inline": True},
            {"name": "🕒 Thời gian kích hoạt", "value": str(lic.get("activated_at_str") or "—"), "inline": True},
            {"name": "⏳ Thời gian kết thúc", "value": exp_text, "inline": True},
        ]
        if lic.get("delete_reason"):
            fields.append({"name": "🚫 Lý do xóa bởi Admin", "value": str(lic["delete_reason"])[:400], "inline": False})
        fields.append({"name": "💻 Thiết bị gắn", "value": _device_block(dev), "inline": False})
        payload = {
            "embeds": [
                {
                    "title": title,
                    "description": f"Tài khoản **`{uname[:120]}`** · Key: `{key_display[:64]}`",
                    "color": color,
                    "fields": fields,
                    "footer": {"text": "OnLuyen Tool · Quản lý Key & Thiết bị"},
                }
            ]
        }
        is_key_admin_cat = bool(
            data.get("target_category") == "key"
            or lic.get("deleted_by_admin")
            or lic.get("revoked")
            or lic.get("delete_reason")
            or any(w in title.lower() for w in ("thu hồi", "xóa", "admin đã cấp"))
        )
        target_cat = "key" if is_key_admin_cat else "keydakichhoat"
        self._ensure_channel_ready(target_cat)
        self.messenger.upsert_category_message(
            target_cat,
            f"lic:{uname.casefold()}",
            payload,
            match_terms=(f"`{uname}`",),
            category_markers=("quản lý key", "key đã kích hoạt", "bị xóa", "thu hồi"),
            dedupe=True,
        )

    def _send_key_request(self, data: dict[str, Any]) -> None:
        req_entry = dict(data.get("entry") or {})
        req_id = str(req_entry.get("id") or "").strip()
        uname = str(req_entry.get("username") or "").strip()
        if not req_id or not uname:
            return
        cfg = self.messenger.client.config
        base = str(cfg.get("dashboard_public_url") or "").strip().rstrip("/")
        is_pub = _is_public_http_url(base)
        status = str(req_entry.get("status") or "pending")
        issued_key = str(req_entry.get("issued_key") or req_entry.get("suggested_key") or "")
        hours = req_entry.get("hours")
        if hours is None:
            hours_txt = "Chưa cấp thời hạn"
        elif float(hours) == 0:
            hours_txt = "Vĩnh viễn [VIP]"
        else:
            hours_txt = f"{float(hours):g} giờ"
        if status == "activated":
            title = "✅ Key Yêu Cầu Đã Được Kích Hoạt"
            color = 0x16A34A
            st_label = f"Key đã kích hoạt bởi {uname}"
        elif status == "created":
            title = "🗝️ Đã Tạo Key Theo Yêu Cầu"
            color = 0x8B5CF6
            st_label = "Đã cấp key (đã đồng bộ từ xa) · người dùng có thể kích hoạt trên mọi IP"
        else:
            title = "📩 Yêu Cầu Cấp Khóa Mới"
            color = 0xF59E0B
            st_label = "Mở mục Quản trị Admin hoặc dùng !taokey để cấp khóa"
        dev = dict(req_entry.get("device") or {})
        btns: list[dict[str, Any]] = []
        if is_pub:
            create_url = f"{base}/discord/create-key?req={urllib.parse.quote(req_id)}"
            btns.append({"type": 2, "style": 5, "label": "🔑 Tạo Key (Nhập giờ)", "url": create_url})
        btns.append({"type": 2, "style": 5, "label": "💬 Discord Hỗ trợ", "url": DISCORD_SUPPORT_INVITE_URL})
        mention = str(cfg.get("discord_admin_mention") or "@rukya_ria").strip() or "@rukya_ria"
        payload: dict[str, Any] = {
            "embeds": [
                {
                    "title": title,
                    "description": f"Tài khoản **`{uname[:120]}`** yêu cầu khóa sử dụng tool.",
                    "color": color,
                    "fields": [
                        {"name": "👤 Tài khoản", "value": f"`{uname[:120]}`", "inline": True},
                        {"name": "🔑 Mã Key / Đề xuất", "value": f"`{issued_key[:120] or '—'}`", "inline": True},
                        {"name": "⏳ Thời gian hoạt động", "value": hours_txt, "inline": True},
                        {"name": "📌 Trạng thái", "value": st_label, "inline": True},
                        {"name": "🕒 Lúc yêu cầu", "value": str(req_entry.get("created_at_str") or "—"), "inline": True},
                        {
                            "name": "💻 Thiết bị",
                            "value": f"```{dev.get('hostname', '?')} | ID: {dev.get('device_id', '?')}```"[:500],
                            "inline": False,
                        },
                    ],
                    "footer": {"text": f"Mã yêu cầu: {req_id} · Hỗ trợ mở key từ xa mọi IP"},
                }
            ],
            "components": [{"type": 1, "components": btns}],
        }
        if status == "pending":
            payload["content"] = f"📩 {mention} Có yêu cầu cấp khóa mới từ **`{uname[:120]}`** (mã `{req_id}`)"
        self._ensure_channel_ready("yeucaukey")
        # Match strictly by req_id so a new request from the same user ALWAYS posts a fresh
        # message & notification at the bottom of #yêu-cầu-key instead of silently editing an old card.
        ok_req, mode_req, _mid = self.messenger.upsert_category_message(
            "yeucaukey",
            f"kreq:{req_id.lower()}",
            payload,
            match_terms=(req_id,),
            category_markers=("yêu cầu cấp khóa", "tạo key", "key yêu cầu"),
            dedupe=True,
        )
        if not ok_req:
            log_event("DISCORD", f"Key request notice failed user={uname} req={req_id} mode={mode_req}", paths=cfg.paths)
        # Also show/refresh the interactive key management menu card directly at the bottom of `#key`.
        self._ensure_channel_ready("key")
        if self._key_menu_callback is not None:
            try:
                self._key_menu_callback(str(req_entry.get("username_key") or uname).casefold(), "request")
            except Exception as exc:
                log_event("DISCORD", f"Could not upsert #key menu card for {uname}: {exc}", paths=cfg.paths)

    def _send_device_change(self, data: dict[str, Any]) -> None:
        dev_req = dict(data.get("entry") or {})
        req_id = str(dev_req.get("id") or "").strip()
        uname = str(dev_req.get("username") or "").strip()
        if not req_id or not uname:
            return
        cfg = self.messenger.client.config
        base = str(cfg.get("dashboard_public_url") or "").strip().rstrip("/")
        is_pub = _is_public_http_url(base)
        confirmed = dev_req.get("status") == "confirmed"
        rem_txt = "Vĩnh viễn [VIP]" if dev_req.get("permanent") else _fmt_duration_vi(dev_req.get("remaining_seconds", 0))
        payload: dict[str, Any] = {
            "embeds": [
                {
                    "title": "✅ Đã Xác Nhận Chuyển Thiết Bị" if confirmed else "🔄 Yêu Cầu Chuyển Thiết Bị Mới",
                    "description": (
                        f"Đã dừng thời gian & gỡ khóa thiết bị cũ cho **`{uname[:120]}`**. Khi đăng nhập máy mới sẽ chạy tiếp từ lúc dừng."
                        if confirmed
                        else f"Tài khoản **`{uname[:120]}`** yêu cầu thay đổi thiết bị sử dụng key (Mở Quản trị Admin hoặc gõ `!duyetthietbi {req_id}` để duyệt từ xa)."
                    ),
                    "color": 0x16A34A if confirmed else 0xF59E0B,
                    "fields": [
                        {"name": "👤 Tài khoản", "value": f"`{uname[:120]}`", "inline": True},
                        {"name": "🗝️ Mã Key", "value": f"`{str(dev_req.get('key') or '—')[:120]}`", "inline": True},
                        {"name": "⏳ Thời gian còn lại", "value": rem_txt, "inline": True},
                        {
                            "name": "📌 Trạng thái",
                            "value": f"Đã xác nhận ({dev_req.get('confirmed_at_str', '')})" if confirmed else "⏳ Chờ xác nhận",
                            "inline": True,
                        },
                        {
                            "name": "💻 Thiết bị cũ",
                            "value": f"`{str(dev_req.get('old_device_summary') or dev_req.get('old_device_id') or 'Không rõ')[:220]}`",
                            "inline": False,
                        },
                    ],
                    "footer": {"text": f"Mã chuyển TB: {req_id}"},
                }
            ]
        }
        if is_pub:
            approve_url = f"{base}/discord/approve-device?req={urllib.parse.quote(req_id)}"
            payload["components"] = [
                {
                    "type": 1,
                    "components": [
                        {
                            "type": 2,
                            "style": 5,
                            "label": "📋 Xem trạng thái" if confirmed else "✅ Xác nhận chuyển thiết bị",
                            "url": approve_url,
                        }
                    ],
                }
            ]
        self._ensure_channel_ready("chuyenthietbi")
        self.messenger.upsert_category_message(
            "chuyenthietbi",
            f"dreq:{req_id.lower()}",
            payload,
            match_terms=(req_id, f"`{uname}`"),
            category_markers=("chuyển thiết bị", "mã chuyển tb"),
            dedupe=True,
        )
