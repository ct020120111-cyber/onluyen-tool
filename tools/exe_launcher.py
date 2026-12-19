"""Windows standalone EXE launcher for OnLuyen Studio v3 (with auto-open dashboard & Google OAuth)."""

from __future__ import annotations

import os
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path


def _bootstrap_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def _wait_and_open_browser(port: int) -> None:
    url = f"http://127.0.0.1:{port}/"
    health_url = f"http://127.0.0.1:{port}/health"
    deadline = time.monotonic() + 12.0
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(health_url, timeout=1.5) as resp:
                if resp.status == 200:
                    break
        except Exception:
            time.sleep(0.25)
    try:
        webbrowser.open(url)
    except Exception:
        pass


def main() -> int:
    root = _bootstrap_root()
    os.environ.setdefault("ONLUYEN_HOME", str(root))
    os.environ.setdefault("ONLUYEN_NO_VENV", "1")
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))

    from onluyen.app import main as app_main

    argv = sys.argv[1:]
    info_flags = {"--help", "-h", "--version", "--doctor", "--self-test", "--parse-test", "--rollback", "--check-update"}
    should_open_browser = not any(arg in info_flags for arg in argv) and os.environ.get("ONLUYEN_NO_BROWSER") != "1"

    port = 8765
    for idx, arg in enumerate(argv):
        if arg == "--port" and idx + 1 < len(argv):
            try:
                port = int(argv[idx + 1])
            except ValueError:
                pass
        elif arg.startswith("--port="):
            try:
                port = int(arg.split("=", 1)[1])
            except ValueError:
                pass

    if should_open_browser and port > 0:
        threading.Thread(target=_wait_and_open_browser, args=(port,), name="exe-open-browser", daemon=True).start()

    return int(app_main(argv))


if __name__ == "__main__":
    raise SystemExit(main())
