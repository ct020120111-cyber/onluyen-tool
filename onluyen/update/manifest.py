"""Update manifest parser, semantic version comparator, min-Python check, and rollout gate."""

from __future__ import annotations

import hashlib
import re
import sys
from dataclasses import dataclass, field
from typing import Any


def parse_version_tuple(version: object) -> tuple[int, ...]:
    """Convert semantic version string like ``'3.0.0'`` to padded int tuple ``(3, 0, 0)``."""
    nums = [int(x) for x in re.findall(r"\d+", str(version or ""))[:6]]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


@dataclass
class UpdateManifest:
    """Validated remote release manifest schema."""

    version: str
    channel: str = "stable"
    min_python: str = "3.10.0"
    rollout_percent: int = 100
    paused: bool = False
    bundle_url: str = ""
    bundle_sha256: str = ""
    bundle_size: int = 0
    apk_url: str = ""
    apk_sha256: str = ""
    apk_version_code: int = 0
    notes_url: str = ""
    release_notes: str = ""
    published_at: str = ""
    files: dict[str, str] = field(default_factory=dict)


def validate_manifest(raw: Any) -> tuple[UpdateManifest | None, str]:
    """Validate untrusted JSON manifest object and check version/checksum formatting."""
    if not isinstance(raw, dict):
        return None, "Manifest phải là JSON object."
    ver = str(raw.get("version") or "").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:[-+.\w]*)?", ver):
        return None, "Phiên bản trong manifest không hợp lệ."
    channel = str(raw.get("channel") or "stable").strip().lower()
    if channel not in ("stable", "beta"):
        return None, "Kênh phát hành phải là stable hoặc beta."
    min_py = str(raw.get("min_python") or "3.10.0").strip()
    if not re.fullmatch(r"\d+\.\d+(?:\.\d+)?", min_py):
        return None, "min_python không hợp lệ."
    try:
        rollout = int(raw.get("rollout_percent", 100))
    except (TypeError, ValueError):
        return None, "rollout_percent phải là số nguyên 0..100."
    if not 0 <= rollout <= 100:
        return None, "rollout_percent phải nằm trong 0..100."

    bundle_url = str(raw.get("bundle_url") or "").strip()
    bundle_sha = str(raw.get("bundle_sha256") or "").strip().lower()
    if bundle_url and not re.match(r"^https?://\S+$", bundle_url, re.I):
        return None, "bundle_url phải là URL http:// hoặc https://."
    if bundle_sha and not re.fullmatch(r"[0-9a-f]{64}", bundle_sha):
        return None, "bundle_sha256 phải đủ 64 ký tự hex SHA-256."
    if bundle_url and not bundle_sha:
        return None, "bundle_url bắt buộc phải đi kèm bundle_sha256."

    apk_url = str(raw.get("apk_url") or "").strip()
    apk_sha = str(raw.get("apk_sha256") or "").strip().lower()
    if apk_url and not re.match(r"^https?://\S+$", apk_url, re.I):
        return None, "apk_url phải là URL http:// hoặc https://."
    if apk_sha and not re.fullmatch(r"[0-9a-f]{64}", apk_sha):
        return None, "apk_sha256 phải đủ 64 ký tự hex SHA-256."

    try:
        apk_version_code = max(0, int(raw.get("apk_version_code") or 0))
    except (TypeError, ValueError):
        apk_version_code = 0

    files_in = raw.get("files") or {}
    if not isinstance(files_in, dict):
        return None, "Trường files phải là dict."
    clean_files: dict[str, str] = {}
    for rel_path, digest in files_in.items():
        d_low = str(digest or "").strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", d_low):
            return None, f"SHA-256 không hợp lệ cho file {rel_path}."
        clean_files[str(rel_path)] = d_low

    return (
        UpdateManifest(
            version=ver,
            channel=channel,
            min_python=min_py,
            rollout_percent=rollout,
            paused=bool(raw.get("paused", False)),
            bundle_url=bundle_url,
            bundle_sha256=bundle_sha,
            bundle_size=max(0, int(raw.get("bundle_size") or 0)),
            apk_url=apk_url,
            apk_sha256=apk_sha,
            apk_version_code=apk_version_code,
            notes_url=str(raw.get("notes_url") or "")[:500],
            release_notes=str(raw.get("release_notes") or "")[:2000],
            published_at=str(raw.get("published_at") or "")[:64],
            files=clean_files,
        ),
        "",
    )


def python_meets_minimum(min_python: str, current: tuple[int, ...] | None = None) -> bool:
    cur = current or tuple(sys.version_info[:3])
    req = parse_version_tuple(min_python)[: len(cur)]
    return tuple(cur[: len(req)]) >= tuple(req)


def should_participate_in_rollout(device_id: str, version: str, rollout_percent: int) -> bool:
    """Deterministic hash bucketing (0..99) for staged percentage rollouts."""
    pct = max(0, min(100, int(rollout_percent)))
    if pct >= 100:
        return True
    if pct <= 0:
        return False
    digest = hashlib.sha256(f"{device_id}:{version}".encode("utf-8")).digest()
    bucket = int.from_bytes(digest[:2], "big") % 100
    return bucket < pct
