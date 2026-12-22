"""Update checker service respecting channels, min_python, staged rollouts, and bad-version guard."""

from __future__ import annotations

import json
import os
import threading
import time
from typing import Any

from onluyen import APP_VERSION
from onluyen.auth.device import stable_host_device_id
from onluyen.config import ConfigStore, get_config
from onluyen.update.installer import stage_and_apply_bundle
from onluyen.update.manifest import (
    UpdateManifest,
    parse_version_tuple,
    python_meets_minimum,
    should_participate_in_rollout,
    validate_manifest,
)
from onluyen.update.rollback import get_bad_versions, read_version_state, write_version_state
from onluyen.utils.net import NetError, http_request
from onluyen.utils.paths import AppPaths, get_paths

DEFAULT_MANIFEST_URL = (
    "https://raw.githubusercontent.com/ct020120111-cyber/onluyen-tool/refactor/v3/manifest.json"
)
DEFAULT_RELEASES_URL = (
    "https://github.com/ct020120111-cyber/onluyen-tool/releases/tag/v3.0.0-beta.1"
)


def _is_android_apk_runtime() -> bool:
    return str(os.environ.get("ONLUYEN_ANDROID") or "").strip() == "1"


def _android_version_code() -> int:
    try:
        return max(0, int(str(os.environ.get("ONLUYEN_ANDROID_VERSION_CODE") or "0").strip() or 0))
    except ValueError:
        return 0


def _detect_local_code_diff(manifest: UpdateManifest, paths: AppPaths) -> bool:
    """Return True when desktop local ``onluyen/`` or ``run.py`` files differ from manifest hashes."""
    if not manifest.files:
        return False
    import hashlib

    root = paths.root
    checked = 0
    for rel, expected_sha in manifest.files.items():
        norm = str(rel).replace("\\", "/")
        if not (norm.startswith("onluyen/") or norm == "run.py"):
            continue
        fp = root / norm
        if not fp.is_file():
            continue
        try:
            actual = hashlib.sha256(fp.read_bytes()).hexdigest().lower()
        except OSError:
            continue
        checked += 1
        if actual != expected_sha:
            return True
    return False if checked == 0 else False


