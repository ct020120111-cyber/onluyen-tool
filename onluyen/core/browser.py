"""Browser discovery, Termux feasibility reporting, isolated profile locking, and process tree cleanup."""

from __future__ import annotations

import os
import socket
import subprocess
import time
from pathlib import Path
from shutil import which
from typing import Any

from ..utils.logging_setup import log_event
from ..utils.paths import AppPaths, detect_platform, get_paths
from .cdp import CDP, http_json


def find_browser() -> str | None:
    """Locate Chrome, Edge, or Chromium binary honoring ``CHROME_BIN`` / ``BROWSER_BIN``."""
    cands: list[Path] = []
    env_bin = str(os.environ.get("CHROME_BIN") or os.environ.get("BROWSER_BIN") or "").strip()
    if env_bin:
        cands.append(Path(env_bin))
    if os.name == "nt":
        for base in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("PROGRAMFILES", ""), os.environ.get("PROGRAMFILES(X86)", "")):
            if base:
                cands.extend(
                    [
                        Path(base) / "Google/Chrome/Application/chrome.exe",
                        Path(base) / "Microsoft/Edge/Application/msedge.exe",
                    ]
                )
        for name in ("chrome.exe", "msedge.exe"):
            hit = which(name)
            if hit:
                cands.append(Path(hit))
    else:
        for p in (
            "/data/data/com.termux/files/usr/bin/chromium",
            "/data/data/com.termux/files/usr/bin/chromium-browser",
            "/usr/bin/chromium",
            "/usr/bin/chromium-browser",
            "/usr/bin/google-chrome",
            "/usr/bin/google-chrome-stable",
            "/usr/bin/microsoft-edge",
            "/snap/bin/chromium",
        ):
            cands.append(Path(p))
        for name in ("chromium", "chromium-browser", "google-chrome", "chrome", "msedge"):
            hit = which(name)
            if hit:
                cands.append(Path(hit))

    for candidate in cands:
        try:
            if candidate.exists():
                return str(candidate)
        except OSError:
            continue
    return None


def is_browser_automation_supported() -> tuple[bool, str, str | None]:
    """Check whether browser CDP automation can run on the current platform."""
    from .android_webview_cdp import is_android_webview_bridge_available

    if is_android_webview_bridge_available():
        return True, "Trình duyệt WebView tích hợp sẵn trên Android sẵn sàng (không cần Termux).", "android-webview"
    plat = detect_platform()
    browser = find_browser()
    if browser:
        if plat.is_termux and not plat.has_display:
            return True, "Termux Chromium sẵn sàng (chế độ ẩn headless; dùng Termux-X11 nếu muốn xem trực tiếp).", browser
        return True, f"Tìm thấy trình duyệt: {browser}", browser
    if plat.is_termux:
        return (
            False,
            "Chưa cài Chromium trên Termux. Chạy: pkg install -y chromium (hoặc dùng Dashboard/Discord bot).",
            None,
        )
    if plat.is_windows:
        return (
            False,
            "Không tìm thấy Chrome hoặc Edge. Hãy cài Chrome/Edge hoặc đặt biến CHROME_BIN.",
            None,
        )
    return False, "Không tìm thấy Chrome/Chromium. Hãy cài chromium hoặc google-chrome.", None


def headless_browser_flags() -> list[str]:
    """Return Chromium launch flags tuned for Termux, headless Linux, or ``HEADLESS_BROWSER=1``."""
    plat = detect_platform()
    if plat.is_termux:
        base = [
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--no-zygote",
            "--disable-setuid-sandbox",
            "--disable-software-rasterizer",
            "--disable-extensions",
        ]
        if not plat.has_display:
            base = ["--headless=new"] + base
        return base
    if os.name != "nt" and not plat.has_display:
        return ["--headless=new", "--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"]
    if os.environ.get("HEADLESS_BROWSER") == "1":
        return ["--headless=new", "--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"]
    return []


def find_free_port(start: int = 9222, end: int = 9280, reserved: set[int] | None = None) -> int:
    """Find an unused loopback TCP port for CDP remote debugging."""
    skip = reserved or set()
    for port in range(int(start), int(end) + 1):
        if port in skip:
            continue
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError(f"No free CDP port in range {start}-{end}")


