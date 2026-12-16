"""Bootstrap, asset integrity, storage migration, and live process shutdown tests."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_run_py_help_version_doctor(tmp_path: Path):
    env = dict(os.environ, ONLUYEN_HOME=str(tmp_path), ONLUYEN_DISABLE_DISCORD="1", ONLUYEN_NO_VENV="1")
    for flag in ("--help", "--version", "--doctor"):
        res = subprocess.run([sys.executable, str(ROOT / "run.py"), flag], env=env, capture_output=True, text=True, timeout=15)
        assert res.returncode == 0, f"{flag} failed: {res.stderr}"


def test_build_assets_check():
    res = subprocess.run([sys.executable, str(ROOT / "tools" / "build_assets.py"), "--check"], capture_output=True, text=True, timeout=15)
    assert res.returncode == 0, res.stderr
    assert "Assets OK" in res.stdout


def test_subprocess_startup_migration_and_clean_shutdown(tmp_path: Path):
    # Place legacy root setting file to verify run.py triggers migrate_storage_layout on boot
    (tmp_path / "dashboard_settings.json").write_text(json.dumps({"account_count": 3}), encoding="utf-8")
    env = dict(
        os.environ,
        ONLUYEN_HOME=str(tmp_path),
        ONLUYEN_DISABLE_DISCORD="1",
        ONLUYEN_NO_VENV="1",
        PYTHONUNBUFFERED="1",
    )
    proc = subprocess.Popen(
        [sys.executable, "-u", str(ROOT / "run.py"), "--host", "127.0.0.1", "--port", "0", "--no-discord"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        port = None
        deadline = time.monotonic() + 10.0
        assert proc.stdout is not None
        while time.monotonic() < deadline:
            line = proc.stdout.readline()
            if not line and proc.poll() is not None:
                break
            if "http://127.0.0.1:" in line:
                part = line.split("http://127.0.0.1:", 1)[1].split("/", 1)[0]
                if part.isdigit():
                    port = int(part)
                    break
        assert port is not None, "Server did not print bound URL in time"
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            assert data["ok"] is True
        # Legacy root file migrated into data_dir
        assert (tmp_path / "data" / "dashboard_settings.json").is_file()
    finally:
        proc.terminate()
        rc = proc.wait(timeout=8)
        assert rc is not None
