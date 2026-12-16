"""Data-driven definition of all 55 Vietnamese Discord slash commands and routing tables."""

from __future__ import annotations

import threading
import time
from typing import Any

from onluyen.ai.filters import clean
from onluyen.discord.channels import DiscordRestClient, bot_user_id_from_token
from onluyen.utils.logging_setup import log_event
from onluyen.utils.net import NetError

SLASH_COMMANDS: list[dict[str, Any]] = [
    {"name": "bat_dau", "desc": "Bắt đầu làm bài cho ô tài khoản", "options": [("tai_khoan", "Tên đăng nhập hoặc số thứ tự ô", 3, True)], "usage": "/bat_dau tai_khoan:<tên hoặc số ô>", "example": "/bat_dau tai_khoan:1"},
    {"name": "dung", "desc": "Dừng làm bài tài khoản", "options": [("tai_khoan", "Tên đăng nhập hoặc số thứ tự ô", 3, True)], "usage": "/dung tai_khoan:<tên hoặc số ô>"},
    {"name": "khoi_dong_lai", "desc": "Khởi động lại tài khoản", "options": [("tai_khoan", "Tên đăng nhập hoặc số thứ tự ô", 3, True)], "usage": "/khoi_dong_lai tai_khoan:<tên hoặc số ô>"},
    {"name": "nop_bai", "desc": "Nộp bài đang chờ xác nhận", "options": [("tai_khoan", "Tên đăng nhập hoặc số thứ tự ô", 3, True)], "usage": "/nop_bai tai_khoan:<tên hoặc số ô>"},
    {"name": "ket_thuc", "desc": "Mở hộp KẾT THÚC cho tài khoản", "options": [("tai_khoan", "Tên đăng nhập hoặc số thứ tự ô", 3, True)], "usage": "/ket_thuc tai_khoan:<tên hoặc số ô>"},
    {"name": "trang_thai", "desc": "Xem trạng thái và điểm tạm tính toàn bộ tài khoản", "options": []},
    {"name": "tai_khoan", "desc": "Danh sách tài khoản đăng nhập vào Tool", "options": []},
    {"name": "o_lam_bai", "desc": "Danh sách các ô làm bài OnLuyen đang mở", "options": []},
    {"name": "treo", "desc": "Tạm treo tài khoản trong N giây", "options": [("tai_khoan", "Tên đăng nhập hoặc số thứ tự ô", 3, True), ("so_giay", "Số giây treo (1-86400)", 4, True)], "usage": "/treo tai_khoan:<tên> so_giay:<giây>", "example": "/treo tai_khoan:1 so_giay:60"},
    {"name": "bo_treo", "desc": "Bỏ treo tài khoản để chạy tiếp", "options": [("tai_khoan", "Tên đăng nhập hoặc số thứ tự ô", 3, True)], "usage": "/bo_treo tai_khoan:<tên hoặc số ô>"},
    {"name": "quay_man_hinh", "desc": "Bắt đầu quay video màn hình tài khoản", "options": [("tai_khoan", "Tên đăng nhập hoặc số thứ tự ô", 3, True)], "usage": "/quay_man_hinh tai_khoan:<tên hoặc số ô>"},
    {"name": "dung_quay", "desc": "Dừng quay video và lưu file", "options": [("tai_khoan", "Tên đăng nhập hoặc số thứ tự ô", 3, True)], "usage": "/dung_quay tai_khoan:<tên hoặc số ô>"},
    {"name": "nhat_ky", "desc": "Xem log gần nhất của ô tài khoản", "options": [("tai_khoan", "Tên đăng nhập hoặc số thứ tự ô", 3, True), ("so_dong", "Số dòng log (5-50)", 4, False)], "usage": "/nhat_ky tai_khoan:<tên> [so_dong:<số dòng>]"},
    {"name": "hoi_dap", "desc": "Xem danh sách câu hỏi và đáp án đã xử lý", "options": [("tai_khoan", "Tên đăng nhập hoặc số thứ tự ô", 3, True)], "usage": "/hoi_dap tai_khoan:<tên hoặc số ô>"},
    {"name": "thong_ke", "desc": "Xem thống kê Trắc nghiệm, Đúng/Sai, Tự luận & điểm từng tài khoản", "options": [("tai_khoan", "Tên đăng nhập / số TK (để trống = tất cả)", 3, False)], "usage": "/thong_ke [tai_khoan:<tên hoặc số ô>]", "example": "/thong_ke"},
    {"name": "xoa_log", "desc": "Xóa log hiển thị của ô tài khoản", "options": [("tai_khoan", "Tên đăng nhập hoặc số thứ tự ô", 3, True)], "usage": "/xoa_log tai_khoan:<tên hoặc số ô>"},
    {"name": "xoa_lich_su", "desc": "Xóa lịch sử câu hỏi của ô tài khoản", "options": [("tai_khoan", "Tên đăng nhập hoặc số thứ tự ô", 3, True)], "usage": "/xoa_lich_su tai_khoan:<tên hoặc số ô>"},
    {"name": "xoa_o", "desc": "Xóa hẳn một ô làm bài", "options": [("tai_khoan", "Tên đăng nhập hoặc số thứ tự ô", 3, True)], "usage": "/xoa_o tai_khoan:<tên hoặc số ô>"},
    {"name": "them_o", "desc": "Thêm một ô làm bài OnLuyen mới", "options": []},
    {"name": "doi_ten", "desc": "Đổi tên hiển thị của ô làm bài", "options": [("tai_khoan", "Tên đăng nhập hoặc số thứ tự ô", 3, True), ("ten_moi", "Tên hiển thị mới", 3, True)], "usage": "/doi_ten tai_khoan:<tên> ten_moi:<tên hiển thị>"},
    {"name": "doi_tai_khoan_ol", "desc": "Cập nhật tên đăng nhập & mật khẩu OnLuyen cho ô", "options": [("tai_khoan", "Ô tài khoản hiện tại", 3, True), ("ten_dang_nhap_moi", "Tên đăng nhập OnLuyen mới", 3, True), ("mat_khau", "Mật khẩu mới", 3, True)], "usage": "/doi_tai_khoan_ol tai_khoan:<tên> ten_dang_nhap_moi:<mới> mat_khau:<mk>"},
    {"name": "bat_dau_tat_ca", "desc": "Bắt đầu tất cả tài khoản đang dừng", "options": []},
    {"name": "dung_tat_ca", "desc": "Dừng tất cả tài khoản đang chạy", "options": []},
    {"name": "khoi_dong_tat_ca", "desc": "Khởi động lại toàn bộ tài khoản", "options": []},
    {"name": "nop_tat_ca", "desc": "Nộp tất cả bài đang chờ xác nhận", "options": []},
    {"name": "ket_thuc_tat_ca", "desc": "Mở KẾT THÚC cho tất cả bài đã làm xong", "options": []},
    {"name": "luong_chay", "desc": "Xem danh sách luồng chạy nền hiện tại", "options": []},
    {"name": "kiem_tra_key", "desc": "Kiểm tra key và thiết bị của tài khoản Tool", "options": [("tai_khoan", "Tên đăng nhập Tool", 3, True)], "usage": "/kiem_tra_key tai_khoan:<tên đăng nhập tool>"},
    {"name": "cap_key", "desc": "Cấp key mới và gắn cho tài khoản Tool", "options": [("tai_khoan", "Tên đăng nhập Tool", 3, True), ("so_gio", "Số giờ (0 = vĩnh viễn)", 10, True)], "usage": "/cap_key tai_khoan:<tên> so_gio:<số giờ>", "example": "/cap_key tai_khoan:khach1 so_gio:24"},
    {"name": "thu_hoi_key", "desc": "Thu hồi key của tài khoản Tool", "options": [("tai_khoan", "Tên đăng nhập Tool", 3, True)], "usage": "/thu_hoi_key tai_khoan:<tên đăng nhập tool>"},
    {"name": "xoa_key", "desc": "Xóa key của user kèm lý do (chặn & hiện thông báo trên web)", "options": [("tai_khoan", "Tên đăng nhập hoặc mã Key", 3, True), ("ly_do", "Lý do Admin xóa key", 3, True)], "usage": "/xoa_key tai_khoan:<tên hoặc key> ly_do:<lý do>", "example": "/xoa_key tai_khoan:khach1 ly_do:Hết hạn dùng thử"},
    {"name": "gia_han_key", "desc": "Gia hạn thêm thời gian key cho tài khoản Tool", "options": [("tai_khoan", "Tên đăng nhập Tool", 3, True), ("so_gio", "Số giờ gia hạn (0 = vĩnh viễn)", 10, True)], "usage": "/gia_han_key tai_khoan:<tên> so_gio:<số giờ>"},
    {"name": "cap_vip", "desc": "Cấp key vĩnh viễn [VIP] cho tài khoản Tool", "options": [("tai_khoan", "Tên đăng nhập Tool", 3, True)], "usage": "/cap_vip tai_khoan:<tên đăng nhập tool>"},
    {"name": "kho_key", "desc": "Xem tổng quan kho key đã phát hành", "options": []},
    {"name": "yeu_cau_key", "desc": "Xem danh sách yêu cầu cấp key gần đây", "options": []},
    {"name": "danh_sach_user", "desc": "Danh sách tài khoản Tool và trạng thái key", "options": []},
    {"name": "them_user", "desc": "Tạo tài khoản đăng nhập Tool mới", "options": [("tai_khoan", "Tên đăng nhập mới", 3, True), ("mat_khau", "Mật khẩu", 3, True)], "usage": "/them_user tai_khoan:<tên> mat_khau:<mật khẩu>"},
    {"name": "xoa_user", "desc": "Xóa tài khoản đăng nhập Tool", "options": [("tai_khoan", "Tên đăng nhập Tool", 3, True)], "usage": "/xoa_user tai_khoan:<tên đăng nhập tool>"},
    {"name": "doi_mat_khau", "desc": "Đổi mật khẩu tài khoản đăng nhập Tool", "options": [("tai_khoan", "Tên đăng nhập Tool", 3, True), ("mat_khau", "Mật khẩu mới", 3, True)], "usage": "/doi_mat_khau tai_khoan:<tên> mat_khau:<mật khẩu mới>"},
    {"name": "thong_tin_user", "desc": "Xem chi tiết key & thiết bị của tài khoản Tool", "options": [("tai_khoan", "Tên đăng nhập Tool", 3, True)], "usage": "/thong_tin_user tai_khoan:<tên đăng nhập tool>"},
    {"name": "khoa_user", "desc": "Khóa tài khoản đăng nhập Tool", "options": [("tai_khoan", "Tên đăng nhập Tool", 3, True)], "usage": "/khoa_user tai_khoan:<tên đăng nhập tool>"},
    {"name": "mo_khoa_user", "desc": "Mở khóa tài khoản đăng nhập Tool", "options": [("tai_khoan", "Tên đăng nhập Tool", 3, True)], "usage": "/mo_khoa_user tai_khoan:<tên đăng nhập tool>"},
    {"name": "duyet_thiet_bi", "desc": "Duyệt yêu cầu chuyển thiết bị sử dụng key", "options": [("tai_khoan", "Tên đăng nhập Tool", 3, False), ("ma_yeu_cau", "Mã yêu cầu đổi TB (nếu có)", 3, False)], "usage": "/duyet_thiet_bi [tai_khoan:<tên>] [ma_yeu_cau:<mã>]"},
    {"name": "xuat_excel", "desc": "Xuất và gửi file Excel (.xlsx) danh sách TK/MK/Key/Ngày hết hạn", "options": []},
    {"name": "dat_kenh", "desc": "Đặt kênh hiện tại (hoặc ID) làm kênh thông báo theo từng mục", "options": [("muc", "tiendo, dangky, dangnhap, dangxuat, danhsach, key, yeucaukey, keydakichhoat, chuyenthietbi, command, hotro", 3, True), ("kenh_id", "ID kênh (để trống = kênh đang gõ lệnh)", 3, False)], "usage": "/dat_kenh muc:<mục> [kenh_id:<id>]", "example": "/dat_kenh muc:dangnhap"},
    {"name": "tu_dong_kenh", "desc": "Tự động quét & ghép đúng kênh trong server theo tên (#đăng-nhập, #key, ...)", "options": []},
    {"name": "xem_kenh", "desc": "Xem danh sách các kênh Bot đang phụ trách từng mục", "options": []},
    {"name": "chuan_hoa", "desc": "Quét kênh & tự động gộp, xóa tin nhắn đăng nhập/key bị trùng", "options": [("muc", "Mục hoặc ID kênh (để trống = kênh hiện tại)", 3, False)], "usage": "/chuan_hoa [muc:<tiendo|dangnhap|dangky|key|all>]"},
    {"name": "tro_giup", "desc": "Xem hướng dẫn sử dụng toàn bộ lệnh Tiếng Việt", "options": [("lenh", "Tên lệnh cần xem", 3, False)], "usage": "/tro_giup [lenh:<tên lệnh>]", "example": "/tro_giup lenh:dat_kenh"},
    {"name": "kiem_tra_bot", "desc": "Kiểm tra Bot còn phản hồi (Ping)", "options": []},
    {"name": "moi_bot", "desc": "Lấy link mời Bot vào server Discord", "options": []},
    {"name": "cai_dat", "desc": "Xem cấu hình AI / chế độ nộp bài / Bot hiện tại", "options": []},
    {"name": "nhat_ky_he_thong", "desc": "Xem log hệ thống gần nhất của Tool", "options": [("so_dong", "Số dòng (5-50)", 4, False)], "usage": "/nhat_ky_he_thong [so_dong:<số dòng>]"},
    {"name": "thong_tin_bot", "desc": "Xem thông tin Bot, Server & kênh", "options": []},
    {"name": "thu_thong_bao", "desc": "Gửi tin nhắn thử qua Bot tới kênh Tiến độ", "options": []},
]

