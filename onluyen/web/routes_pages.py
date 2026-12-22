"""HTML templates, static assets, service worker, chart SVGs, and public/Discord view rendering."""

from __future__ import annotations

import html
import json
import mimetypes
import time
import urllib.parse
from pathlib import Path
from typing import Any

from onluyen.ai.filters import clean
from onluyen.auth.google_oauth import (
    DEFAULT_REDIRECT_URI,
    consume_oauth_state,
    exchange_code_for_profile,
    store_ext_ticket,
)
from onluyen.core.scoring import compute_account_score

_PKG_DIR = Path(__file__).resolve().parent
_STATIC_DIR = (_PKG_DIR / "static").resolve()
_TEMPLATES_DIR = (_PKG_DIR / "templates").resolve()

_EXTRA_MIME = {
    ".webmanifest": "application/manifest+json; charset=utf-8",
    ".svg": "image/svg+xml; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
}


def _read_template(name: str) -> str:
    return (_TEMPLATES_DIR / name).read_text(encoding="utf-8")


def _esc(val: object) -> str:
    return html.escape(str(val or ""), quote=True)


def handle_page_or_static_get(handler: Any, ctx: Any, path_only: str, qs: dict[str, list[str]]) -> bool:
    """Serve static assets, dashboard shell, public account pages, and Discord UI pages."""
    if path_only == "/widget":
        body = _read_template("widget_mobile.html").replace("__TOOL_VERSION__", _esc(ctx.version))
        handler._send(200, body.encode("utf-8"), "text/html; charset=utf-8", extra_headers=[("Cache-Control", "no-store")])
        return True

    if path_only == "/widget/pair":
        from onluyen.web.routes_discord import _ensure_widget_pairing_key
        from onluyen.web.security import host_is_external, is_remote_client, require_admin

        if is_remote_client(handler) or host_is_external(handler):
            handler._json(403, {"ok": False, "message": "Trang ghép nối Extension chỉ mở trực tiếp trên máy chạy tool."})
            return True
        if not require_admin(handler, ctx.auth_service, handler._json, qs=qs, message="Vui lòng đăng nhập Admin trên trình duyệt này rồi mở lại /widget/pair."):
            return True
        key = _ensure_widget_pairing_key(ctx.config)
        body = _read_template("widget_pair.html").replace("__PAIR_KEY__", _esc(key)).replace("__PAIR_KEY_JSON__", json.dumps(key))
        handler._send(200, body.encode("utf-8"), "text/html; charset=utf-8", extra_headers=[("Cache-Control", "no-store")])
        return True

    if path_only == "/":
        body = _read_template("dashboard.html").replace("__TOOL_VERSION__", str(ctx.version))
        handler._send(
            200,
            body.encode("utf-8"),
            "text/html; charset=utf-8",
            strict_csp=True,
            extra_headers=[("Cache-Control", "no-store")],
        )
        return True

    if path_only == "/sw.js":
        sw_bytes = (_STATIC_DIR / "sw.js").read_bytes()
        handler._send(
            200,
            sw_bytes,
            "application/javascript; charset=utf-8",
            extra_headers=[("Cache-Control", "no-cache")],
        )
        return True

    if path_only in ("/assets/astra-hero-login.jpg", "/assets/astra-hero-register.jpg"):
        img_name = path_only.rsplit("/", 1)[-1]
        img_path = _STATIC_DIR / "img" / img_name
        if not img_path.is_file():
            handler._json(404, {"ok": False, "message": "Asset not found."})
            return True
        handler._send(
            200,
            img_path.read_bytes(),
            "image/jpeg",
            extra_headers=[("Cache-Control", "public, max-age=604800")],
        )
        return True

    if path_only.startswith("/static/"):
        rel = path_only[len("/static/") :].lstrip("/")
        try:
            target = (_STATIC_DIR / rel).resolve()
            target.relative_to(_STATIC_DIR)
        except ValueError:
            handler._json(403, {"ok": False, "message": "Forbidden asset path."})
            return True
        if not target.is_file():
            handler._json(404, {"ok": False, "message": "Static asset not found."})
            return True
        ext = target.suffix.lower()
        ctype = _EXTRA_MIME.get(ext) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        handler._send(
            200,
            target.read_bytes(),
            ctype,
            extra_headers=[("Cache-Control", "public, max-age=3600")],
        )
        return True

    if path_only.startswith("/a/") and path_only.count("/") == 2:
        token = path_only.split("/")[-1]
        acc = ctx.account_by_public_token(token)
        if acc is None:
            handler._send(404, _read_template("public_not_found.html").encode("utf-8"), "text/html; charset=utf-8")
            return True
        name = clean(acc.display_name or "") or f"Tài khoản #{acc.number}"
        body = (
            _read_template("public_account.html")
            .replace("__NAME__", _esc(name))
            .replace("__TOKEN_JSON__", json.dumps(token))
        )
        handler._send(200, body.encode("utf-8"), "text/html; charset=utf-8")
        return True

    if path_only.startswith("/account/") and path_only.endswith("/chart"):
        try:
            acc_id = int(path_only.split("/")[2])
        except (ValueError, IndexError):
            acc_id = 0
        body = render_account_chart_html(ctx.registry.get(acc_id), acc_id)
        handler._send(200, body.encode("utf-8"), "text/html; charset=utf-8")
        return True

    if path_only == "/discord/qa":
        try:
            acc_id = int((qs.get("account") or ["0"])[0])
        except (TypeError, ValueError):
            acc_id = 0
        body = render_discord_qa_html(ctx.registry.get(acc_id))
        handler._send(200, body.encode("utf-8"), "text/html; charset=utf-8")
        return True

    if path_only == "/discord/ping-submit":
        try:
            acc_id = int((qs.get("account") or ["0"])[0])
        except (TypeError, ValueError):
            acc_id = 0
        mention = clean(str(ctx.config.get("discord_admin_mention") or "@rukya_ria"))
        body = render_discord_ping_html(ctx.registry.get(acc_id), mention)
        handler._send(200, body.encode("utf-8"), "text/html; charset=utf-8")
        return True

    if path_only == "/auth/google/callback":
        from onluyen.web.security import client_context

        err_param = str((qs.get("error") or [""])[0] or "").strip()
        code_param = str((qs.get("code") or [""])[0] or "").strip()
        state_param = str((qs.get("state") or [""])[0] or "").strip()
        state_info = consume_oauth_state(state_param)

        def _render_cb(ok: bool, msg: str, token: str = "", user_obj: dict[str, Any] | None = None, source: str = "web") -> None:
            payload_json = json.dumps({"ok": ok, "message": msg, "token": token, "user": user_obj, "source": source}, ensure_ascii=False)
            color = "#10B981" if ok else "#EF4444"
            title = "Đăng nhập Google thành công" if ok else "Đăng nhập Google thất bại"
            body = f"""<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(title)}</title>
<style>body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#090D13;color:#F0F4F8;font-family:system-ui,sans-serif;padding:20px}}
.card{{max-width:420px;width:100%;background:#121824;border:1px solid rgba(255,255,255,.12);border-radius:16px;padding:22px;text-align:center}}
h1{{margin:0 0 8px;font-size:19px;color:{color}}}p{{margin:0 0 14px;color:#A2B0C2;font-size:13.5px;line-height:1.5}}
a,button{{display:inline-block;padding:10px 16px;border-radius:10px;background:#6857F5;color:#fff;text-decoration:none;font-weight:700;border:0;cursor:pointer}}</style></head>
<body><div class="card"><h1>{_esc(title)}</h1><p>{_esc(msg)}</p><a href="/" id="backBtn">Quay lại OnLuyen Studio</a></div>
<script>
(function(){{
  var res={payload_json};
  if(res.ok && res.token){{
    try{{localStorage.setItem('onluyen.dashboard.auth_token',res.token);}}catch(e){{}}
    try{{if(window.opener && !window.opener.closed){{window.opener.postMessage({{type:'onluyen_google_auth',ok:true,token:res.token,user:res.user}},'*');}}}}catch(e){{}}
    if(res.source==='extension' || res.source==='widget' || res.source==='quizpeek'){{
      setTimeout(function(){{window.close();}},1200);
    }}else{{
      setTimeout(function(){{window.location.replace('/');}},700);
    }}
  }}else if(window.opener && !window.opener.closed){{
    try{{window.opener.postMessage({{type:'onluyen_google_auth',ok:false,message:res.message}},'*');}}catch(e){{}}
  }}
}})();
</script></body></html>"""
            handler._send(200 if ok else 400, body.encode("utf-8"), "text/html; charset=utf-8", extra_headers=[("Cache-Control", "no-store")])

        if err_param:
            _render_cb(False, f"Google từ chối cấp quyền: {err_param}")
            return True
        if not code_param or not state_info:
            _render_cb(False, "Phiên đăng nhập Google không hợp lệ hoặc đã hết hạn. Vui lòng thử lại.")
            return True
        try:
            profile = exchange_code_for_profile(
                code_param,
                redirect_uri=str(state_info.get("redirect_uri") or DEFAULT_REDIRECT_URI),
                config=ctx.config,
            )
            dev_id, ua, is_mob = client_context(handler)
            ok, msg, user = ctx.auth_service.login_with_google(
                google_sub=str(profile.get("sub") or ""),
                email=str(profile.get("email") or ""),
                name=str(profile.get("name") or ""),
                picture=str(profile.get("picture") or ""),
                client_device_id=dev_id,
                user_agent=ua,
                client_mobile=is_mob,
            )
            if not ok or not user:
                _render_cb(False, msg or "Không thể đăng nhập bằng Google.")
                return True
            src = str(state_info.get("source") or "web")
            tkt = str(state_info.get("ticket") or "")
            ret_origin = str(state_info.get("return_origin") or "").strip().rstrip("/")
            if tkt:
                store_ext_ticket(tkt, user["token"], user)
            hdr_cookie = f"onluyen_session={user['token']}; Path=/; Max-Age={30 * 86400}; SameSite=Lax; HttpOnly"
            payload_json = json.dumps(
                {"ok": True, "message": msg, "token": user["token"], "user": user, "source": src, "return_origin": ret_origin},
                ensure_ascii=False,
            )
            web_dest = f"{ret_origin}/#google_token={urllib.parse.quote(user['token'])}" if ret_origin else f"/#google_token={urllib.parse.quote(user['token'])}"
            if src in ("extension", "widget", "web_popup"):
                note = f"{msg} Tab này sẽ tự đóng — quay lại cửa sổ trước để tiếp tục."
            elif src == "quizpeek":
                note = f"{msg} Chạm nút bên dưới để quay lại ứng dụng QuizPeek."
            elif src == "android":
                note = f"{msg} Chạm nút bên dưới để quay lại ứng dụng OnLuyen Studio."
            else:
                note = f"{msg} Đang chuyển vào OnLuyen Studio…"
            android_href = f"onluyenstudio://auth?token={urllib.parse.quote(user['token'])}"
            quizpeek_href = "quizpeek://auth?ok=1"
            if src == "android":
                btn_href = android_href
                btn_label = "Quay lại ứng dụng OnLuyen Studio"
            elif src == "quizpeek":
                btn_href = quizpeek_href
                btn_label = "Quay lại ứng dụng QuizPeek"
            else:
                btn_href = web_dest
                btn_label = "Vào OnLuyen Studio"
            html_doc = f"""<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Đăng nhập Google thành công</title>
<style>body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#090D13;color:#F0F4F8;font-family:system-ui,sans-serif;padding:20px}}
.card{{max-width:420px;width:100%;background:#121824;border:1px solid rgba(255,255,255,.12);border-radius:16px;padding:22px;text-align:center}}
h1{{margin:0 0 8px;font-size:19px;color:#10B981}}p{{margin:0 0 14px;color:#A2B0C2;font-size:13.5px;line-height:1.5}}
a{{display:inline-block;padding:12px 18px;border-radius:12px;background:#6857F5;color:#fff;text-decoration:none;font-weight:700}}</style></head>
<body><div class="card"><h1>Đăng nhập Google thành công</h1><p>{_esc(note)}</p><a href="{_esc(btn_href)}" id="retBtn">{_esc(btn_label)}</a></div>
<script>
(function(){{
  var res={payload_json};
  var webDest={json.dumps(web_dest)};
  try{{localStorage.setItem('onluyen.dashboard.auth_token',res.token);}}catch(e){{}}
  var delivered=false;
  try{{
    if(window.opener && !window.opener.closed){{
      window.opener.postMessage({{type:'onluyen_google_auth',ok:true,token:res.token,user:res.user}},'*');
      delivered=true;
    }}
  }}catch(e){{}}
  if(res.source==='extension' || res.source==='widget' || (res.source==='web_popup' && delivered)){{
    setTimeout(function(){{window.close();}},600);
  }}else if(res.source==='quizpeek'){{
    setTimeout(function(){{window.location.href={json.dumps(quizpeek_href)};}},300);
  }}else if(res.source==='android'){{
    setTimeout(function(){{window.location.href={json.dumps(android_href)};}},300);
  }}else{{
    setTimeout(function(){{window.location.replace(webDest);}},450);
  }}
}})();
</script></body></html>"""
            handler._send(200, html_doc.encode("utf-8"), "text/html; charset=utf-8", extra_headers=[("Cache-Control", "no-store"), ("Set-Cookie", hdr_cookie)])
            return True
        except Exception as exc:
            _render_cb(False, str(exc))
            return True

    if path_only == "/discord/create-key":
        req_id = str((qs.get("req") or [""])[0])
        data = ctx.auth_service.load_auth()
        req_entry = next((r for r in data.get("key_requests", []) if r.get("id") == req_id), None)
        uname = req_entry.get("username", "") if req_entry else "Chưa xác định"
        body = (
            _read_template("discord_create_key.html")
            .replace("__REQ_ID__", _esc(req_id))
            .replace("__UNAME__", _esc(uname or "Chưa xác định"))
            .replace("__REQ_ID_JSON__", json.dumps(req_id))
        )
        handler._send(200, body.encode("utf-8"), "text/html; charset=utf-8")
        return True

    if path_only == "/discord/approve-device":
        req_id = str((qs.get("req") or [""])[0])
        data = ctx.auth_service.load_auth()
        dev_req = next((r for r in data.get("device_change_requests", []) if r.get("id") == req_id), None)
        uname = dev_req.get("username", "") if dev_req else "—"
        key_code = dev_req.get("key", "") if dev_req else "—"
        body = (
            _read_template("discord_approve_device.html")
            .replace("__REQ_ID__", _esc(req_id))
            .replace("__UNAME__", _esc(uname or "—"))
            .replace("__KEY_CODE__", _esc(key_code or "—"))
            .replace("__REQ_ID_JSON__", json.dumps(req_id))
        )
        handler._send(200, body.encode("utf-8"), "text/html; charset=utf-8")
        return True

    return False


