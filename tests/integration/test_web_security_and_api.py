"""Integration tests for Web HTTP/1.1 server, RBAC, rate limits, exports, SSE, and static assets."""

from __future__ import annotations

import gzip
import http.client
import json
import time
from pathlib import Path

import pytest

from onluyen.app import build_app_context
from onluyen.utils.paths import build_paths
from onluyen.web.server import DashboardServer


def _http(
    port: int,
    method: str,
    path: str,
    body: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    hdrs = dict(headers or {})
    raw_body = None
    if body is not None:
        raw_body = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
        hdrs.setdefault("Content-Length", str(len(raw_body)))
    try:
        conn.request(method, path, body=raw_body, headers=hdrs)
        resp = conn.getresponse()
        data = resp.read()
        resp_hdrs = {k.lower(): v for k, v in resp.getheaders()}
        if resp_hdrs.get("content-encoding") == "gzip":
            data = gzip.decompress(data)
        return resp.status, resp_hdrs, data
    finally:
        conn.close()


@pytest.fixture
def web_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ONLUYEN_DISABLE_DISCORD", "1")
    paths = build_paths(root=tmp_path)
    ctx = build_app_context(paths=paths, enable_discord=False)
    ctx.config.save_api_key_file("gemini", "AIzaSyTestSecretKey12345")
    ctx.config.update({"dynamic_key_secret": "DYN-TEST-SECRET", "lan_access_enabled": True, "lan_access_pin": "PinSecret123"})
    ctx.auth_service.admin_reset_password("admin", "AdminTestPass!123")
    from onluyen.auth.passwords import hash_admin_pin
    ctx.config.set_secret("admin_pin_hash", hash_admin_pin("012011"))
    srv = DashboardServer("127.0.0.1", 0, ctx)
    srv.start(daemon=True)
    yield srv, ctx
    srv.shutdown(timeout=3.0)


def test_security_headers_and_static_serving(web_env):
    srv, _ = web_env
    code, hdrs, body = _http(srv.port, "GET", "/", headers={"Accept-Encoding": "gzip"})
    assert code == 200
    assert hdrs.get("x-content-type-options") == "nosniff"
    assert hdrs.get("x-frame-options") == "SAMEORIGIN"
    assert "script-src 'self'" in (hdrs.get("content-security-policy") or "")
    assert hdrs.get("content-encoding") == "gzip"
    assert b"OnLuyen Studio" in body

    c2, h2, css = _http(srv.port, "GET", "/static/css/tokens.css", headers={"Accept-Encoding": "gzip"})
    assert c2 == 200
    assert "text/css" in (h2.get("content-type") or "")
    assert b"--ux-accent" in css

    c_bad, _, _ = _http(srv.port, "GET", "/static/../app.py")
    assert c_bad in (403, 404)

    c_hp, _, hp = _http(srv.port, "GET", "/health")
    assert c_hp == 200 and json.loads(hp)["ok"] is True

    c_ai, _, ai_raw = _http(srv.port, "GET", "/api/access-info")
    assert c_ai == 200 and "browser_supported" in json.loads(ai_raw)


def test_unauthenticated_locked_endpoints_rejected(web_env):
    srv, _ = web_env
    locked_gets = [
        "/api/state",
        "/api/credentials",
        "/api/questions/1",
        "/api/settings",
        "/api/settings/export",
        "/api/update/status",
        "/api/admin/keys",
        "/api/admin/export-excel",
        "/api/events",
    ]
    for path in locked_gets:
        code, _, data = _http(srv.port, "GET", path)
        assert code == 401, f"{path} returned {code}: {data}"

    locked_posts = [
        ("/api/credentials", {"credentials": {}}),
        ("/api/add-account", {}),
        ("/api/delete-accounts", {"empty_only": True}),
        ("/api/update/check", {}),
        ("/api/update/apply", {}),
        ("/api/start", {"id": 1}),
        ("/api/restart", {"id": 1}),
        ("/api/restart-all", {"accounts": []}),
    ]
    for path, payload in locked_posts:
        code, _, data = _http(srv.port, "POST", path, payload)
        assert code == 401, f"POST {path} returned {code}: {data}"


def test_rbac_license_and_export_pin_enforcement(web_env):
    srv, ctx = web_env

    # Register normal user (unlicensed initially)
    code, _, reg_raw = _http(srv.port, "POST", "/api/auth/register", {"username": "student1", "password": "Password123!"})
    assert code == 200
    tok = json.loads(reg_raw)["token"]
    u_hdrs = {"Authorization": f"Bearer {tok}"}

    # Unlicensed user blocked from licensed routes with 403
    c_state, _, d_state = _http(srv.port, "GET", "/api/state", headers=u_hdrs)
    assert c_state == 403 and json.loads(d_state)["code"] == "license_required"

    # Admin login
    c_adm, _, adm_raw = _http(srv.port, "POST", "/api/auth/login", {"username": "admin", "password": "AdminTestPass!123"})
    assert c_adm == 200
    adm_tok = json.loads(adm_raw)["token"]
    adm_hdrs = {"Authorization": f"Bearer {adm_tok}"}

    # Non-admin blocked from /api/settings/export even if authenticated
    dyn_key = ctx.auth_service.get_dynamic_key()["key"]
    c_act, _, _ = _http(srv.port, "POST", "/api/license/activate", {"key": dyn_key}, headers=u_hdrs)
    assert c_act == 200

    # Licensed user now accesses /api/state & /api/add-account, still blocked from /api/settings/export
    assert _http(srv.port, "GET", "/api/state", headers=u_hdrs)[0] == 200
    assert _http(srv.port, "POST", "/api/add-account", {}, headers=u_hdrs)[0] == 200
    assert _http(srv.port, "GET", "/api/settings/export", headers=u_hdrs)[0] == 403

    # Admin export omits secrets by default
    c_exp, _, exp_raw = _http(srv.port, "GET", "/api/settings/export", headers=adm_hdrs)
    assert c_exp == 200
    exp = json.loads(exp_raw)
    assert exp["secrets_included"] is False
    assert exp["gemini_api_key"] == ""

    # Include secrets with wrong PIN -> 403; with valid Admin PIN ("012011") -> 200
    assert _http(srv.port, "GET", "/api/settings/export?include_secrets=1&pin=wrong", headers=adm_hdrs)[0] == 403
    c_sec, _, sec_raw = _http(srv.port, "GET", "/api/settings/export?include_secrets=1&pin=012011", headers=adm_hdrs)
    assert c_sec == 200
    sec_data = json.loads(sec_raw)
    assert sec_data["secrets_included"] is True
    assert sec_data["gemini_api_key"] == "AIzaSyTestSecretKey12345"


def test_login_and_pin_rate_limiting(web_env):
    srv, _ = web_env
    # Exhaust login attempts (>10)
    statuses = []
    for _ in range(12):
        code, _, _ = _http(srv.port, "POST", "/api/auth/login", {"username": "admin", "password": "wrong"})
        statuses.append(code)
    assert 401 in statuses and 429 in statuses

    # Exhaust PIN attempts (>6) from mock remote check (loopback is_remote_client=False returns 403; check limiter increments!)
    pin_codes = []
    for _ in range(8):
        code, _, _ = _http(srv.port, "POST", "/api/verify-access", {"pin": "badpin"})
        pin_codes.append(code)
    assert 403 in pin_codes and 429 in pin_codes


def test_sse_events_and_public_token_isolation(web_env):
    srv, ctx = web_env
    _, _, adm_raw = _http(srv.port, "POST", "/api/auth/login", {"username": "admin", "password": "AdminTestPass!123"})
    adm_tok = json.loads(adm_raw)["token"]
    adm_hdrs = {"Authorization": f"Bearer {adm_tok}"}

    # Public link minting & isolation
    c_pl, _, pl_raw = _http(srv.port, "GET", "/api/public-link?id=1", headers=adm_hdrs)
    assert c_pl == 200
    pub_path = json.loads(pl_raw)["path"]
    assert pub_path.startswith("/a/")
    tok = pub_path.split("/")[-1]
    c_pub, _, pub_raw = _http(srv.port, "GET", f"/api/a/{tok}/state")
    assert c_pub == 200 and json.loads(pub_raw)["id"] == 1
    assert _http(srv.port, "GET", "/api/a/invalid_token_value_12345/state")[0] == 404

    # SSE stream emits initial `event: state`
    conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=4)
    try:
        conn.request("GET", f"/api/events?token={adm_tok}")
        resp = conn.getresponse()
        assert resp.status == 200
        assert "text/event-stream" in (resp.getheader("Content-Type") or "")
        lines = []
        deadline = time.monotonic() + 2.5
        while time.monotonic() < deadline:
            ln = resp.fp.readline().decode("utf-8", errors="ignore")
            lines.append(ln)
            if ln.startswith("data: "):
                break
        data_line = next((row for row in lines if row.startswith("data: ")), "")
        assert data_line
        payload = json.loads(data_line[6:])
        assert isinstance(payload.get("accounts"), list)
    finally:
        conn.close()