COMMAND_MAP: dict[str, dict[str, Any]] = {cmd["name"]: cmd for cmd in SLASH_COMMANDS}

LEGACY_TO_VI: dict[str, str] = {
    "start": "bat_dau", "stop": "dung", "restart": "khoi_dong_lai",
    "submit": "nop_bai", "end": "ket_thuc", "status": "trang_thai",
    "accounts": "tai_khoan", "slots": "o_lam_bai", "hold": "treo", "resume": "bo_treo",
    "record_start": "quay_man_hinh", "record_stop": "dung_quay",
    "logs": "nhat_ky", "qa": "hoi_dap", "thongke": "thong_ke", "stats": "thong_ke",
    "clear_log": "xoa_log", "clear_history": "xoa_lich_su",
    "delete_account": "xoa_o", "add_account": "them_o",
    "set_name": "doi_ten", "set_credentials": "doi_tai_khoan_ol",
    "start_all": "bat_dau_tat_ca", "stop_all": "dung_tat_ca", "restart_all": "khoi_dong_tat_ca",
    "submit_all": "nop_tat_ca", "end_all": "ket_thuc_tat_ca", "workers": "luong_chay",
    "key": "kiem_tra_key", "capkey": "cap_key", "revoke": "thu_hoi_key",
    "renew": "gia_han_key", "grant_vip": "cap_vip", "keys": "kho_key",
    "key_requests": "yeu_cau_key", "users": "danh_sach_user", "add_user": "them_user",
    "del_user": "xoa_user", "reset_password": "doi_mat_khau", "user_info": "thong_tin_user",
    "user_lock": "khoa_user", "user_unlock": "mo_khoa_user", "approve_device": "duyet_thiet_bi",
    "backup": "xuat_excel", "help": "tro_giup", "ping": "kiem_tra_bot",
    "invite": "moi_bot", "settings": "cai_dat", "logs_system": "nhat_ky_he_thong",
    "bot_info": "thong_tin_bot", "discord_test": "thu_thong_bao",
}