def read_devtools_active_port(profile_dir: Path, timeout: float = 15.0) -> tuple[int | None, str]:
    """Wait up to ``timeout`` seconds for Chromium to write ``DevToolsActivePort``."""
    active_file = Path(profile_dir) / "DevToolsActivePort"
    deadline = time.monotonic() + float(timeout)
    while time.monotonic() < deadline:
        try:
            if active_file.exists():
                lines = [ln.strip() for ln in active_file.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip()]
                if len(lines) >= 2 and lines[0].isdigit() and lines[1].startswith("/devtools/browser/"):
                    return int(lines[0]), lines[1]
        except OSError:
            pass
        time.sleep(0.2)
    return None, ""


def clear_stale_browser_locks(profile_dir: Path) -> None:
    """Remove Chromium singleton lock files from a dead profile directory."""
    for name in ("SingletonLock", "SingletonSocket", "SingletonCookie", "DevToolsActivePort"):
        target = Path(profile_dir) / name
        try:
            if target.exists() or target.is_symlink():
                target.unlink()
        except OSError:
            pass


def terminate_process_tree(proc: subprocess.Popen[Any] | None, timeout: float = 8.0) -> None:
    """Cleanly terminate a launched browser process tree without leaking orphan processes."""
    if proc is None:
        return
    if getattr(proc, "pid", 0) == -1:
        try:
            proc.terminate()
        except Exception:
            pass
        return
    try:
        if proc.poll() is not None:
            return
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=timeout,
                check=False,
            )
        else:
            proc.terminate()
            try:
                proc.wait(timeout=min(5.0, timeout))
            except subprocess.TimeoutExpired:
                proc.kill()
    except OSError:
        try:
            proc.kill()
        except OSError:
            pass


def launch_isolated_browser(
    profile_key: str,
    start_url: str,
    port: int,
    paths: AppPaths | None = None,
    timeout: float = 20.0,
) -> tuple[subprocess.Popen[Any], int, CDP]:
    """Launch Chrome/Edge/Chromium with an isolated user profile and attach to a page target."""
    from .android_webview_cdp import is_android_webview_bridge_available, open_webview_tab

    p = paths or get_paths()
    if is_android_webview_bridge_available():
        proc_wv, bound_port, cdp_wv = open_webview_tab(profile_key, start_url)
        log_event("BROWSER", f"Opened embedded Android WebView tab={profile_key} port={bound_port}", paths=p)
        return proc_wv, int(bound_port), cdp_wv  # type: ignore[return-value]
    ok, reason, exe = is_browser_automation_supported()
    if not ok or not exe:
        raise RuntimeError(reason)

    profile_dir = p.browser_sessions_dir / profile_key
    profile_dir.mkdir(parents=True, exist_ok=True)
    clear_stale_browser_locks(profile_dir)

    cmd = [
        exe,
        f"--remote-debugging-port={int(port)}",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-timer-throttling",
        "--disable-renderer-backgrounding",
        "--disable-backgrounding-occluded-windows",
        *headless_browser_flags(),
        start_url,
    ]
    log_path = p.logs_dir / f"chrome_{profile_key}.log"
    p.logs_dir.mkdir(parents=True, exist_ok=True)
    log_handle = open(log_path, "a", encoding="utf-8", errors="replace")
    try:
        proc = subprocess.Popen(cmd, stdout=log_handle, stderr=log_handle)
    finally:
        log_handle.close()

    deadline = time.monotonic() + float(timeout)
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"Browser exited early with code {proc.returncode}")
        try:
            tabs = http_json(f"http://127.0.0.1:{int(port)}/json/list", timeout=1.0) or []
            pages = [t for t in tabs if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
            if pages:
                target = next((t for t in pages if "onluyen.vn" in (t.get("url") or "").lower()), pages[0])
                cdp = CDP(target["webSocketDebuggerUrl"])
                cdp.target_host = "app.onluyen.vn"
                cdp.connect()
                log_event("BROWSER", f"Launched {Path(exe).name} profile={profile_key} port={port}", paths=p)
                return proc, int(port), cdp
        except Exception:
            pass
        time.sleep(0.25)

    terminate_process_tree(proc)
    raise TimeoutError(f"Timed out after {timeout}s waiting for CDP port {port}")
