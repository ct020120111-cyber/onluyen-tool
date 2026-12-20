"""Playwright real-browser E2E UI, responsive mobile, and Sandbox `--disable-gpu` tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from onluyen.app import build_app_context
from onluyen.auth.passwords import hash_admin_pin
from onluyen.core.browser import find_browser
from onluyen.utils.paths import build_paths
from onluyen.web.server import DashboardServer

playwright_sync = pytest.importorskip("playwright.sync_api")


def _browser_exe() -> str:
    exe = find_browser()
    if not exe:
        pytest.skip("No local Chrome/Edge/Chromium binary found for E2E test.")
    return exe


@pytest.fixture
def live_ui_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ONLUYEN_DISABLE_DISCORD", "1")
    paths = build_paths(root=tmp_path)
    ctx = build_app_context(paths=paths, enable_discord=False)
    ctx.auth_service.admin_reset_password("admin", "AdminUiPass!2026")
    ctx.config.set_secret("admin_pin_hash", hash_admin_pin("012011"))
    srv = DashboardServer("127.0.0.1", 0, ctx)
    srv.start(daemon=True)
    yield srv, ctx
    srv.shutdown(timeout=3.0)


def test_desktop_responsive_workflows_and_zero_console_errors(live_ui_server):
    srv, _ = live_ui_server
    url = f"http://127.0.0.1:{srv.port}/"
    console_errors: list[str] = []
    page_errors: list[str] = []

    with playwright_sync.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=_browser_exe(), headless=True)
        try:
            ctx = browser.new_context(viewport={"width": 1280, "height": 800})
            page = ctx.new_page()
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            page.goto(url, wait_until="domcontentloaded")
            page.wait_for_selector("#authTabLogin")

            # Login <-> Register slide & 3-step #063 progression
            page.click("#authTabRegister")
            assert "is-active" in (page.get_attribute("#registerForm", "class") or "")
            assert page.get_attribute("#authTabRegister", "aria-selected") == "true"
            page.fill("#regUsername", "u063student")
            page.click("#registerSubmitBtn")
            page.wait_for_selector('#u063Stage .u063-q[data-step="1"]:not(.wait)')
            page.fill("#regEmail", "u063student@example.com")
            page.click("#registerSubmitBtn")
            page.wait_for_selector('#u063Stage .u063-q[data-step="2"]:not(.wait)')
            assert page.locator("#u063Chips .u063-chip").count() == 2

            page.click("#authTabLogin")
            assert "is-active" in (page.get_attribute("#loginForm", "class") or "")
            assert page.get_attribute("#authTabLogin", "aria-selected") == "true"

            # Verify active tab hover maintains readable contrast (no black-on-black / white-on-white)
            page.hover("#authTabLogin")
            page.wait_for_timeout(120)
            active_color = page.evaluate("() => getComputedStyle(document.querySelector('#authTabLogin')).color")
            pill_bg = page.evaluate("() => getComputedStyle(document.querySelector('#authTabsPill')).backgroundColor")
            assert active_color != pill_bg, f"Active tab text {active_color} matches pill bg {pill_bg}"

            # Verify EN i18n translates saved/caps/divider/google strings
            page.select_option("#authLangSelect", "en")
            assert page.inner_text("#lblOrGoogleLogin").strip() == "OR"
            assert page.inner_text("#authCapsWarn").strip() == "Caps Lock is on"
            page.select_option("#authLangSelect", "vi")

            # Verify Google OAuth button resets immediately when popup closes without signing in
            page.evaluate("() => { window._origOpen = window.open; window.open = () => ({ closed: true, close(){} }); }")
            page.click("#googleAuthLoginBtn")
            page.wait_for_timeout(2400)
            assert not page.locator("#googleAuthLoginBtn").evaluate("el => el.classList.contains('is-busy')"), "Google button stuck in is-busy after popup closed!"
            page.evaluate("() => { window.open = window._origOpen; }")

            # Verify /api/auth/me is NOT spammed while sitting on login gate
            me_hits = []
            page.on("request", lambda r: me_hits.append(r.url) if "/api/auth/me" in r.url else None)
            page.wait_for_timeout(1000)
            assert not me_hits, f"Unexpected /api/auth/me polling while logged out: {me_hits}"

            # Real login
            page.fill("#authUsername", "admin")
            page.fill("#authPassword", "AdminUiPass!2026")
            page.click("#authSubmitBtn")
            page.wait_for_function("() => !document.body.classList.contains('auth-locked')", timeout=5000)

            # Switch dashboard tabs + u047 stats chart + compact dock + theme toggle
            for tab in ("accounts", "logs", "questions", "stats", "settings", "overview"):
                page.click(f'.tabBtn[data-tab="{tab}"]')
                assert page.locator(f"#view-{tab}").evaluate("el => el.classList.contains('active')")

            page.click('.tabBtn[data-tab="stats"]')
            page.wait_for_selector(".u047-card")
            page.locator('.u047-card .u047-opt[data-u047-m="score"]').first.click()
            assert page.locator('.u047-card .u047-opt[data-u047-m="score"]').first.get_attribute("aria-checked") == "true"

            page.click("#dockExpand")
            assert page.locator("#wrap").evaluate("el => el.classList.contains('compact')")
            page.click("#compactExpand")
            assert not page.locator("#wrap").evaluate("el => el.classList.contains('compact')")

            page.click("#themeToggle")
            assert page.evaluate("() => document.documentElement.dataset.theme") == "dark"
            page.click("#themeToggle")
            assert page.evaluate("() => document.documentElement.dataset.theme") == "light"

            # Check zero horizontal overflow at tablet and mobile viewports
            for w, h in ((768, 1024), (390, 844), (360, 780)):
                page.set_viewport_size({"width": w, "height": h})
                page.wait_for_timeout(120)
                overflow = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
                assert overflow <= 1, f"Horizontal overflow {overflow}px at {w}x{h}"

            assert not console_errors, f"Console errors: {console_errors}"
            assert not page_errors, f"Page errors: {page_errors}"
        finally:
            browser.close()


def test_sandbox_disable_gpu_activates_lite_fx_automatically(live_ui_server):
    srv, _ = live_ui_server
    url = f"http://127.0.0.1:{srv.port}/"

    with playwright_sync.sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=_browser_exe(),
            headless=True,
            args=["--disable-gpu", "--use-gl=angle", "--use-angle=swiftshader-webgl"],
        )
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.goto(url, wait_until="domcontentloaded")
            page.wait_for_timeout(300)
            has_lite = page.evaluate("() => document.documentElement.classList.contains('lite-fx')")
            dbg = page.evaluate("() => window.__fxDebug ? window.__fxDebug() : null")
            assert dbg is not None
            assert has_lite is True, f"Expected lite-fx=True in --disable-gpu SwiftShader env, got dbg={dbg}"
        finally:
            browser.close()