SLASH_ACTION_MAP: dict[str, str] = {
    "bat_dau": "start", "dung": "stop", "khoi_dong_lai": "restart",
    "nop_bai": "submit", "ket_thuc": "end", "trang_thai": "status",
    "treo": "hold", "bo_treo": "resume",
    "quay_man_hinh": "record_start", "record_start": "record_start",
    "dung_quay": "record_stop", "record_stop": "record_stop",
    "nhat_ky": "logs", "hoi_dap": "qa",
    "xoa_log": "clear_log", "clear_log": "clear_log",
    "xoa_lich_su": "clear_history", "clear_history": "clear_history",
    "thong_ke": "stats", "thongke": "stats", "stats": "stats",
    "xoa_o": "delete_account", "delete_account": "delete_account",
    "them_o": "add_account", "add_account": "add_account",
    "doi_ten": "set_name", "set_name": "set_name",
    "doi_tai_khoan_ol": "set_credentials", "set_credentials": "set_credentials",
    "bat_dau_tat_ca": "start_all", "start_all": "start_all",
    "dung_tat_ca": "stop_all", "stop_all": "stop_all",
    "khoi_dong_tat_ca": "restart_all", "restart_all": "restart_all",
    "nop_tat_ca": "submit_all", "submit_all": "submit_all",
    "ket_thuc_tat_ca": "end_all", "end_all": "end_all",
    "luong_chay": "workers", "workers": "workers",
    "tai_khoan": "users", "accounts": "users",
    "o_lam_bai": "accounts", "slots": "accounts",
    "kiem_tra_key": "user_verify", "key": "user_verify",
    "cap_key": "user_grant", "capkey": "user_grant",
    "thu_hoi_key": "user_revoke", "revoke": "user_revoke",
    "xoa_key": "user_delete_key", "delete_key": "user_delete_key",
    "cap_vip": "user_grant", "grant_vip": "user_grant",
    "gia_han_key": "user_renew", "renew": "user_renew",
    "them_user": "user_add", "add_user": "user_add",
    "xoa_user": "user_delete", "del_user": "user_delete",
    "doi_mat_khau": "user_reset_password", "reset_password": "user_reset_password",
    "thong_tin_user": "user_verify", "user_info": "user_verify",
    "kho_key": "keys", "keys": "keys",
    "yeu_cau_key": "key_requests", "key_requests": "key_requests",
    "danh_sach_user": "users", "users": "users",
    "khoa_user": "user_lock", "user_lock": "user_lock",
    "mo_khoa_user": "user_unlock", "user_unlock": "user_unlock",
    "duyet_thiet_bi": "approve_device", "approve_device": "approve_device",
    "xuat_excel": "backup", "backup": "backup",
    "dat_kenh": "set_channel", "xem_kenh": "list_channels", "chuan_hoa": "standardize",
    "tu_dong_kenh": "auto_map_channels", "tudongkenh": "auto_map_channels",
    "kiem_tra_bot": "ping", "ping": "ping",
    "moi_bot": "invite", "invite": "invite",
    "cai_dat": "settings", "settings": "settings",
    "nhat_ky_he_thong": "logs_system", "logs_system": "logs_system",
    "thong_tin_bot": "bot_info", "bot_info": "bot_info",
    "thu_thong_bao": "discord_test", "discord_test": "discord_test",
}