def render_discord_qa_html(account: Any) -> str:
    if account is None:
        return (
            '<!doctype html><html lang="vi"><meta charset="utf-8">'
            '<body style="font-family:system-ui;padding:32px;background:#0f172a;color:#f8fafc">'
            "<h2>Không tìm thấy tài khoản.</h2></body></html>"
        )
    dname = clean(account.display_name or "") or f"Tài khoản {account.number}"
    gmail = clean(account.username or "") or "Chưa nhập Gmail"
    with account.lock:
        items = list(account.question_history)
    cards = []
    for q in reversed(items):
        qtext = _esc(q.get("question") or "")
        opts = _esc(q.get("options") or "")
        ans = _esc(q.get("answer") or ("(Đã bỏ qua)" if q.get("skipped") else "(Chưa có đáp án)"))
        num = _esc(q.get("number") or "?")
        kind = _esc(q.get("kind") or "")
        tm = _esc(q.get("time") or "")
        opts_html = f'<div class="o">{opts}</div>' if opts else ""
        cards.append(
            f'<article class="card"><div class="head"><strong>Câu {num} · {kind}</strong><small>{tm}</small></div>'
            f'<div class="q">{qtext}</div>{opts_html}<div class="a"><b>Đáp án:</b> {ans}</div></article>'
        )
    cards_html = "".join(cards) if cards else '<div class="empty">Chưa có câu hỏi / đáp án nào được lưu cho tài khoản này.</div>'
    return (
        _read_template("discord_qa.html")
        .replace("__NAME__", _esc(dname))
        .replace("__GMAIL__", _esc(gmail))
        .replace("__COUNT__", str(len(items)))
        .replace("__ACCOUNT_ID__", str(account.number))
        .replace("__CARDS__", cards_html)
    )


