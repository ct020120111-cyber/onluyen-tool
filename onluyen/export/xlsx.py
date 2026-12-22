"""Pure-Python 2-sheet Excel (.xlsx) exporter preserving exact v2.0.2 schema & Vietnamese Unicode.

Public interface:
- ``xlsx_col_letter(idx) -> str``
- ``mask_recovery_password(password) -> str``
- ``collect_accounts_snapshot_rows(...)``
- ``build_accounts_snapshot_xlsx(...) -> bytes``
"""

from __future__ import annotations

import io
import time
import zipfile
from typing import Any, Iterable
from xml.sax.saxutils import escape as xml_escape

from ..auth.device import get_device_info
from ..auth.users import DEFAULT_ADMIN_USERNAME, clean_text, format_duration_vi
from ..config import ConfigStore, get_config


def xlsx_col_letter(idx: int) -> str:
    """Convert 1-based column index (1 -> 'A', 27 -> 'AA') to Excel column letters."""
    res: list[str] = []
    n = int(idx)
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res.append(chr(65 + rem))
    return "".join(reversed(res))


def mask_recovery_password(pw: str) -> str:
    """Partially mask a recovery password when privacy masking is toggled on."""
    raw = str(pw or "")
    if len(raw) <= 2:
        return "*" * len(raw)
    if len(raw) <= 5:
        return raw[0] + ("*" * (len(raw) - 2)) + raw[-1]
    return raw[:2] + ("*" * (len(raw) - 4)) + raw[-2:]


def _lic_status_label(lic: dict[str, Any], u_status: str, now: float) -> str:
    if u_status in ("locked", "revoked"):
        return "TK bị khóa"
    if lic.get("deleted_by_admin"):
        return "Admin đã xóa"
    if lic.get("revoked"):
        return "Đã thu hồi"
    if lic.get("paused"):
        return "Tạm dừng chuyển TB"
    if lic.get("permanent"):
        return "Vĩnh viễn [VIP]"
    exp_ts = float(lic.get("expires_at") or 0)
    if lic.get("key") and exp_ts > now:
        return "Đang hoạt động"
    if lic.get("key"):
        return "Đã hết hạn"
    return "Chưa kích hoạt"


def _lic_remaining_str(lic: dict[str, Any], now: float) -> str:
    if lic.get("deleted_by_admin"):
        return "Đã xóa"
    if lic.get("revoked"):
        return "Thu hồi"
    if lic.get("permanent"):
        return "Vĩnh viễn"
    if lic.get("paused"):
        return format_duration_vi(lic.get("paused_remaining_seconds", 0))
    exp_ts = float(lic.get("expires_at") or 0)
    rem = int(exp_ts - now) if exp_ts else 0
    return format_duration_vi(rem) if rem > 0 else "0 giây"