_ACCOUNT_SLOT_ACTIONS = {
    "start", "stop", "restart", "submit", "end", "hold", "resume",
    "record_start", "record_stop", "logs", "qa", "clear_log",
    "clear_history", "delete_account", "set_name", "set_credentials",
    "bat_dau", "dung", "khoi_dong_lai", "nop_bai", "ket_thuc", "treo", "bo_treo",
    "quay_man_hinh", "dung_quay", "nhat_ky", "hoi_dap", "xoa_log",
    "xoa_lich_su", "xoa_o", "doi_ten", "doi_tai_khoan_ol",
}

_REG_LOCK = threading.Lock()
_REG_STATE: dict[str, Any] = {"registered_guilds": set(), "global_at": 0.0, "global_cleared": False}


def build_command_payloads() -> list[dict[str, Any]]:
    payloads: list[dict[str, Any]] = []
    for cmd in SLASH_COMMANDS:
        item: dict[str, Any] = {"name": cmd["name"], "description": cmd["desc"][:100], "type": 1}
        opts = [
            {"type": int(ot), "name": on, "description": od[:100], "required": bool(req)}
            for on, od, ot, req in (cmd.get("options") or [])
        ]
        if opts:
            item["options"] = opts
        payloads.append(item)
    return payloads


def register_commands(client: DiscordRestClient, token: str = "", force: bool = False) -> bool:
    """Register slash commands in guild scope (clearing global duplicates when guilds exist)."""
    tok = str(token or client.token()).strip()
    app_id = bot_user_id_from_token(tok)
    if not tok or not app_id:
        return False
    payloads = build_command_payloads()
    guilds = client.guild_ids(tok)
    if guilds:
        with _REG_LOCK:
            clear_global = force or not _REG_STATE["global_cleared"]
        if clear_global:
            try:
                client.request("PUT", f"/applications/{app_id}/commands", [], tok)
                with _REG_LOCK:
                    _REG_STATE["global_cleared"] = True
            except (NetError, OSError) as exc:
                log_event("DISCORD", "Could not clear global commands", error=exc, paths=client.config.paths)
        for gid in guilds:
            with _REG_LOCK:
                if not force and gid in _REG_STATE["registered_guilds"]:
                    continue
            try:
                client.request("PUT", f"/applications/{app_id}/guilds/{gid}/commands", payloads, tok)
                with _REG_LOCK:
                    _REG_STATE["registered_guilds"].add(gid)
            except (NetError, OSError) as exc:
                log_event("DISCORD", f"Guild command registration failed for {gid}", error=exc, paths=client.config.paths)
    else:
        now = time.time()
        with _REG_LOCK:
            should_reg = force or (now - float(_REG_STATE["global_at"])) > 600
        if should_reg:
            try:
                client.request("PUT", f"/applications/{app_id}/commands", payloads, tok)
                with _REG_LOCK:
                    _REG_STATE["global_at"] = now
            except (NetError, OSError) as exc:
                log_event("DISCORD", "Global slash registration failed", error=exc, paths=client.config.paths)
    return True