def test_google_oauth_routes_and_extension_origin(web_env, monkeypatch: pytest.MonkeyPatch):
    srv, _ = web_env

    # 1. Get Google OAuth consent URL with source=widget & ticket
    c_u, _, raw_u = _http(srv.port, "GET", "/api/auth/google/url?source=widget&ticket=ext_ticket_12345")
    assert c_u == 200
    data_u = json.loads(raw_u)
    assert data_u["ok"] is True
    assert "state=" in data_u["url"]
    state = data_u["state"]

    # 2. Simulate Google callback with mocked code exchange
    import onluyen.auth.google_oauth as goauth
    import onluyen.web.routes_pages as rpages

    def fake_exchange(code, redirect_uri="", config=None):
        return {
            "sub": "google_sub_999",
            "email": "ext.student@gmail.com",
            "name": "Ext Student",
            "picture": "",
        }
    monkeypatch.setattr(goauth, "exchange_code_for_profile", fake_exchange)
    monkeypatch.setattr(rpages, "exchange_code_for_profile", fake_exchange)
    c_cb, _, raw_cb = _http(srv.port, "GET", f"/auth/google/callback?code=fake_code&state={state}")
    assert c_cb == 200
    assert b"ext.student" in raw_cb

    # 3. Extension polls ticket once and receives session token + user
    c_poll, _, raw_poll = _http(srv.port, "GET", "/api/auth/google/poll?ticket=ext_ticket_12345")
    assert c_poll == 200
    poll_data = json.loads(raw_poll)
    assert poll_data["ready"] is True and poll_data["user"]["username"] == "ext.student"

    c_poll2, _, raw_poll2 = _http(srv.port, "GET", "/api/auth/google/poll?ticket=ext_ticket_12345")
    assert c_poll2 == 200 and json.loads(raw_poll2)["ready"] is False

    # 4. Extension Origin POST /api/auth/register + /api/auth/login allowed on loopback
    c_ext, _, raw_ext = _http(
        srv.port,
        "POST",
        "/api/auth/register",
        {"username": "extplain1", "password": "Password123!"},
        headers={"Origin": "chrome-extension://abcdefghijklmnop"},
    )
    assert c_ext == 200 and json.loads(raw_ext)["ok"] is True


def test_support_endpoint_with_discord_client_dict_response(web_env, monkeypatch: pytest.MonkeyPatch):
    srv, ctx = web_env
    monkeypatch.delenv("ONLUYEN_DISABLE_DISCORD", raising=False)
    ctx.config.update({"discord_channels": {"hotro": "100000000000000011"}})
    monkeypatch.setattr(ctx.discord_client, "token", lambda: "fake.bot.token")
    calls: list[tuple[str, str]] = []

    def _fake_request(method: str, path: str, payload=None, bot_token: str = "", timeout: float = 12.0):
        calls.append((method, path))
        return {"id": "msg_support_1"}

    monkeypatch.setattr(ctx.discord_client, "request", _fake_request)
    code, _, raw = _http(srv.port, "POST", "/api/support", {"username": "tester", "message": "Help test message"})
    assert code == 200
    body = json.loads(raw)
    assert body["ok"] is True
    assert "Discord" in body["message"]
    assert calls == [("POST", "/channels/100000000000000011/messages")]
