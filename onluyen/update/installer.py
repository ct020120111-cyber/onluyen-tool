"""Staged SHA-256-verified archive installer with backup creation before swap."""

from __future__ import annotations

import hashlib
import os
import shutil
import time
import zipfile
from pathlib import Path
from typing import Any

from onluyen.update.manifest import UpdateManifest
from onluyen.update.rollback import read_version_state, write_version_state
from onluyen.utils.logging_setup import log_event
from onluyen.utils.net import NetError, http_request
from onluyen.utils.paths import AppPaths, get_paths

_PROTECTED_PREFIXES = (
    "data/",
    "logs/",
    "backups/",
    "browser_sessions/",
    "OnLuyen_Submitted/",
    "OnLuyen_Recordings/",
    "screenshots/",
    ".update/",
    "releases/",
    ".venv/",
    ".git/",
)


def verify_sha256_bytes(raw: bytes, expected_hex: str) -> bool:
    actual = hashlib.sha256(raw).hexdigest().lower()
    return actual == str(expected_hex or "").strip().lower()


def _safe_extract_zip(zip_path: Path, extract_dir: Path) -> list[Path]:
    extracted: list[Path] = []
    root_resolved = extract_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            name = member.filename.replace("\\", "/")
            if not name or name.endswith("/"):
                continue
            if name.startswith("/") or ".." in Path(name).parts:
                raise ValueError(f"Unsafe archive entry rejected: {name}")
            if any(name.startswith(pref) for pref in _PROTECTED_PREFIXES):
                continue
            target = (root_resolved / name).resolve()
            target.relative_to(root_resolved)
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member, "r") as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
            extracted.append(target)
    return extracted


def _backup_existing_files(rel_paths: list[str], root_dir: Path, backup_dir: Path) -> None:
    if backup_dir.exists():
        shutil.rmtree(backup_dir, ignore_errors=True)
    backup_dir.mkdir(parents=True, exist_ok=True)
    for rel in rel_paths:
        src = root_dir / rel
        if src.is_file():
            dst = backup_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)


def stage_and_apply_android_ota(
    manifest: UpdateManifest,
    current_version: str,
    paths: AppPaths | None = None,
    raw_bundle_bytes: bytes | None = None,
    timeout: float = 25.0,
) -> tuple[bool, str, dict[str, Any]]:
    """Download/verify the code zip and swap ``onluyen/`` inside ``<ONLUYEN_HOME>/ota/current`` (no APK install)."""
    p = paths or get_paths()
    p.ensure_dirs()
    ota_root = Path(os.environ.get("ONLUYEN_OTA_DIR") or (p.root / "ota" / "current")).parent
    ota_current = ota_root / "current"
    ota_prev = ota_root / "prev"
    ota_root.mkdir(parents=True, exist_ok=True)
    p.update_tmp_dir.mkdir(parents=True, exist_ok=True)

    stage_dir = p.update_tmp_dir / f"ota_{manifest.version}_{int(time.time())}"
    stage_dir.mkdir(parents=True, exist_ok=True)
    zip_path = stage_dir / "bundle.zip"
    extract_dir = stage_dir / "extracted"

    try:
        if raw_bundle_bytes is None:
            if not manifest.bundle_url:
                return False, "Manifest không chứa bundle_url.", {}
            resp = http_request(
                manifest.bundle_url,
                method="GET",
                timeout=timeout,
                headers={"User-Agent": f"OnLuyenOTA/{current_version}", "Cache-Control": "no-cache"},
            )
            if not 200 <= int(resp.status) < 300:
                return False, f"Tải gói code OTA thất bại (HTTP {resp.status}).", {}
            raw_bundle_bytes = resp.body

        if not verify_sha256_bytes(raw_bundle_bytes, manifest.bundle_sha256):
            return False, "Kiểm tra SHA-256 gói OTA THẤT BẠI — đã hủy cập nhật.", {}

        zip_path.write_bytes(raw_bundle_bytes)
        extracted_files = _safe_extract_zip(zip_path, extract_dir)
        ota_pkg = extract_dir / "onluyen"
        if not ota_pkg.is_dir():
            return False, "Gói OTA thiếu thư mục onluyen/.", {}

        applied_count = 0
        for fpath in extracted_files:
            rel = fpath.relative_to(extract_dir).as_posix()
            if not rel.startswith("onluyen/"):
                continue
            if rel in manifest.files and not verify_sha256_bytes(fpath.read_bytes(), manifest.files[rel]):
                return False, f"SHA-256 tệp `{rel}` không khớp manifest.", {}
            if fpath.suffix.lower() == ".py":
                compile(fpath.read_text(encoding="utf-8"), str(fpath), "exec")
            applied_count += 1

        if applied_count == 0:
            return False, "Không có tệp code mới nào trong gói OTA.", {}

        next_dir = ota_root / "next"
        shutil.rmtree(next_dir, ignore_errors=True)
        (next_dir / "onluyen").parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(ota_pkg, next_dir / "onluyen")

        if ota_prev.exists():
            shutil.rmtree(ota_prev, ignore_errors=True)
        if ota_current.exists():
            ota_current.replace(ota_prev)
        next_dir.replace(ota_current)

        state = read_version_state(p)
        state.update(
            {
                "previous_version": current_version,
                "current_version": manifest.version,
                "pending_version": manifest.version,
                "installed_bundle_sha256": str(manifest.bundle_sha256 or "").lower(),
                "installed_ota_build_code": int(manifest.apk_version_code or 0),
                "updated_at": time.time(),
            }
        )
        write_version_state(state, paths=p)
        log_event("SYSTEM", f"Applied Android OTA code bundle v{manifest.version} ({applied_count} files)", paths=p)
        return (
            True,
            f"Đã cập nhật code OTA v{manifest.version} ({applied_count} tệp) — đang tự khởi động lại app…",
            {
                "mode": "android_ota",
                "restart_required": True,
                "version": manifest.version,
                "files": applied_count,
                "bundle_sha256": str(manifest.bundle_sha256 or "").lower(),
            },
        )
    except (NetError, OSError, ValueError, SyntaxError, zipfile.BadZipFile) as exc:
        log_event("SYSTEM", "Android OTA update failed cleanly", error=exc, paths=p)
        return False, f"Cập nhật OTA thất bại: {type(exc).__name__}: {exc}", {}
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)