def build_help_payload(command_name: str = "") -> dict[str, Any]:
    norm = LEGACY_TO_VI.get(clean(str(command_name or "")).lstrip("/").lower(), clean(str(command_name or "")).lstrip("/").lower())
    if norm and norm in COMMAND_MAP:
        cmd = COMMAND_MAP[norm]
        lines = [f"**Cách dùng:** `{cmd.get('usage', '/' + cmd['name'])}`"]
        if cmd.get("example"):
            lines.append(f"**Ví dụ:** `{cmd['example']}`")
        lines.append(f"**Mô tả:** {cmd['desc']}")
        if cmd.get("options"):
            lines.append("**Tham số:**")
            for name, desc, _tp, req in cmd["options"]:
                lines.append(f"• `{name}`{' (bắt buộc)' if req else ' (tùy chọn)'} — {desc}")
        return {"embeds": [{"title": f"/{cmd['name']}", "description": "\n".join(lines)[:3800], "color": 0x3158C8}]}

    groups = [
        ("Làm bài & Điều khiển", ["bat_dau", "dung", "khoi_dong_lai", "nop_bai", "ket_thuc", "trang_thai", "o_lam_bai", "tai_khoan", "treo", "bo_treo", "bat_dau_tat_ca", "dung_tat_ca", "khoi_dong_tat_ca", "nop_tat_ca", "ket_thuc_tat_ca"]),
        ("Theo dõi & Thống kê", ["nhat_ky", "hoi_dap", "thong_ke", "xoa_log", "xoa_lich_su", "luong_chay", "quay_man_hinh", "dung_quay"]),
        ("Quản lý ô làm bài", ["them_o", "xoa_o", "doi_ten", "doi_tai_khoan_ol"]),
        ("Key & Tài khoản Tool", ["kiem_tra_key", "cap_key", "thu_hoi_key", "xoa_key", "gia_han_key", "cap_vip", "kho_key", "yeu_cau_key", "danh_sach_user", "them_user", "xoa_user", "doi_mat_khau", "thong_tin_user", "khoa_user", "mo_khoa_user", "duyet_thiet_bi", "xuat_excel"]),
        ("Bot & Kênh thông báo", ["tu_dong_kenh", "dat_kenh", "xem_kenh", "chuan_hoa", "tro_giup", "kiem_tra_bot", "moi_bot", "cai_dat", "nhat_ky_he_thong", "thong_tin_bot", "thu_thong_bao"]),
    ]
    fields = []
    for title, names in groups:
        lines = [f"`/{n}` — {COMMAND_MAP[n]['desc']}" for n in names if n in COMMAND_MAP]
        fields.append({"name": title, "value": "\n".join(lines)[:1000], "inline": False})
    return {
        "embeds": [
            {
                "title": f"📖 Hướng dẫn lệnh OnLuyen Tiếng Việt ({len(SLASH_COMMANDS)} lệnh)",
                "description": "Gõ `/tro_giup lenh:<tên lệnh>` để xem chi tiết.\nGõ `/dat_kenh muc:<tiendo|dangnhap|dangky|key|danhsach|hotro|all>` để gán kênh.",
                "fields": fields,
                "color": 0x3158C8,
            }
        ]
    }


