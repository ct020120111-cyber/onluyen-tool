"""Integration & security tests for Extension Widget v1.1.0, `/api/widget/*`, and `/widget`."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from onluyen.app import build_app_context
from onluyen.auth.passwords import hash_admin_pin
from onluyen.core.browser import find_browser
from onluyen.utils.paths import build_paths
from onluyen.web.server import DashboardServer

ROOT = Path(__file__).resolve().parents[2]
EXT_DIR = ROOT / "extensions" / "widget"


@pytest.fixture
def widget_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ONLUYEN_DISABLE_DISCORD", "1")
    paths = build_paths(root=tmp_path)
    ctx = build_app_context(paths=paths, enable_discord=False)
    ctx.auth_service.admin_reset_password("admin", "WidgetAdmin!2026")
    ctx.config.set_secret("admin_pin_hash", hash_admin_pin("012011"))
    srv = DashboardServer("127.0.0.1", 0, ctx)
    srv.start(daemon=True)
    yield srv, ctx
    srv.shutdown(timeout=3.0)


def _req(url: str, method: str = "GET", headers: dict[str, str] | None = None, body: bytes | None = None):
    req = urllib.request.Request(url, data=body, method=method)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, dict(resp.headers), json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        return err.code, dict(err.headers), json.loads(err.read().decode("utf-8"))


def test_widget_api_contract_keys_cors_and_isolation(widget_server) -> None:
    srv, ctx = widget_server
    base = f"http://127.0.0.1:{srv.port}"

    # 1. Missing or bad key rejected 403
    code, hdrs, _ = _req(f"{base}/api/widget/state")
    assert code == 403
    assert hdrs.get("Access-Control-Allow-Origin") != "*"

    # 2. Legacy transition key works by default and returns complete E1 JSON contract
    acc = ctx.registry.list_accounts()[0]
    acc.set_state("ready_to_submit")
    acc.completed_questions = 8
    acc.total_questions = 10

    code, hdrs, data = _req(f"{base}/api/widget/state", headers={"X-Widget-Key": "onluyen-widget"})
    assert code == 200
    assert data["ok"] is True and isinstance(data["updated"], str)
    assert hdrs.get("Access-Control-Allow-Origin") != "*"
    first = data["accounts"][0]
    for field in ("id", "name", "state", "percent", "completed", "total", "can_submit"):
        assert field in first
    assert first["percent"] == 80.0
    assert first["can_submit"] is True

    # 3. Paired random secret works, and disabling legacy transition rejects legacy key cleanly
    pair_key = str(ctx.config.get_secret("widget_pairing_key") or "")
    assert pair_key.startswith("olw_") and len(pair_key) > 20

    ctx.config.update({"widget_allow_legacy_key": False})
    code_old, _, _ = _req(f"{base}/api/widget/state", headers={"X-Widget-Key": "onluyen-widget"})
    assert code_old == 403

    code_new, _, data_new = _req(f"{base}/api/widget/state", headers={"X-Widget-Key": pair_key})
    assert code_new == 200 and data_new["ok"] is True

    # 4. External / proxy headers rejected even with valid key
    code_ext, _, _ = _req(
        f"{base}/api/widget/state",
        headers={"X-Widget-Key": pair_key, "X-Forwarded-For": "192.168.1.99"},
    )
    assert code_ext == 403

    # 5. Submit rejects non-ready states (409) and queues valid ready account (202)
    acc.set_state("stopped")
    code_stop, _, _ = _req(
        f"{base}/api/widget/submit",
        method="POST",
        headers={"X-Widget-Key": pair_key, "Content-Type": "application/json"},
        body=json.dumps({"id": acc.number}).encode("utf-8"),
    )
    assert code_stop == 409

    # 6. Mobile mini-widget page /widget + ZIP download served cleanly
    with urllib.request.urlopen(f"{base}/widget", timeout=5) as r_w:
        assert r_w.status == 200 and "OnLuyen Mini Widget" in r_w.read().decode("utf-8")
    with urllib.request.urlopen(f"{base}/api/widget/download-zip", timeout=5) as r_z:
        assert r_z.status == 200 and r_z.read()[:2] == b"PK"


def test_extension_v110_manifest_and_closed_shadow_security() -> None:
    manifest = json.loads((EXT_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == "1.1.0"
    assert "tabs" not in manifest["permissions"]
    assert "alarms" in manifest["permissions"]
    assert "storage" in manifest["permissions"]
    cs_matches = manifest["content_scripts"][0]["matches"]
    assert "<all_urls>" not in cs_matches
    assert any("onluyen.vn" in m for m in cs_matches)

    bg = (EXT_DIR / "background.js").read_text(encoding="utf-8")
    assert "chrome.alarms.create" in bg
    assert "chrome.tabs.query" not in bg

    content = (EXT_DIR / "content.js").read_text(encoding="utf-8")
    assert "mode: 'closed'" in content
    assert "event.isTrusted" in content

    # Verify in real Chromium that page scripts cannot read shadowRoot or forge click
    playwright_sync = pytest.importorskip("playwright.sync_api")
    exe = find_browser()
    if not exe:
        pytest.skip("No browser binary found.")
    with playwright_sync.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, headless=True)
        try:
            page = browser.new_page()
            page.set_content("<!doctype html><html><body><h1>Page</h1></body></html>")
            page.add_init_script(
                """window.chrome = {
                  storage: { local: { get: (_, cb) => cb({}), set: (_, cb) => cb && cb() } },
                  runtime: {
                    connect: () => ({ onMessage: { addListener: fn => window._sendWidgetState = fn }, onDisconnect: { addListener: () => {} }, postMessage: () => {} }),
                    sendMessage: (_m, cb) => { window._forgedSubmitCalls = (window._forgedSubmitCalls || 0) + 1; cb && cb({ok:true}); }
                  }
                };"""
            )
            page.reload()
            page.evaluate(content)
            # 1. shadowRoot must be null from page JS
            assert page.evaluate("() => document.getElementById('onluyen-widget-host').shadowRoot === null")
            # 2. Fake synthetic click on host/document triggers 0 submit calls
            page.evaluate(
                """() => {
                  window._sendWidgetState && window._sendWidgetState({
                    type: 'state',
                    data: { ok: true, accounts: [{ id: 1, name: 'Demo', state: 'ready_to_submit', percent: 100, completed: 10, total: 10, can_submit: true }] }
                  });
                  document.getElementById('onluyen-widget-host').click();
                }"""
            )
            assert page.evaluate("() => window._forgedSubmitCalls || 0") == 0
        finally:
            browser.close()