class UpdateManager:
    """Thread-safe coordinator for manifest check, staged bundle install, and status reporting."""

    def __init__(
        self,
        config: ConfigStore | None = None,
        paths: AppPaths | None = None,
        current_version: str = APP_VERSION,
    ) -> None:
        self.config = config or get_config()
        self.paths = paths or get_paths()
        self.current_version = current_version
        self._lock = threading.RLock()
        self._state: dict[str, Any] = {
            "current_version": current_version,
            "checking": False,
            "has_update": False,
            "remote_version": "",
            "message": "",
            "checked_at": 0.0,
        }

    def status(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._state)

    def confirm_boot_healthy(self) -> None:
        """Clear pending marker once the new process has cleanly booted."""
        state = read_version_state(self.paths)
        if state.get("pending_version"):
            state["pending_version"] = ""
            state["confirmed_at"] = time.time()
            write_version_state(state, paths=self.paths)

    def fetch_manifest(self, timeout: float = 12.0) -> tuple[UpdateManifest | None, str]:
        url = str(os.environ.get("ONLUYEN_MANIFEST_URL") or self.config.get("update_manifest_url") or DEFAULT_MANIFEST_URL).strip()
        sep = "&" if "?" in url else "?"
        try:
            resp = http_request(
                f"{url}{sep}t={int(time.time())}",
                method="GET",
                timeout=timeout,
                headers={"User-Agent": f"OnLuyenUpdater/{self.current_version}", "Cache-Control": "no-cache"},
            )
            if not 200 <= int(resp.status) < 300:
                return None, f"Không tải được manifest (HTTP {resp.status})."
            parsed = json.loads(resp.body.decode("utf-8"))
        except NetError as exc:
            if exc.status:
                return None, f"Không tải được manifest (HTTP {exc.status})."
            return None, f"Lỗi tải manifest: {type(exc).__name__}"
        except (ValueError, UnicodeDecodeError) as exc:
            return None, f"Lỗi tải manifest: {type(exc).__name__}"
        return validate_manifest(parsed)

    def evaluate_manifest(self, manifest: UpdateManifest) -> dict[str, Any]:
        bad = get_bad_versions(self.paths)
        if manifest.paused:
            return {
                "ok": True,
                "current_version": self.current_version,
                "remote_version": manifest.version,
                "has_update": False,
                "paused": True,
                "message": "Kênh cập nhật hiện đang tạm dừng bởi quản trị viên.",
            }
        if manifest.version in bad:
            return {
                "ok": True,
                "current_version": self.current_version,
                "remote_version": manifest.version,
                "has_update": False,
                "message": f"Phiên bản v{manifest.version} từng gặp lỗi và đã bị đánh dấu bỏ qua.",
            }
        manifest_url = str(os.environ.get("ONLUYEN_MANIFEST_URL") or self.config.get("update_manifest_url") or DEFAULT_MANIFEST_URL).strip()
        is_android = _is_android_apk_runtime()
        user_ch = str(self.config.get("update_channel") or "beta").lower()
        on_v3_beta_branch = ("/refactor/v3/" in manifest_url) or is_android
        if user_ch == "stable" and manifest.channel != "stable" and not on_v3_beta_branch:
            return {
                "ok": True,
                "current_version": self.current_version,
                "remote_version": manifest.version,
                "has_update": False,
                "message": f"Bản v{manifest.version} thuộc kênh {manifest.channel} (bạn đang ở kênh stable).",
            }
        if not python_meets_minimum(manifest.min_python):
            return {
                "ok": False,
                "current_version": self.current_version,
                "remote_version": manifest.version,
                "has_update": False,
                "message": f"Bản v{manifest.version} yêu cầu Python >= {manifest.min_python}.",
            }
        dev_id = stable_host_device_id(self.paths)
        if not should_participate_in_rollout(dev_id, manifest.version, manifest.rollout_percent):
            return {
                "ok": True,
                "current_version": self.current_version,
                "remote_version": manifest.version,
                "has_update": False,
                "message": "Chưa đến lượt thiết bị của bạn trong đợt rollout.",
            }
        ver_state = read_version_state(self.paths)
        local_bundle_sha = str(ver_state.get("installed_bundle_sha256") or "").strip().lower()
        remote_bundle_sha = str(manifest.bundle_sha256 or "").strip().lower()
        newer_ver = parse_version_tuple(manifest.version) > parse_version_tuple(self.current_version)
        same_ver = parse_version_tuple(manifest.version) == parse_version_tuple(self.current_version)

        cur_build_code = _android_version_code() if is_android else 0
        rem_build_code = int(manifest.apk_version_code or 0)
        installed_ota_code = int(ver_state.get("installed_ota_build_code") or 0) if is_android else 0
        effective_build_code = max(cur_build_code, installed_ota_code)
        ota_hash_changed = bool(
            is_android
            and remote_bundle_sha
            and local_bundle_sha
            and local_bundle_sha != remote_bundle_sha
        )
        apk_newer = bool(
            is_android
            and rem_build_code > 0
            and effective_build_code > 0
            and rem_build_code > effective_build_code
        )

        differs_hash = False
        if same_ver:
            if ota_hash_changed:
                differs_hash = True
            elif not is_android and local_bundle_sha and remote_bundle_sha and local_bundle_sha != remote_bundle_sha:
                differs_hash = True
            elif not is_android and manifest.files and _detect_local_code_diff(manifest, self.paths):
                differs_hash = True

        has_update = bool(newer_ver or apk_newer or differs_hash)
        download_url = manifest.bundle_url or manifest.apk_url or manifest.notes_url or DEFAULT_RELEASES_URL
        if (apk_newer or ota_hash_changed) and not newer_ver:
            if is_android:
                msg = f"Có bản cập nhật code OTA mới v{manifest.version} (Build {rem_build_code or effective_build_code}) — tải & thay code trực tiếp, không cần cài APK!"
            else:
                msg = f"Có bản cập nhật mới v{manifest.version}!"
        elif differs_hash and not newer_ver:
            msg = f"Có bản cập nhật mã nguồn mới trên GitHub cho v{manifest.version}!"
        elif newer_ver:
            msg = f"Có bản cập nhật mới v{manifest.version}!"
        else:
            suffix = f" · Build {effective_build_code}" if (is_android and effective_build_code > 0) else ""
            msg = f"Đang ở phiên bản mới nhất (v{self.current_version}{suffix})."
        return {
            "ok": True,
            "current_version": self.current_version,
            "remote_version": manifest.version,
            "current_build_code": effective_build_code,
            "remote_build_code": rem_build_code,
            "differs_hash": differs_hash,
            "has_update": has_update,
            "ota_supported": is_android,
            "channel": manifest.channel,
            "release_notes": manifest.release_notes,
            "is_android": is_android,
            "bundle_sha256": remote_bundle_sha,
            "apk_url": manifest.apk_url,
            "download_url": download_url,
            "message": msg,
        }

    def check_for_update(self, timeout: float = 12.0) -> dict[str, Any]:
        with self._lock:
            self._state["checking"] = True
        try:
            manifest, err = self.fetch_manifest(timeout=timeout)
            if manifest is None:
                res = {"ok": False, "current_version": self.current_version, "has_update": False, "message": err}
            else:
                res = self.evaluate_manifest(manifest)
            with self._lock:
                self._state.update({**res, "checking": False, "checked_at": time.time()})
            return dict(res)
        finally:
            with self._lock:
                self._state["checking"] = False

    def apply_update(self, force: bool = False, timeout: float = 20.0) -> tuple[bool, str, dict[str, Any]]:
        manifest, err = self.fetch_manifest(timeout=timeout)
        if manifest is None:
            return False, err, {}
        ev = self.evaluate_manifest(manifest)
        if not ev.get("ok"):
            return False, str(ev.get("message") or "Không đủ điều kiện cập nhật."), {}
        if not force and not ev.get("has_update"):
            return False, str(ev.get("message") or "Không có bản cập nhật mới."), {}
        return stage_and_apply_bundle(manifest, self.current_version, paths=self.paths, timeout=timeout)