def map_slash_action(name: str, options: list[dict[str, Any]] | None, resolve_account: Any) -> tuple[str, dict[str, Any]]:
    """Map a slash command name + options list into a canonical ``(action, payload)`` pair."""
    opts = {str(o["name"]): o.get("value") for o in (options or []) if isinstance(o, dict) and o.get("name")}
    username = clean(str(opts.get("tai_khoan") or opts.get("username") or opts.get("account") or ""))
    account = resolve_account(username) if username else None
    payload: dict[str, Any] = {"username": username}
    if account is not None:
        payload["account_id"] = account.number
    if name in _ACCOUNT_SLOT_ACTIONS and account is None:
        return "invalid", {"text": f'Không tìm thấy ô làm bài "{username}". Hãy dùng đúng tên đăng nhập OnLuyen hoặc số thứ tự ô.'}
    if name in ("hold", "treo"):
        payload["seconds"] = int(opts.get("so_giay") or opts.get("seconds") or 60)
    if name in ("capkey", "renew", "cap_key", "gia_han_key"):
        raw_h = opts.get("so_gio") if opts.get("so_gio") is not None else opts.get("hours")
        payload["hours"] = float(raw_h if raw_h is not None else 24)
    if name in ("grant_vip", "cap_vip"):
        payload["hours"] = 0
    if name in ("xoa_key", "delete_key"):
        payload["reason"] = clean(str(opts.get("ly_do") or opts.get("reason") or ""))
    if name in ("add_user", "reset_password", "them_user", "doi_mat_khau"):
        payload["password"] = str(opts.get("mat_khau") or opts.get("password") or "")
    if name in ("logs", "nhat_ky"):
        payload["lines"] = int(opts.get("so_dong") or opts.get("lines") or 15)
    if name in ("logs_system", "nhat_ky_he_thong"):
        payload["lines"] = int(opts.get("so_dong") or opts.get("lines") or 20)
    if name in ("set_name", "doi_ten"):
        payload["name"] = clean(str(opts.get("ten_moi") or opts.get("name") or ""))
    if name in ("set_credentials", "doi_tai_khoan_ol"):
        payload["login"] = clean(str(opts.get("ten_dang_nhap_moi") or opts.get("login") or ""))
        payload["password"] = str(opts.get("mat_khau") or opts.get("password") or "")
    if name in ("approve_device", "duyet_thiet_bi"):
        payload["request_id"] = clean(str(opts.get("ma_yeu_cau") or opts.get("request_id") or ""))
    if name == "dat_kenh":
        payload["category"] = clean(str(opts.get("muc") or ""))
        payload["target_channel"] = clean(str(opts.get("kenh_id") or ""))
    if name == "chuan_hoa":
        payload["category"] = clean(str(opts.get("muc") or ""))
    return SLASH_ACTION_MAP.get(name, name), payload