def stage_and_apply_bundle(
    manifest: UpdateManifest,
    current_version: str,
    paths: AppPaths | None = None,
    raw_bundle_bytes: bytes | None = None,
    timeout: float = 20.0,
) -> tuple[bool, str, dict[str, Any]]:
    """Download/verify a bundle in ``.update/``, back up replaced files, and swap atomically."""
    if str(os.environ.get("ONLUYEN_ANDROID") or "").strip() == "1":
        return stage_and_apply_android_ota(
            manifest,
            current_version,
            paths=paths,
            raw_bundle_bytes=raw_bundle_bytes,
            timeout=timeout,
        )
    p = paths or get_paths()
    p.ensure_dirs()
    p.update_tmp_dir.mkdir(parents=True, exist_ok=True)
    p.releases_dir.mkdir(parents=True, exist_ok=True)

    stage_dir = p.update_tmp_dir / f"stage_{manifest.version}_{int(time.time())}"
    stage_dir.mkdir(parents=True, exist_ok=True)
    zip_path = stage_dir / "bundle.zip"
    extract_dir = stage_dir / "extracted"

    try:
        if raw_bundle_bytes is None:
            if not manifest.bundle_url:
                return False, "Manifest không chứa bundle_url.", {}
            resp = http_request(
                manifest.bundle_url,
                method="GET",
                timeout=timeout,
                headers={"User-Agent": f"OnLuyenUpdater/{current_version}", "Cache-Control": "no-cache"},
            )
            if not 200 <= int(resp.status) < 300:
                return False, f"Tải gói cập nhật thất bại (HTTP {resp.status}).", {}
            raw_bundle_bytes = resp.body

        if not verify_sha256_bytes(raw_bundle_bytes, manifest.bundle_sha256):
            return False, "Kiểm tra SHA-256 gói cập nhật THẤT BẠI — đã hủy cài đặt để bảo vệ dữ liệu.", {}

        zip_path.write_bytes(raw_bundle_bytes)
        extracted_files = _safe_extract_zip(zip_path, extract_dir)
        if not extracted_files:
            return False, "Gói cập nhật trống hoặc không hợp lệ.", {}

        # Optional per-file SHA-256 verification and Python compile check inside staging dir
        rel_list: list[str] = []
        for fpath in extracted_files:
            rel = fpath.relative_to(extract_dir).as_posix()
            rel_list.append(rel)
            if rel in manifest.files:
                if not verify_sha256_bytes(fpath.read_bytes(), manifest.files[rel]):
                    return False, f"SHA-256 của tệp `{rel}` không khớp manifest.", {}
            if fpath.suffix.lower() == ".py":
                compile(fpath.read_text(encoding="utf-8"), str(fpath), "exec")

        backup_dir = p.releases_dir / f"v{current_version}"
        _backup_existing_files(rel_list, p.root, backup_dir)

        for rel in rel_list:
            src = extract_dir / rel
            dst = p.root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp_dst = dst.with_name(dst.name + ".upd.tmp")
            shutil.copy2(src, tmp_dst)
            tmp_dst.replace(dst)

        state = read_version_state(p)
        state.update(
            {
                "previous_version": current_version,
                "current_version": manifest.version,
                "pending_version": manifest.version,
                "installed_bundle_sha256": str(manifest.bundle_sha256 or "").lower(),
                "previous_backup_dir": str(backup_dir),
                "updated_at": time.time(),
            }
        )
        write_version_state(state, paths=p)
        log_event("SYSTEM", f"Staged & applied update v{current_version} -> v{manifest.version} ({len(rel_list)} files)", paths=p)
        return True, f"Đã cập nhật an toàn lên v{manifest.version} ({len(rel_list)} tệp).", {"version": manifest.version, "files": len(rel_list)}
    except (NetError, OSError, ValueError, SyntaxError, zipfile.BadZipFile) as exc:
        log_event("SYSTEM", "Update apply failed cleanly without corrupting live files", error=exc, paths=p)
        return False, f"Cập nhật thất bại: {type(exc).__name__}: {exc}", {}
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)
