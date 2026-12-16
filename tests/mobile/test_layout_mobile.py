"""Strict element-level Playwright mobile UI tests (zero overflow masking, zero float overlap, >=44px touch)."""

from __future__ import annotations

from pathlib import Path

import pytest

from onluyen.app import build_app_context
from onluyen.auth.passwords import hash_admin_pin
from onluyen.core.browser import find_browser
from onluyen.utils.paths import build_paths
from onluyen.web.server import DashboardServer

playwright_sync = pytest.importorskip("playwright.sync_api")

SHOT_AFTER_DIR = Path(__file__).resolve().parent / "screenshots" / "after"

MOBILE_AUDIT_JS = """(opts) => {
  const w = document.documentElement.clientWidth;
  const h = document.documentElement.clientHeight;
  const overflows = [];
  const touchFails = [];
  const fontFails = [];
  const labelClipFails = [];

  function isHiddenOrScrollAncestor(el) {
    let cur = el.parentElement;
    while (cur && cur !== document.body) {
      if (cur.hasAttribute('data-scroll-x')) return true;
      const pcs = getComputedStyle(cur);
      if (pcs.display === 'none' || pcs.visibility === 'hidden' || pcs.opacity === '0') return true;
      cur = cur.parentElement;
    }
    return false;
  }

  document.querySelectorAll('body *').forEach(el => {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || Number(cs.opacity) === 0) return;
    if (isHiddenOrScrollAncestor(el)) return;
    const r = el.getBoundingClientRect();
    if (r.width <= 0.5 || r.height <= 0.5) return;

    if (r.right > w + 1.5 || r.left < -1.5) {
      overflows.push({
        el: el.tagName + (el.id ? '#' + el.id : '') + '.' + String(el.className || '').slice(0, 35),
        left: Math.round(r.left),
        right: Math.round(r.right),
        w: Math.round(r.width),
        viewW: w,
      });
    }
  });

  if (opts && opts.checkTouchAndFonts && w <= 768) {
    document.querySelectorAll('button, a, [role=button], input, select, textarea').forEach(el => {
      if (el.disabled || el.type === 'checkbox' || el.type === 'color' || el.type === 'file') return;
      if (el.classList.contains('ux-sel-native')) return;
      const cs = getComputedStyle(el);
      if (cs.display === 'none' || cs.visibility === 'hidden' || Number(cs.opacity) === 0) return;
      if (isHiddenOrScrollAncestor(el)) return;
      const r = el.getBoundingClientRect();
      if (r.width <= 0.5 || r.height <= 0.5) return;
      if (r.width < 43.5 || r.height < 43.5) {
        touchFails.push({
          el: el.tagName + (el.id ? '#' + el.id : '') + '.' + String(el.className || '').slice(0, 30),
          w: Math.round(r.width),
          h: Math.round(r.height),
        });
      }
      if (['INPUT', 'SELECT', 'TEXTAREA'].includes(el.tagName)) {
        const fs = parseFloat(cs.fontSize || '16');
        if (fs < 15.9) {
          fontFails.push({el: el.id || el.tagName, fontSize: fs});
        }
      }
    });

    document.querySelectorAll('#tabs .u040-lbl, .quickActions button, .summaryCard small').forEach(el => {
      const cs = getComputedStyle(el);
      if (cs.display === 'none' || cs.visibility === 'hidden') return;
      const r = el.getBoundingClientRect();
      if (r.width <= 0.5) return;
      if (cs.textOverflow === 'ellipsis' && !el.title && !el.getAttribute('aria-label')) {
        if (el.scrollWidth > el.clientWidth + 1) {
          labelClipFails.push({el: el.tagName + (el.id ? '#' + el.id : ''), text: el.textContent});
        }
      }
    });
  }

  function rectOf(id) {
    const el = document.getElementById(id);
    if (!el) return null;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || Number(cs.opacity) === 0) return null;
    const r = el.getBoundingClientRect();
    if (r.width <= 0.5 || r.height <= 0.5) return null;
    return {id, l: r.left, t: r.top, r: r.right, b: r.bottom};
  }
  function overlap(a, b) {
    if (!a || !b) return false;
    return !(a.r <= b.l + 1 || a.l >= b.r - 1 || a.b <= b.t + 1 || a.t >= b.b - 1);
  }
  const floatIds = ['tabs', 'dock', 'supportFab', 'backToTopBtn'];
  const rects = floatIds.map(rectOf).filter(Boolean);
  const floatOverlaps = [];
  for (let i = 0; i < rects.length; i++) {
    for (let j = i + 1; j < rects.length; j++) {
      if (overlap(rects[i], rects[j])) floatOverlaps.push([rects[i].id, rects[j].id]);
    }
  }

  return {
    innerWidth: window.innerWidth,
    clientWidth: w,
    scrollWidth: document.documentElement.scrollWidth,
    bodyOverflowX: getComputedStyle(document.body).overflowX,
    htmlOverflowX: getComputedStyle(document.documentElement).overflowX,
    overflows: overflows.slice(0, 20),
    touchFails: touchFails.slice(0, 20),
    fontFails: fontFails.slice(0, 20),
    labelClipFails: labelClipFails.slice(0, 20),
    floatOverlaps,
  };
}"""