def map_interaction_action(custom_id: str, values: list[Any] | None = None) -> tuple[str, dict[str, Any]] | None:
    """Map button/select custom_id into an action tuple."""
    cid = str(custom_id or "")
    if ":" not in cid:
        return None
    verb, arg = cid.split(":", 1)
    try:
        account_id: int | None = int(arg)
    except (TypeError, ValueError):
        account_id = None
    slot_map = {"key_verify": "verify_key", "key_revoke": "revoke_key", "acc_start": "start", "acc_stop": "stop", "acc_restart": "restart", "acc_submit": "submit"}
    if verb in slot_map:
        return slot_map[verb], {"account_id": account_id}
    if verb == "key_grant":
        try:
            hours = float((values or ["24"])[0])
        except (TypeError, ValueError, IndexError):
            hours = 24.0
        return "grant_key", {"account_id": account_id, "hours": hours}
    if verb == "ugrant":
        try:
            hours = float((values or ["24"])[0])
        except (TypeError, ValueError, IndexError):
            hours = 24.0
        return "user_grant", {"username": arg, "hours": hours}
    user_map = {"uverify": "user_verify", "urevoke": "user_revoke", "ulock": "user_lock", "uunlock": "user_unlock"}
    if verb in user_map:
        return user_map[verb], {"username": arg}
    if verb == "udelkey":
        return "user_delete_key", {"username": arg, "reason": "Admin xóa trực tiếp trên Discord"}
    return None