def collect_accounts_snapshot_rows(
    auth_data: dict[str, Any],
    accounts: Iterable[Any] = (),
    config: ConfigStore | None = None,
    mask_recovery: bool | None = None,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    """Build structured row dicts for ``TK_Tool`` and ``TK_OnLuyen`` sheets."""
    cfg = config or get_config()
    creds = cfg.get("account_credentials") or {}
    names = cfg.get("account_names") or {}
    if mask_recovery is None:
        mask_recovery = bool(cfg.get("xlsx_mask_recovery_password", False))

    users = auth_data.get("users") or {}
    device = get_device_info(paths=cfg.paths)
    now = time.time()
    rows: list[dict[str, Any]] = []
    tool_rows: list[dict[str, Any]] = []
    onluyen_rows: list[dict[str, Any]] = []

    for tool_idx, (key_name, user) in enumerate(users.items(), start=1):
        lic = user.get("license") or {}
        u_status = str(user.get("status") or "active")
        u_dev = user.get("device") or {}
        uname = str(user.get("username") or key_name)
        matching_pw = ""
        for c in creds.values():
            if isinstance(c, dict) and str(c.get("username") or "").strip().casefold() == uname.casefold():
                matching_pw = str(c.get("password") or "")
                break
        is_adm = str(key_name).casefold() == DEFAULT_ADMIN_USERNAME.casefold() or str(user.get("role") or "") == "admin"
        rec_pw = str(user.get("recovery_password") or matching_pw or "")
        src_app = str(user.get("source_app") or "").strip()
        if is_adm:
            pw_display = "(Tài khoản Admin)"
        elif rec_pw:
            pw_display = mask_recovery_password(rec_pw) if mask_recovery else rec_pw
        elif str(user.get("provider") or "") == "google":
            pw_display = "(Đăng nhập Google)"
        elif src_app == "QuizPeek tool":
            pw_display = "(Đã băm PBKDF2)"
        else:
            pw_display = "(chờ đăng nhập lại để cập nhật)"

        note_parts = [p for p in (src_app, str(lic.get("delete_reason") or lic.get("revoke_reason") or "")) if p]
        row_obj = {
            "stt": tool_idx,
            "kind": f"Tài khoản {src_app}" if src_app else "Tài khoản Tool",
            "username": uname,
            "password": pw_display,
            "role_or_slot": str(user.get("role") or "user").upper(),
            "account_status": u_status,
            "key": str(lic.get("key") or lic.get("deleted_key") or "(chưa có)"),
            "key_type": str(lic.get("key_type") or "—"),
            "key_status": _lic_status_label(lic, u_status, now),
            "activated_at": str(lic.get("activated_at_str") or "(chưa kích hoạt)"),
            "expires_at": "Vĩnh viễn [VIP]" if lic.get("permanent") else str(lic.get("expires_at_str") or "(chưa có)"),
            "remaining": _lic_remaining_str(lic, now),
            "device_id": str(lic.get("bound_device_id") or u_dev.get("device_id") or "(chưa gắn)"),
            "device_summary": str(lic.get("bound_device_summary") or lic.get("device_summary") or u_dev.get("hostname") or "(chưa gắn)"),
            "last_login": str(user.get("last_login_at_str") or user.get("created_at_str") or "—"),
            "note": " · ".join(note_parts),
        }
        tool_rows.append(row_obj)
        rows.append(row_obj)

    for ol_idx, account in enumerate(accounts, start=1):
        num = str(getattr(account, "number", ol_idx))
        cred = creds.get(num) or {}
        if hasattr(account, "lock"):
            with account.lock:
                runtime_login = clean_text(getattr(account, "username", ""))
                runtime_name = clean_text(getattr(account, "display_name", ""))
                state = str(getattr(account, "state", "idle"))
        else:
            runtime_login = clean_text(getattr(account, "username", ""))
            runtime_name = clean_text(getattr(account, "display_name", ""))
            state = str(getattr(account, "state", "idle"))
        login = runtime_login or clean_text(cred.get("username") or "")
        password = str(cred.get("password") or "")
        display = clean_text(names.get(num, "") or "") or runtime_name or f"Tài khoản {num}"
        user = users.get(login.casefold()) if login else None
        lic = (user or {}).get("license") or {}
        u_status = str((user or {}).get("status") or "")
        ol_obj = {
            "stt": ol_idx,
            "slot_num": f"#{num}",
            "kind": f"Ô làm bài #{num}",
            "username": login or "(chưa nhập)",
            "password": password or "(chưa nhập)",
            "role_or_slot": display,
            "linked_tool_user": str((user or {}).get("username") or "(chưa liên kết)"),
            "account_status": state,
            "key": str(lic.get("key") or lic.get("deleted_key") or "(chưa có)"),
            "key_type": str(lic.get("key_type") or "—"),
            "key_status": _lic_status_label(lic, u_status, now) if user else "Theo tài khoản đăng nhập",
            "activated_at": str(lic.get("activated_at_str") or ((user or {}).get("last_login_at_str") or "(chưa kích hoạt)")),
            "expires_at": "Vĩnh viễn [VIP]" if lic.get("permanent") else str(lic.get("expires_at_str") or "(chưa có)"),
            "remaining": _lic_remaining_str(lic, now) if lic else "—",
            "device_id": str(lic.get("bound_device_id") or device.get("device_id") or ""),
            "device_summary": str(
                lic.get("bound_device_summary")
                or lic.get("device_summary")
                or f"{device.get('hostname', '')} (máy chạy tool)"
            ),
            "last_login": str((user or {}).get("last_login_at_str") or "—"),
            "note": str(lic.get("delete_reason") or lic.get("revoke_reason") or ""),
        }
        onluyen_rows.append(ol_obj)
        rows.append(ol_obj)

    return {"all": rows, "tool": tool_rows, "onluyen": onluyen_rows}, device


def _cell_xml(col_idx: int, row_idx: int, val: Any, style_idx: int = 0) -> str:
    ref = f"{xlsx_col_letter(col_idx)}{row_idx}"
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return f'<c r="{ref}" s="{style_idx}"><v>{val}</v></c>'
    text = xml_escape(str(val if val is not None else ""))
    return f'<c r="{ref}" t="inlineStr" s="{style_idx}"><is><t xml:space="preserve">{text}</t></is></c>'


def _build_sheet_xml(
    headers: list[str],
    col_widths: list[int],
    keys_order: list[str],
    data_rows: list[dict[str, Any]],
    selected: bool = False,
) -> str:
    sheet_rows = [
        f'<row r="1" ht="24" customHeight="1">{"".join(_cell_xml(c + 1, 1, h, 1) for c, h in enumerate(headers))}</row>'
    ]
    for r_offset, item in enumerate(data_rows, start=2):
        cells = "".join(_cell_xml(c + 1, r_offset, item.get(k, ""), 2) for c, k in enumerate(keys_order))
        sheet_rows.append(f'<row r="{r_offset}" ht="20" customHeight="1">{cells}</row>')
    cols_xml = "<cols>" + "".join(
        f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, w in enumerate(col_widths)
    ) + "</cols>"
    last_ref = f"{xlsx_col_letter(len(headers))}{max(1, len(data_rows) + 1)}"
    sel_attr = ' tabSelected="1"' if selected else ""
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<dimension ref="A1:{last_ref}"/>'
        f'<sheetViews><sheetView{sel_attr} workbookViewId="0">'
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
        "</sheetView></sheetViews>"
        f"{cols_xml}<sheetData>{''.join(sheet_rows)}</sheetData>"
        f'<autoFilter ref="A1:{last_ref}"/>'
        "</worksheet>"
    )