def render_discord_ping_html(account: Any, mention: str) -> str:
    if account is None:
        return (
            '<!doctype html><html lang="vi"><meta charset="utf-8">'
            '<body style="font-family:system-ui;padding:32px;background:#0f172a;color:#f8fafc">'
            "<h2>Không tìm thấy tài khoản.</h2></body></html>"
        )
    dname = clean(account.display_name or "") or f"Tài khoản {account.number}"
    gmail = clean(account.username or "") or "Chưa nhập Gmail"
    return (
        _read_template("discord_ping.html")
        .replace("__NAME__", _esc(dname))
        .replace("__GMAIL__", _esc(gmail))
        .replace("__MENTION__", _esc(mention))
        .replace("__ACCOUNT_ID__", str(account.number))
    )


def _catmull_svg(pts: list[tuple[float, float]]) -> str:
    if len(pts) < 2:
        return ""
    segs = [f"M{pts[0][0]:.1f},{pts[0][1]:.1f}"]
    for idx in range(len(pts) - 1):
        a = pts[idx - 1] if idx > 0 else pts[idx]
        b = pts[idx]
        c = pts[idx + 1]
        e = pts[idx + 2] if idx + 2 < len(pts) else c
        segs.append(
            f"C{b[0] + (c[0] - a[0]) / 6.0:.1f},{b[1] + (c[1] - a[1]) / 6.0:.1f} "
            f"{c[0] - (e[0] - b[0]) / 6.0:.1f},{c[1] - (e[1] - b[1]) / 6.0:.1f} {c[0]:.1f},{c[1]:.1f}"
        )
    return "".join(segs)


