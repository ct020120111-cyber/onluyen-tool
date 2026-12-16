"""Measure v3 UI FPS/frame-drop metrics under GPU ON and `--disable-gpu` Sandbox emulation."""

from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT_PATH = ROOT / "perf" / "after_ui.json"

FRAME_PROBE_JS = """async (cfg) => {
  const sel = cfg.sel || "";
  const ms = cfg.ms || 550;
  return await new Promise(resolve => {
    const gaps = [];
    let last = performance.now();
    const start = last;
    if (sel) {
      const el = document.querySelector(sel);
      if (el) el.click();
    }
    function step(now) {
      gaps.push(now - last);
      last = now;
      if (now - start < ms) {
        requestAnimationFrame(step);
      } else {
        gaps.shift();
        const total = Math.max(1, now - start);
        const frames = gaps.length + 1;
        resolve({
          frames,
          fps: Number((frames * 1000 / total).toFixed(1)),
          dropped_25ms: gaps.filter(g => g > 25).length,
          severe_50ms: gaps.filter(g => g > 50).length,
          max_frame_ms: Number(Math.max(0, ...gaps).toFixed(1)),
        });
      }
    }
    requestAnimationFrame(step);
  });
}"""


def _bench_profile(label: str, url: str, exe: str, disable_gpu: bool) -> dict:
    args = ["--disable-gpu", "--use-gl=angle", "--use-angle=swiftshader-webgl"] if disable_gpu else []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, headless=True, args=args)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.goto(url, wait_until="domcontentloaded")
            page.wait_for_timeout(850)
            dbg = page.evaluate("() => window.__fxDebug ? window.__fxDebug() : {}")
            windows = {}

            windows["idle_auth"] = page.evaluate(FRAME_PROBE_JS, {"sel": "", "ms": 550})
            windows["auth_to_register"] = page.evaluate(FRAME_PROBE_JS, {"sel": "#authTabRegister", "ms": 550})
            windows["auth_to_login"] = page.evaluate(FRAME_PROBE_JS, {"sel": "#authTabLogin", "ms": 550})

            page.fill("#authUsername", "admin")
            page.fill("#authPassword", "PerfAdminPass!123")
            page.click("#authSubmitBtn")
            page.wait_for_function("() => !document.body.classList.contains('auth-locked')", timeout=5000)
            windows["unlock_dashboard_toast"] = page.evaluate(FRAME_PROBE_JS, {"sel": "", "ms": 550})

            for name, sel in (("tab_logs", '.tabBtn[data-tab="logs"]'), ("tab_stats", '.tabBtn[data-tab="stats"]'), ("tab_settings", '.tabBtn[data-tab="settings"]')):
                windows[name] = page.evaluate(FRAME_PROBE_JS, {"sel": sel, "ms": 550})

            windows["theme_toggle"] = page.evaluate(FRAME_PROBE_JS, {"sel": "#themeToggle", "ms": 550})
            windows["compact_morph"] = page.evaluate(FRAME_PROBE_JS, {"sel": "#dockExpand", "ms": 550})

            return {
                "label": label,
                "disable_gpu": disable_gpu,
                "fx_debug": dbg,
                "windows": windows,
                "measured_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
        finally:
            browser.close()


def main() -> int:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from onluyen.app import build_app_context
    from onluyen.auth.passwords import hash_admin_pin
    from onluyen.core.browser import find_browser
    from onluyen.utils.paths import build_paths
    from onluyen.web.server import DashboardServer

    exe = find_browser()
    if not exe:
        raise RuntimeError("No local Chrome/Edge binary found.")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        paths = build_paths(root=td)
        ctx = build_app_context(paths=paths, enable_discord=False)
        ctx.auth_service.admin_reset_password("admin", "PerfAdminPass!123")
        ctx.config.set_secret("admin_pin_hash", hash_admin_pin("012011"))
        srv = DashboardServer("127.0.0.1", 0, ctx)
        srv.start(daemon=True)
        try:
            url = f"http://127.0.0.1:{srv.port}/"
            results = [
                _bench_profile("Chrome (GPU ON) - v3", url, exe, False),
                _bench_profile("Chrome (--disable-gpu SwiftShader Sandbox) - v3", url, exe, True),
            ]
            edge_exe = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
            if edge_exe.exists() and str(edge_exe).lower() != str(exe).lower():
                results.append(
                    _bench_profile("Edge (--disable-gpu Sandbox Sim) - v3", url, str(edge_exe), True)
                )
        finally:
            srv.shutdown(timeout=3.0)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {OUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
