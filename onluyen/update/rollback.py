"""Rollback helpers and bad-version blacklist to recover cleanly from failed updates."""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Any

from onluyen.utils.atomic import atomic_write_json
from onluyen.utils.logging_setup import log_event
from onluyen.utils.paths import AppPaths, get_paths


def get_bad_versions(paths: AppPaths | None = None) -> dict[str, dict[str, Any]]:
    p = paths or get_paths()
    if not p.bad_versions_file.is_file():
        return {}
    try:
        data = json.loads(p.bad_versions_file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def mark_bad_version(version: str, reason: str, paths: AppPaths | None = None) -> None:
    """Record a failed version so automatic updater does not retry the broken release."""
    p = paths or get_paths()
    p.ensure_dirs()
    bad = get_bad_versions(p)
    bad[str(version)] = {"reason": str(reason or "health_check_failed")[:240], "marked_at": time.time()}
    atomic_write_json(p.bad_versions_file, bad, indent=2)


def read_version_state(paths: AppPaths | None = None) -> dict[str, Any]:
    p = paths or get_paths()
    if not p.version_file.is_file():
        return {}
    try:
        data = json.loads(p.version_file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_version_state(state: dict[str, Any], paths: AppPaths | None = None) -> None:
    p = paths or get_paths()
    p.ensure_dirs()
    atomic_write_json(p.version_file, state, indent=2)


def _restore_tree(src_dir: Path, root_dir: Path) -> list[str]:
    restored: list[str] = []
    for item in src_dir.rglob("*"):
        if not item.is_file():
            continue
        rel = item.relative_to(src_dir)
        dest = root_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".rb.tmp")
        shutil.copy2(item, tmp)
        tmp.replace(dest)
        restored.append(rel.as_posix())
    return restored


def rollback_to_previous(
    reason: str = "manual_rollback",
    paths: AppPaths | None = None,
) -> tuple[bool, str]:
    """Restore previous release snapshot from ``releases/`` and blacklist the broken version."""
    p = paths or get_paths()
    state = read_version_state(p)
    prev_ver = str(state.get("previous_version") or "").strip()
    cur_ver = str(state.get("current_version") or state.get("pending_version") or "").strip()
    snap_dir = Path(str(state.get("previous_backup_dir") or ""))
    if not snap_dir.is_dir():
        if prev_ver:
            snap_dir = p.releases_dir / f"v{prev_ver}"
    if not snap_dir.is_dir():
        return False, "Không tìm thấy bản sao lưu phiên bản trước để hoàn tác."

    restored = _restore_tree(snap_dir, p.root)
    if cur_ver and cur_ver != prev_ver:
        mark_bad_version(cur_ver, reason, paths=p)

    state.update(
        {
            "current_version": prev_ver or "unknown",
            "pending_version": "",
            "last_rollback_reason": reason,
            "last_rollback_at": time.time(),
        }
    )
    write_version_state(state, paths=p)
    log_event("SYSTEM", f"Rolled back update from v{cur_ver} -> v{prev_ver} ({len(restored)} files, reason={reason})", paths=p)
    return True, f"Đã hoàn tác về phiên bản v{prev_ver or '?'} ({len(restored)} tệp)."