def render_account_chart_html(account: Any, account_id: int) -> str:
    if account is None:
        return '<!doctype html><meta charset="utf-8"><h1>Không tìm thấy tài khoản</h1>'
    snap = account.snapshot()
    name = clean(snap.get("display_name") or "") or f"Tài khoản #{account_id}"
    times = [item for item in (snap.get("question_times") or []) if isinstance(item, dict)][-12:]
    qmap = snap.get("question_map") or {}
    done = int(snap.get("completed_questions") or 0)
    total = int(snap.get("total_questions") or 0)
    remaining = max(0, total - done) if total else int(qmap.get("remaining") or 0)
    avg = (sum(float(item.get("seconds") or 0) for item in times) / len(times)) if times else 0.0

    answer_vals, transition_vals, speed_vals = [], [], []
    for item in times:
        total_s = float(item.get("seconds") or 0)
        ans_s = float(item.get("answer_seconds") or total_s or 0)
        trans_s = float(item.get("transition_seconds") or 0)
        answer_vals.append(max(0.1, ans_s))
        transition_vals.append(max(0.0, trans_s))
        speed_vals.append(max(0.1, 60.0 / max(1.0, ans_s)))

    n_pts = len(times)
    totals = [answer_vals[i] + transition_vals[i] for i in range(n_pts)]
    max_time = max(totals + [1.0])
    max_speed = max(speed_vals + [1.0])
    width, height, pad, right_pad, chart_h = 960, 380, 58, 62, 260
    chart_w = width - pad - right_pad

    def cx(idx: int) -> float:
        return pad + (chart_w * idx / max(1, n_pts - 1)) if n_pts > 1 else float(pad)

    def cy_t(val: float) -> float:
        return pad + chart_h - (chart_h * val / max_time)

    def cy_s(val: float) -> float:
        return pad + chart_h - (chart_h * val / max_speed)

    def area_poly(low: list[float], high: list[float], color: str, label: str) -> str:
        if n_pts < 2:
            return ""
        top = " ".join(f"{cx(i):.1f},{cy_t(high[i]):.1f}" for i in range(n_pts))
        bot = " ".join(f"{cx(i):.1f},{cy_t(low[i]):.1f}" for i in range(n_pts - 1, -1, -1))
        return f'<polygon points="{top} {bot}" fill="{color}" fill-opacity="0.9" stroke="none"><title>{_esc(label)}</title></polygon>'

    svg_parts = [
        '<defs><linearGradient id="u047PgFill" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#B7A4FF" stop-opacity="0.32"/>'
        '<stop offset="1" stop-color="#B7A4FF" stop-opacity="0"/></linearGradient></defs>'
    ]
    for tick in range(6):
        secs = max_time * tick / 5.0
        y = cy_t(secs)
        svg_parts.append(f'<line x1="{pad}" y1="{y:.1f}" x2="{width - right_pad}" y2="{y:.1f}" stroke="rgba(255,255,255,0.09)" stroke-dasharray="3 5" stroke-width="1"/>')
        svg_parts.append(f'<text x="{pad - 8}" y="{y + 4:.1f}" font-size="11" fill="rgba(244,240,232,0.58)" text-anchor="end">{secs:.0f}</text>')
        svg_parts.append(f'<text x="{width - right_pad + 10}" y="{y + 4:.1f}" font-size="11" fill="#B7A4FF" text-anchor="start">{max_speed * tick / 5.0:.0f}</text>')

    svg_parts.append(area_poly([0.0] * n_pts, answer_vals, "rgba(125,180,255,0.45)", "Thời gian làm bài (giây)"))
    svg_parts.append(area_poly(answer_vals, totals, "rgba(255,178,107,0.45)", "Thời gian chuyển câu (giây)"))
    if n_pts >= 2:
        pts = [(cx(i), cy_s(speed_vals[i])) for i in range(n_pts)]
        d_curve = _catmull_svg(pts)
        area_d = f"{d_curve}L{pts[-1][0]:.1f},{height - pad:.1f} L{pts[0][0]:.1f},{height - pad:.1f} Z"
        svg_parts.append(f'<path d="{area_d}" fill="url(#u047PgFill)"/>')
        svg_parts.append(f'<path d="{d_curve}" fill="none" stroke="#B7A4FF" stroke-width="2.8" stroke-linejoin="round" stroke-linecap="round"/>')
        for idx, pt in enumerate(pts):
            is_last = idx == n_pts - 1
            if is_last:
                svg_parts.append(f'<circle cx="{pt[0]:.1f}" cy="{pt[1]:.1f}" r="10" fill="#B7A4FF" opacity="0.22"/>')
            svg_parts.append(
                f'<circle cx="{pt[0]:.1f}" cy="{pt[1]:.1f}" r="{5.5 if is_last else 3.2:.1f}" '
                f'fill="{"#13141C" if is_last else "#B7A4FF"}" stroke="#B7A4FF" stroke-width="2.5">'
                f"<title>T{idx + 1}: làm {answer_vals[idx]:.1f}s · chuyển {transition_vals[idx]:.1f}s · {speed_vals[idx]:.1f} câu/phút</title></circle>"
            )
    else:
        svg_parts.append(f'<text x="{width // 2}" y="{height // 2}" font-size="14" fill="#7d5a52" text-anchor="middle">Chưa đủ dữ liệu (cần ít nhất 2 câu)</text>')

    chips = [
        f'<span style="display:inline-block;min-width:26px;text-align:center;margin:2px;padding:3px 5px;border-radius:6px;background:{"#16A34A" if str(it.get("state")) == "done" else ("#F59E0B" if str(it.get("state")) == "current" else "#64748B")};color:#fff;font-size:11px">{_esc(it.get("n"))}</span>'
        for it in (qmap.get("items") or [])[:150]
    ]
    avg_ans = (sum(answer_vals) / n_pts) if n_pts else 0.0
    avg_tr = (sum(transition_vals) / n_pts) if n_pts else 0.0
    avg_spd = (sum(speed_vals) / n_pts) if n_pts else 0.0
    score = snap.get("score") or compute_account_score(getattr(account, "question_history", []) or [], total_questions=total)
    mcq_s, tf_s, short_s = score.get("mcq") or {}, score.get("truefalse") or {}, score.get("short") or {}
    score_10_str = f"{score['score_10']:.2f}/10" if score.get("score_10") is not None else "—"
    score_raw_str = f"{score.get('earned_points') or 0.0:.2f} / {score.get('max_points') or 0.0:.2f}đ" if (score.get("max_points") or 0) > 0 else "0.00đ"
    score_chips = []
    for pq in score.get("per_question") or []:
        st = pq.get("status")
        bg = "#16A34A" if st == "correct" else ("#D97706" if st == "partial" else ("#DC2626" if st == "wrong" else "#64748B"))
        lbl = "bỏ qua" if st == "skipped" else f"+{float(pq.get('points') or 0):.2f}đ"
        k_lbl = "Đ/S" if pq.get("kind") == "truefalse" else ("TN" if pq.get("kind") == "mcq" else "TL")
        score_chips.append(f'<span style="display:inline-block;margin:2px;padding:3px 7px;border-radius:6px;background:{bg};color:#fff;font-size:11px">Câu {_esc(pq.get("number") or "?")} ({k_lbl}): {_esc(lbl)}</span>')

    chips_html = "".join(score_chips) if score_chips else '<span class="muted">Chưa có câu hỏi nào được chấm điểm.</span>'
    score_panel = (
        '<div class="scorePanel"><div class="scoreGrid">'
        f'<div class="scoreCell"><small>Phần I · Trắc nghiệm (0.25đ/câu)</small><b>{int(mcq_s.get("correct") or 0)}/{int(mcq_s.get("count") or 0)} câu · {float(mcq_s.get("points") or 0):.2f}/{float(mcq_s.get("max_points") or 0):.2f}đ</b></div>'
        f'<div class="scoreCell"><small>Phần II · Đúng / Sai (0.1 / 0.25 / 0.5 / 1.0đ)</small><b>{int(tf_s.get("correct_full") or 0)}/{int(tf_s.get("count") or 0)} câu ({int(tf_s.get("items_correct") or 0)}/{int(tf_s.get("count") or 0) * 4} ý) · {float(tf_s.get("points") or 0):.2f}/{float(tf_s.get("max_points") or 0):.2f}đ</b></div>'
        f'<div class="scoreCell"><small>Phần III · Tự luận / Ngắn (0.25đ/câu)</small><b>{int(short_s.get("correct") or 0)}/{int(short_s.get("count") or 0)} câu · {float(short_s.get("points") or 0):.2f}/{float(short_s.get("max_points") or 0):.2f}đ</b></div>'
        "</div>"
        f'<p class="muted" style="margin:8px 0 6px">Quy tắc Bộ GD&amp;ĐT 2025: Trắc nghiệm +0.25đ/câu · Đúng/Sai (1 ý = 0.1đ, 2 ý = 0.25đ, 3 ý = 0.5đ, 4 ý = 1.0đ) · Bỏ qua: {int(score.get("skipped_count") or 0)} câu</p>'
        f"<div>{chips_html}</div></div>"
    )
    chart_svg = (
        f'<p class="chartSummary">Trung bình: làm {avg_ans:.1f}s · chuyển {avg_tr:.1f}s · {avg_spd:.1f} câu/phút</p>'
        '<div class="legend"><span><i style="background:#7ea6e8"></i>Thời gian làm bài (giây)</span>'
        '<span><i style="background:#f2c46d"></i>Thời gian chuyển câu (giây)</span>'
        '<span><i style="background:#8b5cf6"></i>Tốc độ (câu/phút)</span></div>'
        f'<svg viewBox="0 0 {width} {height}" width="100%" height="auto" role="img">{"".join(svg_parts)}</svg>'
    )
    return (
        _read_template("account_chart.html")
        .replace("__NAME__", _esc(name))
        .replace("__ACCOUNT_ID__", str(account_id))
        .replace("__NOW_STR__", time.strftime("%H:%M:%S %d/%m/%Y"))
        .replace("__DONE__", str(done))
        .replace("__TOTAL__", str(total))
        .replace("__REMAINING__", str(remaining))
        .replace("__AVG_SEC__", f"{avg:.1f}")
        .replace("__CURRENT_Q__", _esc(snap.get("current_question") or "—"))
        .replace("__SCORE_10__", _esc(score_10_str))
        .replace("__SCORE_RAW__", _esc(score_raw_str))
        .replace("__CHART_SVG__", chart_svg)
        .replace("__SCORE_PANEL__", score_panel)
        .replace("__CHIPS__", "".join(chips))
        .replace("__UPDATED_AT__", _esc("Cập nhật: " + str(qmap.get("updated_at") or "—")))
    )