@pytest.fixture
def live_mobile_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ONLUYEN_DISABLE_DISCORD", "1")
    paths = build_paths(root=tmp_path)
    ctx = build_app_context(paths=paths, enable_discord=False)
    ctx.auth_service.admin_reset_password("admin", "MobileUiPass!2026")
    ctx.config.set_secret("admin_pin_hash", hash_admin_pin("012011"))
    srv = DashboardServer("127.0.0.1", 0, ctx)
    srv.start(daemon=True)
    yield srv, ctx
    srv.shutdown(timeout=3.0)


def test_mobile_zero_element_overflow_zero_overlap_and_touch_targets(live_mobile_server):
    srv, _ = live_mobile_server
    url = f"http://127.0.0.1:{srv.port}/"
    exe = find_browser()
    if not exe:
        pytest.skip("No local Chrome/Edge binary found.")

    SHOT_AFTER_DIR.mkdir(parents=True, exist_ok=True)
    with playwright_sync.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, headless=True)
        try:
            page = browser.new_page(viewport={"width": 390, "height": 844})
            page.goto(url, wait_until="domcontentloaded")
            page.wait_for_selector("#authTabLogin")
            page.wait_for_timeout(250)

            page.screenshot(path=str(SHOT_AFTER_DIR / "after_390_auth_light.png"))
            auth_res = page.evaluate(MOBILE_AUDIT_JS, {"checkTouchAndFonts": True})
            assert not auth_res["overflows"], f"Auth overflows at 390: {auth_res['overflows']}"
            assert not auth_res["fontFails"], f"Auth inputs <16px: {auth_res['fontFails']}"
            assert not auth_res["touchFails"], f"Auth touch targets <44px: {auth_res['touchFails']}"

            # Login as admin
            page.fill("#authUsername", "admin")
            page.fill("#authPassword", "MobileUiPass!2026")
            page.click("#authSubmitBtn")
            page.wait_for_function("() => !document.body.classList.contains('auth-locked')", timeout=5000)
            page.wait_for_timeout(450)

            # T4 Toast must sit cleanly without overlapping floating bottom nav / dock / FAB
            toast_overlap = page.evaluate(
                """() => {
                  const t = document.getElementById('uxToastStack')?.getBoundingClientRect();
                  const d = document.getElementById('dock')?.getBoundingClientRect();
                  const b = document.getElementById('tabs')?.getBoundingClientRect();
                  const f = document.getElementById('supportFab')?.getBoundingClientRect();
                  const ov = (x, y) => !!(x && y && x.width > 0 && y.width > 0 && !(x.right <= y.left + 1 || x.left >= y.right - 1 || x.bottom <= y.top + 1 || x.top >= y.bottom - 1));
                  return {dock: ov(t, d), nav: ov(t, b), fab: ov(t, f)};
                }"""
            )
            assert not any(toast_overlap.values()), f"Toast overlaps floating controls: {toast_overlap}"

            # Check all mobile widths + landscape in both light/dark modes
            viewports = [(320, 640), (360, 780), (375, 667), (390, 844), (412, 915), (430, 932), (844, 390)]
            for w, h in viewports:
                page.set_viewport_size({"width": w, "height": h})
                page.wait_for_timeout(150)
                if w in (320, 360, 390, 430):
                    page.screenshot(path=str(SHOT_AFTER_DIR / f"after_{w}_overview_light.png"))
                res = page.evaluate(MOBILE_AUDIT_JS, {"checkTouchAndFonts": True})
                assert res["bodyOverflowX"] != "hidden"
                assert not res["overflows"], f"Overflow at {w}x{h}: {res['overflows']}"
                assert not res["floatOverlaps"], f"Floating overlap at {w}x{h}: {res['floatOverlaps']}"
                if w <= 768:
                    assert not res["touchFails"], f"Touch target <44px at {w}x{h}: {res['touchFails']}"
                    assert not res["fontFails"], f"Font <16px at {w}x{h}: {res['fontFails']}"
                    assert not res["labelClipFails"], f"Truncated unlabeled text at {w}x{h}: {res['labelClipFails']}"

            # Check dark mode + lite-fx on 390x844
            page.set_viewport_size({"width": 390, "height": 844})
            page.click("#themeToggle")
            page.wait_for_timeout(180)
            page.evaluate("() => window.applyFxMode && window.applyFxMode('lite')")
            page.wait_for_timeout(120)
            page.screenshot(path=str(SHOT_AFTER_DIR / "after_390_overview_dark.png"))
            dark_res = page.evaluate(MOBILE_AUDIT_JS, {"checkTouchAndFonts": True})
            assert not dark_res["overflows"], f"Dark+lite overflow at 390: {dark_res['overflows']}"
            assert not dark_res["floatOverlaps"]

            # Navigate through bottom nav + More sheet tabs at 390x844
            for sel in (
                '#tabs .tabBtn[data-tab="logs"]',
                '#tabs .tabBtn[data-tab="accounts"]',
                '#tabs .tabBtn[data-tab="questions"]',
            ):
                page.click(sel)
                page.wait_for_timeout(300)
                t_res = page.evaluate(MOBILE_AUDIT_JS, {"checkTouchAndFonts": True})
                assert not t_res["overflows"], f"Tab {sel} overflow: {t_res['overflows']}"
                assert not t_res["floatOverlaps"], f"Tab {sel} overlap: {t_res['floatOverlaps']}"

            # Open "Thêm" sheet -> open Stats & Settings
            for target_tab in ("stats", "settings"):
                page.click("#mobileMoreBtn")
                page.wait_for_timeout(150)
                sheet_res = page.evaluate(MOBILE_AUDIT_JS, {"checkTouchAndFonts": False})
                assert not sheet_res["overflows"], f"More sheet overflow: {sheet_res['overflows']}"
                page.click(f'#mobileMoreSheet [data-sheet-tab="{target_tab}"]')
                page.wait_for_timeout(420)
                t_res = page.evaluate(MOBILE_AUDIT_JS, {"checkTouchAndFonts": True})
                assert not t_res["overflows"], f"Tab {target_tab} overflow: {t_res['overflows']}"
                assert not t_res["floatOverlaps"], f"Tab {target_tab} overlap: {t_res['floatOverlaps']}"

            # Open Dock bottom sheet & Support dialog
            page.click("#dockMobToggle")
            page.wait_for_timeout(150)
            d_res = page.evaluate(MOBILE_AUDIT_JS, {"checkTouchAndFonts": False})
            assert not d_res["overflows"], f"Dock sheet overflow: {d_res['overflows']}"
            page.click("#dockSheetClose")

            page.click("#supportFab")
            page.wait_for_timeout(150)
            s_res = page.evaluate(MOBILE_AUDIT_JS, {"checkTouchAndFonts": False})
            assert not s_res["overflows"], f"Support box overflow: {s_res['overflows']}"

            # T5 Simulate virtual keyboard open (kb-open hides fixed bars)
            page.evaluate("() => document.body.classList.add('kb-open')")
            page.wait_for_timeout(40)
            kb_states = page.evaluate(
                """() => ['tabs', 'dock', 'supportFab'].map(id => {
                  const cs = getComputedStyle(document.getElementById(id));
                  return {id, d: cs.display, v: cs.visibility, o: cs.opacity, hasKb: document.body.classList.contains('kb-open'), w: window.innerWidth};
                })"""
            )
            assert all(x['d'] == 'none' or x['v'] == 'hidden' or x['o'] == '0' for x in kb_states), f"Floating bars must hide when kb-open is active: {kb_states}"
        finally:
            browser.close()
