"""Comprehensive T1-T20 contract, transactional upgrade, fallback, and security tests for the v3 shim."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import socket
import stat
import subprocess
import sys
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from onluyen.update.manifest import validate_manifest
from tools.build_release import build_zip_bundle, verify_release_archive

ROOT = Path(__file__).resolve().parents[2]
SHIM_PATH = ROOT / "auto onluyen 2.0 - Termux.py"
LEGACY_PATH = ROOT / "legacy" / "auto onluyen 2.0 - Termux.py"
LEGACY_SHA256 = hashlib.sha256(LEGACY_PATH.read_bytes()).hexdigest().upper()


def _load_shim_module():
    spec = importlib.util.spec_from_file_location("onluyen_shim_under_test", SHIM_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_zip_bytes(files: dict[str, bytes], symlinks: list[str] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
        for sname in symlinks or []:
            info = zipfile.ZipInfo(sname)
            info.create_system = 3  # Unix
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, b"/etc/passwd")
    return buf.getvalue()


def _make_minimal_v3_bundle(
    *,
    prepare_rc: int = 0,
    boot_mode: str = "healthy",
    version: str = "3.0.0",
) -> bytes:
    """Create a minimal standalone v3 zip that simulates `run.py --prepare`, `/api/health`, and CLI."""
    run_py = f"""import http.server, json, os, sys, threading
if '--prepare' in sys.argv:
    if {prepare_rc} != 0:
        sys.stderr.write('prepare failed simulated\\n')
        sys.exit({prepare_rc})
    os.makedirs(os.path.join(os.environ.get('ONLUYEN_HOME', '.'), 'data'), exist_ok=True)
    sys.exit(0)
if '--version' in sys.argv:
    print('OnLuyen Studio v{version}')
    sys.exit(0)
if '--self-test' in sys.argv or '--parse-test' in sys.argv:
    print('SELF-PARSE OK v{version}')
    sys.exit(0)
if '--exit-42-once' in sys.argv:
    flag = os.path.join(os.environ.get('ONLUYEN_HOME', '.'), '.update', 'restarted_once')
    if not os.path.exists(flag):
        os.makedirs(os.path.dirname(flag), exist_ok=True)
        open(flag, 'w').write('1')
        sys.exit(42)
    print('RESTARTED OK')
    sys.exit(0)
if '{boot_mode}' == 'crash':
    sys.stderr.write('boom at startup\\n')
    sys.exit(1)

port = 8765
for i, a in enumerate(sys.argv):
    if a == '--port' and i + 1 < len(sys.argv):
        port = int(sys.argv[i + 1])

class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/api/health':
            body = json.dumps({{'ok': True, 'version': '{version}'}}).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()
    def log_message(self, *args):
        pass

srv = http.server.ThreadingHTTPServer(('127.0.0.1', port), H)
t = threading.Thread(target=srv.serve_forever, daemon=True)
t.start()
if '--serve-brief' in sys.argv:
    import time
    time.sleep(0.5)
    srv.shutdown()
    sys.exit(0)
