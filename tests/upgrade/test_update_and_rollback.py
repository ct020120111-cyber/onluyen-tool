"""Stage 4 upgrade, v2.0.2 validator parity, SHA-256 verification, rollout, and rollback tests."""

from __future__ import annotations

import hashlib
import io
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from onluyen.update.installer import stage_and_apply_bundle
from onluyen.update.manifest import (
    parse_version_tuple,
    should_participate_in_rollout,
    validate_manifest,
)
from onluyen.update.rollback import get_bad_versions, rollback_to_previous
from onluyen.utils.paths import build_paths

ROOT = Path(__file__).resolve().parents[2]
SHIM_PATH = ROOT / "auto onluyen 2.0 - Termux.py"
LEGACY_PATH = ROOT / "legacy" / "auto onluyen 2.0 - Termux.py"


def _make_zip_bytes(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_v3_shim_satisfies_exact_v202_updater_acceptance_gates():
    shim_text = SHIM_PATH.read_text(encoding="utf-8")
    legacy_text = LEGACY_PATH.read_text(encoding="utf-8")

    # Exact v2.0.2 validator rules (docs/LEGACY_UPDATER.md U2/U3):
    assert len(shim_text) >= 10000, f"Shim too short ({len(shim_text)} chars)"
    assert "def main(" in shim_text
    compiled = compile(shim_text, "github_remote.py", "exec")
    assert compiled is not None

    ver_re = re.compile(r"(?m)^\s*TOOL_VERSION\s*=\s*['\"]([^'\"]+)['\"]")
    m_shim = ver_re.search(shim_text)
    m_leg = ver_re.search(legacy_text)
    assert m_shim and m_leg
    assert parse_version_tuple(m_shim.group(1)) > parse_version_tuple(m_leg.group(1))

    # Verify shim self-test & cleanup of `.bak` / `.update.tmp` when ONLUYEN_JUST_UPDATED=1
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        # Copy shim only into temp folder to test artifact cleanup without running server
        shim_copy = tmp / SHIM_PATH.name
        shim_copy.write_text(shim_text, encoding="utf-8")
        bak = tmp / f"{SHIM_PATH.name}.bak"
        upd = tmp / f"{SHIM_PATH.name}.update.tmp"
        bak.write_text("old", encoding="utf-8")
        upd.write_text("tmp", encoding="utf-8")

        env = dict(os.environ, ONLUYEN_JUST_UPDATED="1")
        res = subprocess.run([sys.executable, str(shim_copy), "--self-test"], env=env, capture_output=True, text=True, timeout=15)
        assert res.returncode == 0, res.stderr
        assert not bak.exists() and not upd.exists()


def test_shim_forwards_version_to_modular_v3(tmp_path: Path):
    env = dict(os.environ, ONLUYEN_HOME=str(tmp_path), ONLUYEN_DISABLE_DISCORD="1", ONLUYEN_JUST_UPDATED="1")
    res = subprocess.run([sys.executable, str(SHIM_PATH), "--version"], env=env, capture_output=True, text=True, timeout=15)
    assert res.returncode == 0, res.stderr
    assert "3.0.0" in res.stdout


def test_manifest_validation_and_rollout_gating():
    m, err = validate_manifest(
        {
            "version": "3.0.1",
            "channel": "stable",
            "min_python": "3.10.0",
            "rollout_percent": 50,
            "bundle_url": "https://example.com/v3.0.1.zip",
            "bundle_sha256": "a" * 64,
        }
    )
    assert m is not None and err == ""
    assert not should_participate_in_rollout("DEV1", "3.0.1", 0)
    assert should_participate_in_rollout("DEV1", "3.0.1", 100)

    # Missing sha256 with bundle_url rejected
    bad_m, bad_err = validate_manifest({"version": "3.0.1", "bundle_url": "https://example.com/a.zip"})
    assert bad_m is None and "bundle_sha256" in bad_err


def test_sha256_mismatch_rejects_and_rollback_recovers_from_bad_update(tmp_path: Path):
    paths = build_paths(root=tmp_path)
    paths.ensure_dirs()
    live_file = tmp_path / "onluyen" / "sample_mod.py"
    live_file.parent.mkdir(parents=True, exist_ok=True)
    live_file.write_text("VERSION = '3.0.0'\n", encoding="utf-8")

    # 1. Tampered zip must fail SHA-256 BEFORE overwriting live_file
    good_zip = _make_zip_bytes({"onluyen/sample_mod.py": b"VERSION = '3.0.1'\n"})
    good_sha = hashlib.sha256(good_zip).hexdigest()
    tampered_zip = _make_zip_bytes({"onluyen/sample_mod.py": b"VERSION = 'HACKED'\n"})
    m_good, _ = validate_manifest(
        {"version": "3.0.1", "bundle_url": "https://example.com/v3.0.1.zip", "bundle_sha256": good_sha}
    )
    assert m_good is not None
    ok_bad, msg_bad, _ = stage_and_apply_bundle(m_good, "3.0.0", paths=paths, raw_bundle_bytes=tampered_zip)
    assert not ok_bad and "SHA-256" in msg_bad
    assert live_file.read_text(encoding="utf-8") == "VERSION = '3.0.0'\n"

    # 2. Valid SHA-256 applies update & creates releases/v3.0.0 backup
    ok_good, _, _ = stage_and_apply_bundle(m_good, "3.0.0", paths=paths, raw_bundle_bytes=good_zip)
    assert ok_good
    assert live_file.read_text(encoding="utf-8") == "VERSION = '3.0.1'\n"

    # 3. Rollback restores v3.0.0 content and blacklists v3.0.1 in bad_versions.json
    rb_ok, _ = rollback_to_previous(reason="simulated_crash", paths=paths)
    assert rb_ok
    assert live_file.read_text(encoding="utf-8") == "VERSION = '3.0.0'\n"
    assert "3.0.1" in get_bad_versions(paths)


def test_update_manager_http_request_signature_and_android_mode(tmp_path: Path, monkeypatch):
    import json
    from unittest.mock import patch

    from onluyen.config import ConfigStore
    from onluyen.update.checker import DEFAULT_MANIFEST_URL, UpdateManager
    from onluyen.utils.net import HttpResponse

    assert "/refactor/v3/manifest.json" in DEFAULT_MANIFEST_URL

    paths = build_paths(root=tmp_path)
    paths.ensure_dirs()
    cfg = ConfigStore(paths=paths)
    cfg.update({"update_channel": "beta"})

    good_zip = _make_zip_bytes({"onluyen/sample_mod.py": b"VERSION = '3.0.2'\n"})
    good_sha = hashlib.sha256(good_zip).hexdigest()
    manifest_payload = {
        "version": "3.0.2",
        "channel": "beta",
        "min_python": "3.10.0",
        "rollout_percent": 100,
        "bundle_url": "https://example.com/v3.0.2.zip",
        "bundle_sha256": good_sha,
        "apk_url": "https://example.com/OnLuyen-Studio-v3.0.2.apk",
        "notes_url": "https://example.com/releases/v3.0.2",
    }

    calls: list[tuple[str, str]] = []

    def fake_http_request(url, method="GET", **kwargs):
        calls.append((url, method))
        if "manifest.json" in url:
            return HttpResponse(
                status=200,
                headers={},
                body=json.dumps(manifest_payload).encode("utf-8"),
                url=url,
            )
        return HttpResponse(status=200, headers={}, body=good_zip, url=url)

    mgr = UpdateManager(config=cfg, paths=paths, current_version="3.0.0")

    # 1. Desktop mode: uses http_request(url, method='GET'), reads HttpResponse, installs zip
    monkeypatch.delenv("ONLUYEN_ANDROID", raising=False)
    with patch("onluyen.update.checker.http_request", side_effect=fake_http_request), patch(
        "onluyen.update.installer.http_request", side_effect=fake_http_request
    ):
        chk = mgr.check_for_update()
        assert chk["ok"] is True and chk["has_update"] is True
        assert chk["is_android"] is False
        ok_a, _, info_a = mgr.apply_update(force=False)
        assert ok_a is True and info_a["version"] == "3.0.2"
        assert (tmp_path / "onluyen" / "sample_mod.py").read_text(encoding="utf-8") == "VERSION = '3.0.2'\n"
    assert all(url.startswith("https://") and method == "GET" for url, method in calls)

    # 2. Android APK mode: returns APK download URL and refuses ZIP extraction
    monkeypatch.setenv("ONLUYEN_ANDROID", "1")
    with patch("onluyen.update.checker.http_request", side_effect=fake_http_request):
        chk_and = mgr.check_for_update()
        assert chk_and["ok"] is True and chk_and["is_android"] is True
        assert chk_and["download_url"] == "https://example.com/OnLuyen-Studio-v3.0.2.apk"
        ok_and, msg_and, info_and = mgr.apply_update(force=False)
        assert ok_and is True
        assert info_and["mode"] == "android_apk"
        assert info_and["download_url"] == "https://example.com/OnLuyen-Studio-v3.0.2.apk"
        assert "APK" in msg_and

    m_obj, m_err = validate_manifest(manifest_payload)
    assert m_obj is not None and m_err == ""
    ok_refuse, _, info_refuse = stage_and_apply_bundle(m_obj, "3.0.0", paths=paths, raw_bundle_bytes=good_zip)
    assert ok_refuse is False and info_refuse.get("mode") == "android_apk"


def test_update_detects_apk_version_code_and_bundle_hash_on_same_version(tmp_path: Path, monkeypatch):
    import json
    from unittest.mock import patch

    from onluyen.config import ConfigStore
    from onluyen.update.checker import UpdateManager
    from onluyen.utils.net import HttpResponse

    paths = build_paths(root=tmp_path)
    paths.ensure_dirs()
    cfg = ConfigStore(paths=paths)
    # Default channel must allow beta manifest on /refactor/v3/
    assert cfg.get("update_channel") == "beta"

    (tmp_path / "run.py").write_text("print('old')\n", encoding="utf-8")
    same_ver_manifest = {
        "version": "3.0.0",
        "channel": "beta",
        "min_python": "3.10.0",
        "rollout_percent": 100,
        "bundle_url": "https://example.com/v3.0.0.zip",
        "bundle_sha256": "b" * 64,
        "apk_url": "https://example.com/OnLuyen-Studio-v3.0.0.apk",
        "apk_version_code": 8,
        "files": {"run.py": "c" * 64},
    }

    def fake_get(url, method="GET", **kwargs):
        return HttpResponse(status=200, headers={}, body=json.dumps(same_ver_manifest).encode("utf-8"), url=url)

    mgr = UpdateManager(config=cfg, paths=paths, current_version="3.0.0")

    # 1. Android Build 7 sees Build 8 as an available update
    monkeypatch.setenv("ONLUYEN_ANDROID", "1")
    monkeypatch.setenv("ONLUYEN_ANDROID_VERSION_CODE", "7")
    with patch("onluyen.update.checker.http_request", side_effect=fake_get):
        res_b7 = mgr.check_for_update()
    assert res_b7["ok"] is True and res_b7["has_update"] is True
    assert res_b7["current_build_code"] == 7 and res_b7["remote_build_code"] == 8

    # 2. Android Build 8 sees up-to-date
    monkeypatch.setenv("ONLUYEN_ANDROID_VERSION_CODE", "8")
    with patch("onluyen.update.checker.http_request", side_effect=fake_get):
        res_b8 = mgr.check_for_update()
    assert res_b8["ok"] is True and res_b8["has_update"] is False

    # 3. Desktop same version with differing file hash sees update available
    monkeypatch.delenv("ONLUYEN_ANDROID", raising=False)
    with patch("onluyen.update.checker.http_request", side_effect=fake_get):
        res_pc = mgr.check_for_update()
    assert res_pc["ok"] is True and res_pc["has_update"] is True and res_pc["differs_hash"] is True