def build_accounts_snapshot_xlsx(
    auth_data: dict[str, Any],
    accounts: Iterable[Any] = (),
    config: ConfigStore | None = None,
    mask_recovery: bool | None = None,
) -> bytes:
    """Build a 2-sheet ``.xlsx`` workbook (``TK_Tool`` + ``TK_OnLuyen``) using pure stdlib zipfile."""
    grouped, _ = collect_accounts_snapshot_rows(auth_data, accounts=accounts, config=config, mask_recovery=mask_recovery)
    tool_rows = grouped["tool"]
    onluyen_rows = grouped["onluyen"]

    tool_headers = [
        "STT", "Tài khoản Tool (User)", "Mật khẩu (Khôi phục)", "Quyền", "Trạng thái TK",
        "Mã Key", "Loại Key", "Trạng thái Key",
        "Thời gian kích hoạt", "Ngày kết thúc / Hết hạn", "Thời gian còn lại",
        "ID Thiết bị", "Chi tiết Thiết bị", "Đăng nhập cuối", "Ghi chú / Lý do xóa",
    ]
    tool_widths = [6, 24, 24, 12, 14, 24, 12, 18, 22, 22, 18, 22, 30, 22, 34]
    tool_keys = [
        "stt", "username", "password", "role_or_slot", "account_status",
        "key", "key_type", "key_status", "activated_at", "expires_at", "remaining",
        "device_id", "device_summary", "last_login", "note",
    ]

    ol_headers = [
        "STT", "Ô số", "Tên hiển thị", "Tài khoản OnLuyen", "Mật khẩu OnLuyen",
        "Trạng thái làm bài", "Liên kết TK Tool", "Mã Key",
        "Thời gian kích hoạt", "Ngày kết thúc / Hết hạn", "Thời gian còn lại",
        "Thiết bị", "Ghi chú",
    ]
    ol_widths = [6, 10, 22, 28, 22, 16, 20, 24, 22, 22, 18, 30, 28]
    ol_keys = [
        "stt", "slot_num", "role_or_slot", "username", "password",
        "account_status", "linked_tool_user", "key",
        "activated_at", "expires_at", "remaining", "device_summary", "note",
    ]

    sheet1_xml = _build_sheet_xml(tool_headers, tool_widths, tool_keys, tool_rows, selected=True)
    sheet2_xml = _build_sheet_xml(ol_headers, ol_widths, ol_keys, onluyen_rows, selected=False)

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    wb_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        "<sheets>"
        '<sheet name="TK_Tool" sheetId="1" r:id="rId1"/>'
        '<sheet name="TK_OnLuyen" sheetId="2" r:id="rId2"/>'
        "</sheets>"
        "</workbook>"
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>'
        '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        "</Relationships>"
    )
    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
        '<font><b/><color rgb="FFFFFFFF"/><sz val="11"/><name val="Calibri"/></font></fonts>'
        '<fills count="3"><fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FF1E3A8A"/></patternFill></fill></fills>'
        '<borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border>'
        '<border><left style="thin"><color rgb="FFD1D5DB"/></left><right style="thin"><color rgb="FFD1D5DB"/></right>'
        '<top style="thin"><color rgb="FFD1D5DB"/></top><bottom style="thin"><color rgb="FFD1D5DB"/></bottom><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="3">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1">'
        '<alignment vertical="center" horizontal="center" wrapText="1"/></xf>'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1">'
        '<alignment vertical="center" wrapText="1"/></xf>'
        "</cellXfs>"
        "</styleSheet>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types.encode("utf-8"))
        zf.writestr("_rels/.rels", rels.encode("utf-8"))
        zf.writestr("xl/workbook.xml", wb_xml.encode("utf-8"))
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels.encode("utf-8"))
        zf.writestr("xl/styles.xml", styles_xml.encode("utf-8"))
        zf.writestr("xl/worksheets/sheet1.xml", sheet1_xml.encode("utf-8"))
        zf.writestr("xl/worksheets/sheet2.xml", sheet2_xml.encode("utf-8"))
    return buf.getvalue()
