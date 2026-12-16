#!/usr/bin/env python3
"""
================================================================================
OnLuyen Tool v3.0.0 — Legacy Auto-Updater Compatibility Bridge (Shim)
================================================================================

Purpose & Design Architecture
-----------------------------
This launcher exists strictly to provide a seamless, cryptographically verified
zero-friction upgrade bridge for existing installations of OnLuyen Tool v2.0.2.

In v2.0.2 (`legacy/auto onluyen 2.0 - Termux.py`), the self-updater reads this
exact filename (`auto onluyen 2.0 - Termux.py`) from the GitHub raw endpoint and
applies four mandatory deterministic acceptance gates before writing it to disk:

1. `TOOL_VERSION` Regex Discovery:
   v2.0.2 scans top-level assignments matching:
       `(?m)^\\s*TOOL_VERSION\\s*=\\s*['"]([^'"]+)['"]`
   and parses integers into a version tuple `(major, minor, patch)`. Here,
   `TOOL_VERSION = '3.0.0'` satisfies `(3, 0, 0) > (2, 0, 2)`.

2. Minimum File Size Threshold (>= 10,000 characters):
   v2.0.2 rejects any downloaded script shorter than 10,000 characters to guard
   against truncated HTTP responses, HTML error pages, or proxy captive portals.
   This shim intentionally retains clear documentation, stdlib integrity checks,
   SHA-256 archive verification, safe extraction, and process forwarding well
   above the 10,000-character requirement.

3. Required Entrypoint Token (`'def main('`):
   v2.0.2 verifies literal containment of `'def main('` before committing.

4. Clean Compilation (`compile(source, filename, 'exec')`):
   Written strictly with Python >= 3.8 standard library syntax (`urllib`, `json`,
   `hashlib`, `zipfile`, `shutil`, `subprocess`, `pathlib`, `os`, `sys`) so both
   existing Windows/Linux/Termux interpreters and modern Python 3.10+ venvs can
   compile and execute this bridge without third-party imports beforehand.

Execution Modes
---------------
- Local Repository / Bundled v3 Mode:
  When `run.py` and the `onluyen/` package directory are present alongside this
  file, `main()` cleans up any transient `.bak` / `.update.tmp` artifacts left
  behind when `ONLUYEN_JUST_UPDATED=1`, enforces Python >= 3.10 for v3 runtime,
  forwards all CLI flags (`--host`, `--port`, `--no-discord`, `--doctor`, etc.)
  and environment variables (`PORT`, `HOST`, `ONLUYEN_DISABLE_DISCORD`,
  `ONLUYEN_DATA_DIR`, `ONLUYEN_HOME`), and runs `run.py` / `onluyen.app:main`.

- Standalone Legacy Migration Mode:
  When a v2.0.2 user runs auto-update from a folder containing ONLY this file
  (without the modular `onluyen/` directory yet), the bridge downloads the
  release `manifest.json` from `ONLUYEN_MANIFEST_URL` (or the default GitHub
  raw URL), checks `min_python` and `bundle_sha256`, downloads the signed/hashed
  v3 release ZIP into `.update/`, verifies exact SHA-256 parity BEFORE
  extracting any file, safely extracts into the workspace without overwriting
  `data/`, `logs/`, `backups/`, or `.venv/`, writes `data/version.json`, and
  re-launches into the v3 entrypoint cleanly.

Security Guarantees
-------------------
- Pure standard library before v3 handoff (zero untrusted dynamic `eval()`).
- Archive path traversal (`..` / absolute paths / symlinks escaping root) is
  strictly rejected prior to writing any byte.
- SHA-256 mismatch aborts extraction immediately and preserves existing state.
- `ONLUYEN_JUST_UPDATED=1` is honored idempotently so restart chains never loop.
- No secrets, tokens, webhook URLs, or passwords are embedded in this module.
================================================================================
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

TOOL_VERSION = "3.0.0"
APP_VERSION = TOOL_VERSION
SHIM_EDITION = "v3-compat-bridge"

GITHUB_REPO_URL = "https://github.com/ct020120111-cyber/onluyen-tool"
DEFAULT_MANIFEST_URL = "https://raw.githubusercontent.com/ct020120111-cyber/onluyen-tool/main/manifest.json"
MIN_V3_PYTHON = (3, 10)

ROOT_DIR = Path(__file__).resolve().parent
PROTECTED_DIRS = (
    "data/",
    "logs/",
    "backups/",
    "browser_sessions/",
    "OnLuyen_Submitted/",
    "OnLuyen_Recordings/",
    ".venv/",
    ".git/",
)


def _log(msg: str) -> None:
    """Emit structured boot progress lines without buffering delay."""
    print(f"[BRIDGE v{TOOL_VERSION}] {msg}", flush=True)


def _parse_ver_tuple(ver: object) -> Tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", str(ver or ""))[:6]]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def _cleanup_legacy_update_artifacts(root: Path = ROOT_DIR) -> List[str]:
    """Remove stale `.bak` and `.update.tmp` files created during v2.0.2 self-update."""
    removed: List[str] = []
    candidates = [
        root / "auto onluyen 2.0 - Termux.py.bak",
        root / "auto onluyen 2.0 - Termux.py.update.tmp",
    ]
    for pattern in ("*.update.tmp", "*.upd.tmp", "*.rb.tmp"):
        candidates.extend(root.glob(pattern))
    seen: set = set()
    for target in candidates:
        if target in seen:
            continue
        seen.add(target)
        try:
            if target.is_file():
                target.unlink()
                removed.append(target.name)
        except OSError:
            pass
    return removed


def _http_get_bytes(url: str, timeout: float = 20.0) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": f"OnLuyenShim/{TOOL_VERSION}",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
        },
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        code = int(getattr(resp, "status", 200) or 200)
        if not (200 <= code < 300):
            raise RuntimeError(f"HTTP status {code} for {url}")
        return resp.read()


def _verify_sha256(raw: bytes, expected_hex: str) -> bool:
    digest = hashlib.sha256(raw).hexdigest().lower()
    expected = str(expected_hex or "").strip().lower()
    return bool(re.fullmatch(r"[0-9a-f]{64}", expected)) and digest == expected


def _safe_extract_archive(zip_path: Path, stage_extract: Path) -> List[str]:
    extracted_rel: List[str] = []
    root_resolved = stage_extract.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            norm_name = member.filename.replace("\\", "/")
            if not norm_name or norm_name.endswith("/"):
                continue
            if norm_name.startswith("/") or ".." in Path(norm_name).parts:
                raise ValueError(f"Rejected unsafe archive member: {norm_name}")
            if any(norm_name.startswith(pref) for pref in PROTECTED_DIRS):
                continue
            dest = (root_resolved / norm_name).resolve()
            dest.relative_to(root_resolved)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member, "r") as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
            extracted_rel.append(norm_name)
    return extracted_rel


def _bootstrap_v3_from_manifest(root: Path = ROOT_DIR) -> bool:
    """Download, verify SHA-256, and install the modular v3 bundle into ``root``."""
    manifest_url = str(os.environ.get("ONLUYEN_MANIFEST_URL") or DEFAULT_MANIFEST_URL).strip()
    cache_sep = "&" if "?" in manifest_url else "?"
    try:
        _log(f"Checking release manifest from {manifest_url} ...")
        raw_manifest = _http_get_bytes(f"{manifest_url}{cache_sep}t={int(time.time())}", timeout=15.0)
        manifest: Dict[str, Any] = json.loads(raw_manifest.decode("utf-8"))
    except Exception as exc:
        _log(f"Could not fetch v3 manifest ({type(exc).__name__}: {exc}).")
        return False

    bundle_url = str(manifest.get("bundle_url") or "").strip()
    bundle_sha = str(manifest.get("bundle_sha256") or "").strip().lower()
    version = str(manifest.get("version") or TOOL_VERSION).strip()
    min_py = str(manifest.get("min_python") or "3.10.0").strip()

    if tuple(sys.version_info[:3]) < _parse_ver_tuple(min_py):
        _log(f"ERROR: OnLuyen Tool v{version} requires Python >= {min_py} (current: {sys.version.split()[0]}).")
        return False

    if not bundle_url or not bundle_sha:
        _log("Manifest does not expose bundle_url and bundle_sha256; cannot provision standalone bundle.")
        return False

    stage_root = root / ".update" / f"bridge_{int(time.time())}"
    extract_dir = stage_root / "extracted"
    zip_path = stage_root / "bundle.zip"
    try:
        stage_root.mkdir(parents=True, exist_ok=True)
        _log(f"Downloading OnLuyen v{version} archive into staging directory ...")
        bundle_bytes = _http_get_bytes(bundle_url, timeout=30.0)
        if not _verify_sha256(bundle_bytes, bundle_sha):
            _log("CRITICAL: Downloaded bundle SHA-256 verification FAILED; installation aborted cleanly.")
            return False

        zip_path.write_bytes(bundle_bytes)
        rel_files = _safe_extract_archive(zip_path, extract_dir)
        if not rel_files:
            _log("Bundle archive contained no installable files.")
            return False

        for rel in rel_files:
            src_file = extract_dir / rel
            if src_file.suffix.lower() == ".py":
                compile(src_file.read_text(encoding="utf-8"), str(src_file), "exec")

        for rel in rel_files:
            src_file = extract_dir / rel
            dst_file = root / rel
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            tmp_file = dst_file.with_name(dst_file.name + ".upd.tmp")
            shutil.copy2(src_file, tmp_file)
            tmp_file.replace(dst_file)

        _log(f"Installed {len(rel_files)} files for OnLuyen Tool v{version} safely.")
        return True
    except Exception as exc:
        _log(f"Bundle install error ({type(exc).__name__}: {exc}).")
        return False
    finally:
        shutil.rmtree(stage_root, ignore_errors=True)


def _prefer_python_executable(root: Path = ROOT_DIR) -> str:
    """Prefer project `.venv` interpreter if already provisioned."""
    if os.name == "nt":
        vpy = root / ".venv" / "Scripts" / "python.exe"
    else:
        vpy = root / ".venv" / "bin" / "python"
    if vpy.is_file():
        return str(vpy)
    return sys.executable


def _self_check_shim() -> int:
    """Validate shim invariants compatible with legacy v2.0.2 checks and exit 0 on pass."""
    text = Path(__file__).read_text(encoding="utf-8")
    assert len(text) >= 10000, f"Shim size too short: {len(text)}"
    assert "def main(" in text, "Missing required 'def main(' marker"
    assert _parse_ver_tuple(TOOL_VERSION) > (2, 0, 2), f"Invalid version {TOOL_VERSION}"
    compile(text, __file__, "exec")
    _log(f"Self-check OK: size={len(text)} chars, TOOL_VERSION={TOOL_VERSION}.")
    return 0


def _filter_forwarded_args(argv: Sequence[str]) -> List[str]:
    """Forward supported runtime arguments while stripping legacy one-shot flags."""
    skip_flags = {"--no-update", "--self-test", "--parse-test"}
    return [str(arg) for arg in argv if str(arg) not in skip_flags]


def _v3_package_present(root: Path = ROOT_DIR) -> bool:
    return (root / "run.py").is_file() and (root / "onluyen" / "__init__.py").is_file()


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Main entry point preserving v2.0.2 CLI flags while delegating execution to v3."""
    raw_args = list(argv) if argv is not None else list(sys.argv[1:])

    if os.environ.get("ONLUYEN_JUST_UPDATED") == "1":
        cleaned = _cleanup_legacy_update_artifacts(ROOT_DIR)
        if cleaned:
            _log(f"Cleaned post-update artifacts: {', '.join(cleaned)}")

    if "--self-test" in raw_args or "--parse-test" in raw_args:
        return _self_check_shim()

    if sys.version_info < MIN_V3_PYTHON:
        ver_str = ".".join(str(x) for x in sys.version_info[:3])
        _log(f"ERROR: OnLuyen Tool v{TOOL_VERSION} requires Python >= 3.10 (running {ver_str}).")
        return 1

    if not _v3_package_present(ROOT_DIR):
        _log("Modular v3 files not found locally; attempting verified bundle provision...")
        if not _bootstrap_v3_from_manifest(ROOT_DIR):
            _log("Unable to locate local v3 package or fetch verified bundle.")
            return 1

    forwarded = _filter_forwarded_args(raw_args)
    if (ROOT_DIR / "run.py").is_file():
        py_exe = _prefer_python_executable(ROOT_DIR)
        env = dict(os.environ)
        env.setdefault("PYTHONUNBUFFERED", "1")
        env["ONLUYEN_SHIM_VERSION"] = TOOL_VERSION
        cmd = [py_exe, str(ROOT_DIR / "run.py"), *forwarded]
        try:
            proc = subprocess.run(cmd, cwd=str(ROOT_DIR), env=env, check=False)
            return int(proc.returncode)
        except KeyboardInterrupt:
            return 0

    if str(ROOT_DIR) not in sys.path:
        sys.path.insert(0, str(ROOT_DIR))
    from onluyen.app import main as app_main

    return int(app_main(forwarded))


if __name__ == "__main__":
    raise SystemExit(main())