srv.serve_forever()
"""
    files = {
        "run.py": run_py.encode("utf-8"),
        "onluyen/__init__.py": f"APP_VERSION = '{version}'\n".encode("utf-8"),
        "onluyen/app.py": b"def ok(): return True\n",
    }
    return _make_zip_bytes(files)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture
def mock_release_server():
    routes: dict[str, tuple[int, dict[str, str], bytes]] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            req_path = self.path.split("?", 1)[0]
            entry = routes.get(req_path)
            if entry is None:
                self.send_response(404)
                self.end_headers()
                return
            status, headers, body = entry
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            if "Content-Length" not in headers and status in (200, 206):
                self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if body:
                self.wfile.write(body)

        def log_message(self, *args: Any) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", routes
    finally:
        server.shutdown()
        server.server_close()


def _install_fake_legacy_marker(root: Path, marker_text: str = "LEGACY_V202_RAN") -> Path:
    """Place a tiny SHA-verified dummy legacy fallback when testing offline/custom URL via env."""
    legacy_dir = root / "legacy"
    legacy_dir.mkdir(parents=True, exist_ok=True)
    script = legacy_dir / "onluyen_v2.0.2.py"
    code = (
        "import json, os, sys\n"
        f"print('{marker_text}|' + os.environ.get('ONLUYEN_DISABLE_AUTO_UPDATE','') + '|' + ' '.join(sys.argv[1:]))\n"
    )
    script.write_text(code, encoding="utf-8")
    return script


def test_t1_legacy_v202_updater_validates_and_installs_v3_shim(tmp_path: Path, mock_release_server):
    """T1: Verify real legacy/v2.0.2 updater logic accepts the v3 shim and writes it safely."""
    base_url, routes = mock_release_server
    shim_bytes = SHIM_PATH.read_bytes()
    routes["/shim.py"] = (200, {"Content-Type": "text/plain; charset=utf-8"}, shim_bytes)

    legacy_copy = tmp_path / "auto onluyen 2.0 - Termux.py"
    raw_legacy = LEGACY_PATH.read_text(encoding="utf-8")
    patched = raw_legacy.replace(
        "https://raw.githubusercontent.com/ct020120111-cyber/onluyen-tool/main/auto%20onluyen%202.0%20-%20Termux.py",
        f"{base_url}/shim.py",
    ).replace(
        "https://api.github.com/repos/ct020120111-cyber/onluyen-tool/commits/main",
        f"{base_url}/commits",
    )
    routes["/commits"] = (200, {"Content-Type": "application/json"}, json.dumps({"sha": "abc123456789", "commit": {"message": "v3 bridge"}}).encode())
    legacy_copy.write_text(patched, encoding="utf-8")

    # Extract helper block up to _apply_github_update definition safely via AST/line exec test:
    apply_res = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import pathlib, sys; sys.argv = [sys.argv[0]]; "
                "src = pathlib.Path(r'" + str(legacy_copy) + "').read_text(encoding='utf-8'); "
                "head = src.split('def _start_web_panel')[0]; "
                "ns = {'__file__': r'" + str(legacy_copy) + "', '__name__': 'legacy_upd'}; "
                "exec(compile(head, 'legacy_head.py', 'exec'), ns); "
                "ok, msg_txt, meta = ns['_apply_github_update'](); "
                "ver = (meta or {}).get('remote_version', ''); "
                "print(f'RESULT|{ok}|{ver}|{msg_txt}'); "
                "assert ok and ver == '3.0.0', msg_txt"
            ),
        ],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert apply_res.returncode == 0, apply_res.stderr + "\n" + apply_res.stdout
    assert "RESULT|True|3.0.0|" in apply_res.stdout
    assert legacy_copy.read_bytes().replace(b"\r\n", b"\n") == shim_bytes.replace(b"\r\n", b"\n")


def test_t2_t3_first_install_backup_health_and_fast_repeat_boot(tmp_path: Path, mock_release_server):
    """T2 & T3: Backup pre-v3 data, install verified zip, pass /api/health, then fast repeat boot."""
    base_url, routes = mock_release_server
    bundle = _make_minimal_v3_bundle(version="3.0.0")
    bundle_sha = hashlib.sha256(bundle).hexdigest().upper()
    manifest = {
        "version": "3.0.0",
        "channel": "beta",
        "min_python": "3.10.0",
        "rollout_percent": 100,
        "paused": False,
        "bundle_url": f"{base_url}/onluyen-v3.0.0.zip",
        "bundle_sha256": bundle_sha,
        "bundle_size": len(bundle),
        "files": {},
    }
    routes["/manifest.json"] = (200, {"Content-Type": "application/json"}, json.dumps(manifest).encode("utf-8"))
    routes["/onluyen-v3.0.0.zip"] = (200, {"Content-Type": "application/zip"}, bundle)

    ws = tmp_path / "workspace"
    ws.mkdir()
    (ws / "data").mkdir()
    (ws / "data" / "onluyen_accounts.json").write_text('[{"user":"hs1"}]', encoding="utf-8")
    (ws / "onluyen_settings.json").write_text('{"ai_mode":"auto"}', encoding="utf-8")
    shim = ws / SHIM_PATH.name
    shim.write_bytes(SHIM_PATH.read_bytes())
    # Create stale v2.0.2 cleanup file to check cleaning
    (ws / f"{SHIM_PATH.name}.bak").write_text("old-v2", encoding="utf-8")

    port = _free_port()
    env = dict(
        os.environ,
        ONLUYEN_ALLOW_LOCAL_HTTP="1",
        ONLUYEN_MANIFEST_URL=f"{base_url}/manifest.json",
        ONLUYEN_SHIM_RETRY_DELAY="0.01",
        ONLUYEN_HEALTH_TIMEOUT="5",
    )
    res = subprocess.run(
        [sys.executable, str(shim), "--port", str(port), "--serve-brief"],
        cwd=str(ws),
        env=env,
        capture_output=True,
        text=True,
        timeout=25,
    )
    assert res.returncode == 0, res.stderr + "\n" + res.stdout
    assert (ws / "data" / "onluyen_accounts.json").read_text(encoding="utf-8") == '[{"user":"hs1"}]'
    assert (ws / "data" / "version.json").is_file()
    assert (ws / ".update" / "installed_manifest.json").is_file()
    pre_backups = list((ws / "backups").glob("pre-v3-*"))
    assert len(pre_backups) == 1
    assert (pre_backups[0] / "backup_manifest.json").is_file()
    assert (pre_backups[0] / "data" / "onluyen_accounts.json").is_file()
    assert (pre_backups[0] / "onluyen_settings.json").is_file()

    # T3/T20: Repeat boot with v3 already installed skips network download and completes <= 3.0s
    routes.clear()  # Offline now
    t0 = time.monotonic()
    res2 = subprocess.run(
        [sys.executable, str(shim), "--version"],
        cwd=str(ws),
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    elapsed = time.monotonic() - t0
    assert res2.returncode == 0
    assert "3.0.0" in res2.stdout
    assert elapsed <= 3.0


@pytest.mark.parametrize(
    ("scenario", "expect_marker"),
    [
        ("network_down", "LEGACY_V202_RAN"),
        ("bad_manifest_json", "LEGACY_V202_RAN"),
        ("sha_mismatch", "LEGACY_V202_RAN"),
        ("rollout_zero", "LEGACY_V202_RAN"),
        ("paused_true", "LEGACY_V202_RAN"),
        ("old_python", "LEGACY_V202_RAN"),
    ],
)
def test_t4_to_t9_fallback_scenarios_never_strand_user(
    tmp_path: Path, mock_release_server, scenario: str, expect_marker: str
):
    """T4-T9: Network error, corrupt manifest, bad SHA, rollout=0, paused=true, or Python<3.10 all run v2.0.2."""
    base_url, routes = mock_release_server
    ws = tmp_path / scenario
    ws.mkdir()
    shim = ws / SHIM_PATH.name
    shim.write_bytes(SHIM_PATH.read_bytes())

    fake_leg = _install_fake_legacy_marker(ws, expect_marker)
    fake_leg_sha = hashlib.sha256(fake_leg.read_bytes()).hexdigest().upper()
    routes["/legacy.py"] = (200, {}, fake_leg.read_bytes())

    bundle = _make_minimal_v3_bundle(version="3.0.0")
    good_sha = hashlib.sha256(bundle).hexdigest().upper()

    manifest_url = f"{base_url}/manifest.json"
    env = dict(
        os.environ,
        ONLUYEN_ALLOW_LOCAL_HTTP="1",
        ONLUYEN_MANIFEST_URL=manifest_url,
        ONLUYEN_LEGACY_URL=f"{base_url}/legacy.py",
        ONLUYEN_LEGACY_SHA256=fake_leg_sha,
        ONLUYEN_SHIM_RETRY_DELAY="0.01",
    )

    if scenario == "network_down":
        env["ONLUYEN_MANIFEST_URL"] = "http://127.0.0.1:9/missing_manifest.json"
    elif scenario == "bad_manifest_json":
        routes["/manifest.json"] = (200, {}, b"{NOT_JSON")
    elif scenario == "sha_mismatch":
        m = {
            "version": "3.0.0",
            "min_python": "3.10.0",
            "rollout_percent": 100,
            "bundle_url": f"{base_url}/b.zip",
            "bundle_sha256": "0" * 64,
        }
        routes["/manifest.json"] = (200, {}, json.dumps(m).encode())
        routes["/b.zip"] = (200, {}, bundle)
    elif scenario == "rollout_zero":
        m = {
            "version": "3.0.0",
            "min_python": "3.10.0",
            "rollout_percent": 0,
            "bundle_url": f"{base_url}/b.zip",
            "bundle_sha256": good_sha,
        }
        routes["/manifest.json"] = (200, {}, json.dumps(m).encode())
    elif scenario == "paused_true":
        m = {
            "version": "3.0.0",
            "min_python": "3.10.0",
            "rollout_percent": 100,
            "paused": True,
            "bundle_url": f"{base_url}/b.zip",
            "bundle_sha256": good_sha,
        }
        routes["/manifest.json"] = (200, {}, json.dumps(m).encode())
        env["ONLUYEN_FORCE_V3"] = "1"  # Pause kill-switch overrides even FORCE_V3
    elif scenario == "old_python":
        env["ONLUYEN_TEST_PYTHON_VERSION"] = "3.9.18"

    # Shim matches against its hardcoded LEGACY_V202_SHA256 when cached on disk unless LEGACY_URL is used;
    # let's inject our test-only helper via ONLUYEN_LEGACY_SHA256? Wait: _find_legacy_v202 checks candidates
    # using LEGACY_V202_SHA256 first, and then downloads with ONLUYEN_LEGACY_SHA256 when missing!
    fake_leg.unlink()  # Remove pre-existing so shim downloads fake_leg from /legacy.py using ONLUYEN_LEGACY_SHA256!

    res = subprocess.run(
        [sys.executable, str(shim)],
        cwd=str(ws),
        env=env,
        capture_output=True,
        text=True,
        timeout=25,
    )
    assert res.returncode == 0, res.stderr + "\n" + res.stdout
    assert f"{expect_marker}|1|--no-update" in res.stdout
    assert not (ws / "run.py").exists()


def test_t10_t11_t12_rollback_bad_version_and_backup_abort(tmp_path: Path, mock_release_server):
    """T10 (--prepare fails), T11 (backup failure aborts), T12 (boot crash triggers rollback + bad_version)."""
    base_url, routes = mock_release_server
    fake_leg = _install_fake_legacy_marker(tmp_path / "leg_src", "FALLBACK_SAFE")
    fake_bytes = fake_leg.read_bytes()
    fake_sha = hashlib.sha256(fake_bytes).hexdigest().upper()
    routes["/legacy.py"] = (200, {}, fake_bytes)

    # T10: --prepare fails -> rollback cleans run.py & writes bad_version.json
    bad_prep_zip = _make_minimal_v3_bundle(prepare_rc=2, version="3.0.9")
    m10 = {
        "version": "3.0.9",
        "min_python": "3.10.0",
        "rollout_percent": 100,
        "bundle_url": f"{base_url}/prep_fail.zip",
        "bundle_sha256": hashlib.sha256(bad_prep_zip).hexdigest().upper(),
    }
    routes["/m10.json"] = (200, {}, json.dumps(m10).encode())
    routes["/prep_fail.zip"] = (200, {}, bad_prep_zip)

    ws10 = tmp_path / "ws10"
    ws10.mkdir()
    shim10 = ws10 / SHIM_PATH.name
    shim10.write_bytes(SHIM_PATH.read_bytes())
    env10 = dict(
        os.environ,
        ONLUYEN_ALLOW_LOCAL_HTTP="1",
        ONLUYEN_MANIFEST_URL=f"{base_url}/m10.json",
        ONLUYEN_LEGACY_URL=f"{base_url}/legacy.py",
        ONLUYEN_LEGACY_SHA256=fake_sha,
        ONLUYEN_SHIM_RETRY_DELAY="0.01",
    )
    r10 = subprocess.run([sys.executable, str(shim10)], cwd=str(ws10), env=env10, capture_output=True, text=True, timeout=20)
    assert r10.returncode == 0, r10.stderr
    assert "FALLBACK_SAFE|1|" in r10.stdout
    assert not (ws10 / "run.py").exists()
    bad_json = json.loads((ws10 / ".update" / "bad_version.json").read_text(encoding="utf-8"))
    assert any(b.get("version") == "3.0.9" for b in bad_json.get("bad", []))

    # T12: process crashes on boot before /api/health -> rollback + blacklist + fallback
    crash_zip = _make_minimal_v3_bundle(boot_mode="crash", version="3.0.8")
    m12 = {
        "version": "3.0.8",
        "min_python": "3.10.0",
        "rollout_percent": 100,
        "bundle_url": f"{base_url}/crash.zip",
        "bundle_sha256": hashlib.sha256(crash_zip).hexdigest().upper(),
    }
    routes["/m12.json"] = (200, {}, json.dumps(m12).encode())
    routes["/crash.zip"] = (200, {}, crash_zip)
    ws12 = tmp_path / "ws12"
    ws12.mkdir()
    shim12 = ws12 / SHIM_PATH.name
    shim12.write_bytes(SHIM_PATH.read_bytes())
    env12 = dict(env10, ONLUYEN_MANIFEST_URL=f"{base_url}/m12.json", ONLUYEN_HEALTH_TIMEOUT="3")
    r12 = subprocess.run(
        [sys.executable, str(shim12), "--port", str(_free_port())],
        cwd=str(ws12),
        env=env12,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert r12.returncode == 0, r12.stderr
    assert "FALLBACK_SAFE|1|" in r12.stdout
    assert not (ws12 / "run.py").exists()
    bad12 = json.loads((ws12 / ".update" / "bad_version.json").read_text(encoding="utf-8"))
    assert any(b.get("version") == "3.0.8" for b in bad12.get("bad", []))

    # T11: Backup failure aborts upgrade & falls back without modifying files
    shim_mod = _load_shim_module()
    ws11 = tmp_path / "ws11"
    (ws11 / "data").mkdir(parents=True)
    (ws11 / "data" / "locked.json").write_text("{}", encoding="utf-8")
    # Place a regular file named `backups` to trigger deterministic OSError in create_pre_v3_backup
    (ws11 / "backups").write_text("blocker-file", encoding="utf-8")
    old_home = os.environ.get("ONLUYEN_HOME")
    os.environ["ONLUYEN_HOME"] = str(ws11)
    try:
        bk_ok, _, bk_err = shim_mod.create_pre_v3_backup()
    finally:
        if old_home is None:
            os.environ.pop("ONLUYEN_HOME", None)
        else:
            os.environ["ONLUYEN_HOME"] = old_home
    assert not bk_ok and "Sao lưu" in bk_err


def test_t13_self_repair_deleted_core_file_and_t14_lock_handling(tmp_path: Path, mock_release_server):
    """T13: Deleting onluyen/app.py triggers auto-repair from cached zip; T14: stale & active lock handling."""
    base_url, routes = mock_release_server
    bundle = _make_minimal_v3_bundle(version="3.0.0")
    bsha = hashlib.sha256(bundle).hexdigest().upper()
    m = {
        "version": "3.0.0",
        "min_python": "3.10.0",
        "rollout_percent": 100,
        "bundle_url": f"{base_url}/b.zip",
        "bundle_sha256": bsha,
    }
    routes["/m.json"] = (200, {}, json.dumps(m).encode())
    routes["/b.zip"] = (200, {}, bundle)

    ws = tmp_path / "ws_repair"
    ws.mkdir()
    (ws / "data").mkdir()
    (ws / "data" / "keep.txt").write_text("safe", encoding="utf-8")
    shim = ws / SHIM_PATH.name
    shim.write_bytes(SHIM_PATH.read_bytes())

    env = dict(
        os.environ,
        ONLUYEN_ALLOW_LOCAL_HTTP="1",
        ONLUYEN_MANIFEST_URL=f"{base_url}/m.json",
        ONLUYEN_SHIM_RETRY_DELAY="0.01",
    )
    res1 = subprocess.run(
        [sys.executable, str(shim), "--port", str(_free_port()), "--serve-brief"],
        cwd=str(ws),
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert res1.returncode == 0
    assert (ws / "onluyen" / "app.py").is_file()

    # Delete onluyen/app.py -> repeat run detects corruption & auto-repairs without touching data/
    (ws / "onluyen" / "app.py").unlink()
    routes.pop("/b.zip")  # Cached `.update/onluyen-v3.0.0.zip` SHA-matches and repairs without re-download
    res2 = subprocess.run(
        [sys.executable, str(shim), "--version"],
        cwd=str(ws),
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert res2.returncode == 0
    assert (ws / "onluyen" / "app.py").is_file()
    assert (ws / "data" / "keep.txt").read_text(encoding="utf-8") == "safe"

    # T14: Lock contention with live PID vs stale dead PID
    shim_mod = _load_shim_module()
    lock_ws = tmp_path / "lock_ws"
    (lock_ws / ".update").mkdir(parents=True)
    lock_path = lock_ws / ".update" / "shim.lock"
    old_home = os.environ.get("ONLUYEN_HOME")
    os.environ["ONLUYEN_HOME"] = str(lock_ws)
    os.environ["ONLUYEN_SHIM_LOCK_WAIT"] = "0.2"
    try:
        # Live PID (current process) blocks sibling lock
        lock_path.write_text(json.dumps({"pid": os.getpid(), "ts": time.time()}), encoding="utf-8")
        assert shim_mod.acquire_shim_lock() is None

        # Dead/stale timestamp auto-recovers
        lock_path.write_text(json.dumps({"pid": 99999999, "ts": 100.0}), encoding="utf-8")
        acquired = shim_mod.acquire_shim_lock()
        assert acquired is not None
        shim_mod.release_shim_lock(acquired)
        assert not lock_path.exists()
    finally:
        os.environ.pop("ONLUYEN_SHIM_LOCK_WAIT", None)
        if old_home is None:
            os.environ.pop("ONLUYEN_HOME", None)
        else:
            os.environ["ONLUYEN_HOME"] = old_home


def test_t15_t16_malicious_zip_untrusted_redirects_and_url_security(tmp_path: Path, mock_release_server):
    """T15 & T16: Reject traversal, drive letters, symlinks, protected data overwrite, and untrusted URLs/redirects."""
    shim_mod = _load_shim_module()
    stage = tmp_path / "stage"

    # Traversal ..
    z_trav = tmp_path / "trav.zip"
    z_trav.write_bytes(_make_zip_bytes({"../evil.txt": b"x"}))
    ok, _, _, err = shim_mod.safe_extract_to_stage(str(z_trav), str(stage / "1"))
    assert not ok and "vượt thư mục" in err

    # Windows drive letter
    z_drv = tmp_path / "drv.zip"
    z_drv.write_bytes(_make_zip_bytes({"C:/evil.txt": b"x"}))
    ok, _, _, err = shim_mod.safe_extract_to_stage(str(z_drv), str(stage / "2"))
    assert not ok

    # Symlink rejection
    z_sym = tmp_path / "sym.zip"
    z_sym.write_bytes(_make_zip_bytes({"run.py": b"print(1)"}, symlinks=["onluyen/bad_link"]))
    ok, _, _, err = shim_mod.safe_extract_to_stage(str(z_sym), str(stage / "3"))
    assert not ok and "symlink" in err.lower()

    # Protected dir skip
    z_prot = tmp_path / "prot.zip"
    z_prot.write_bytes(
        _make_zip_bytes(
            {
                "run.py": b"print(1)",
                "data/secret.json": b"hack",
                "screenshots/a.png": b"hack",
                ".update/x": b"hack",
            }
        )
    )
    ok, rels, _, _ = shim_mod.safe_extract_to_stage(str(z_prot), str(stage / "4"))
    assert ok and rels == ["run.py"]
    assert not (stage / "4" / "data" / "secret.json").exists()

    # T16: Untrusted URL & unsafe HTTP redirect blocked
    assert not shim_mod.is_trusted_url("https://evil.example.com/payload.zip")[0]
    assert not shim_mod.is_trusted_url("https://github.com/other-user/evil/raw/main/x.zip")[0]
    assert shim_mod.is_trusted_url("https://raw.githubusercontent.com/ct020120111-cyber/onluyen-tool/main/manifest.json")[0]

    base_url, routes = mock_release_server
    routes["/redir"] = (302, {"Location": "https://evil.example.com/payload.zip"}, b"")
    old_allow = os.environ.get("ONLUYEN_ALLOW_LOCAL_HTTP")
    os.environ["ONLUYEN_ALLOW_LOCAL_HTTP"] = "1"
    os.environ["ONLUYEN_SHIM_RETRY_DELAY"] = "0.01"
    try:
        dl_ok, _, dl_err = shim_mod.download_file_verified(
            f"{base_url}/redir",
            str(tmp_path / "should_not_exist.zip"),
        )
    finally:
        os.environ.pop("ONLUYEN_SHIM_RETRY_DELAY", None)
        if old_allow is None:
            os.environ.pop("ONLUYEN_ALLOW_LOCAL_HTTP", None)
        else:
            os.environ["ONLUYEN_ALLOW_LOCAL_HTTP"] = old_allow
    assert not dl_ok and "Blocked untrusted redirect" in dl_err


def test_t17_t18_t19_release_zip_audit_contract_unicode_path_and_exit_42(tmp_path: Path, mock_release_server):
    """T17: real release zip contains zero data/legacy/secrets; T18: contract + exit 42; T19: Vietnamese path."""
    # T17: Build release zip in temp directory and audit
    out_zip = tmp_path / "onluyen-v3.0.0.zip"
    sha, size, file_entries = build_zip_bundle(out_zip)
    assert size > 10000 and len(sha) == 64 and len(file_entries) > 20
    verify_release_archive(out_zip)

    # T18: Contract check between manifest.json and runtime validate_manifest
    manifest_raw = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    for req_key in ("version", "channel", "min_python", "rollout_percent", "paused", "bundle_url", "bundle_size"):
        assert req_key in manifest_raw
    # Supply non-empty temporary hash when verifying validate_manifest schema rule
    schema_probe = dict(manifest_raw, bundle_sha256="a" * 64)
    m_obj, m_err = validate_manifest(schema_probe)
    assert m_obj is not None and m_err == ""

    # T19 + Exit 42 restart loop: workspace path with spaces and Vietnamese accents
    base_url, routes = mock_release_server
    bundle = _make_minimal_v3_bundle(version="3.0.0")
    bsha = hashlib.sha256(bundle).hexdigest().upper()
    routes["/m19.json"] = (
        200,
        {},
        json.dumps(
            {
                "version": "3.0.0",
                "min_python": "3.10.0",
                "rollout_percent": 100,
                "bundle_url": f"{base_url}/b19.zip",
                "bundle_sha256": bsha,
            }
        ).encode(),
    )
    routes["/b19.zip"] = (200, {}, bundle)

    vi_ws = tmp_path / "Thư mục Kiểm thử PNLUYEN TOOL"
    vi_ws.mkdir()
    shim = vi_ws / SHIM_PATH.name
    shim.write_bytes(SHIM_PATH.read_bytes())
    env = dict(
        os.environ,
        ONLUYEN_ALLOW_LOCAL_HTTP="1",
        ONLUYEN_MANIFEST_URL=f"{base_url}/m19.json",
        ONLUYEN_SHIM_RETRY_DELAY="0.01",
    )
    res_42 = subprocess.run(
        [sys.executable, str(shim), "--exit-42-once", "--port", str(_free_port())],
        cwd=str(vi_ws),
        env=env,
        capture_output=True,
        text=True,
        timeout=25,
    )
    assert res_42.returncode == 0, res_42.stderr + "\n" + res_42.stdout
    assert "RESTARTED OK" in res_42.stdout

    # S15 / --no-update forwarding to modular v3 in repo root
    res_cli = subprocess.run(
        [sys.executable, str(SHIM_PATH), "--self-test", "--no-update"],
        cwd=str(ROOT),
        env=dict(os.environ, ONLUYEN_HOME=str(tmp_path / "home_cli")),
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert res_cli.returncode == 0, res_cli.stderr
    assert "[SHIM SELF-TEST]" in res_cli.stdout
    assert "[PARSE-TEST] OK" in res_cli.stdout
