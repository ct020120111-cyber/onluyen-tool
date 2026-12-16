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
    "https://raw.githubusercontent.com/ct020120111-cyber/onluyen-tool/main/manifest.json"
)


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
        try:
            status, _hdrs, raw = http_request(
                "GET",
                f"{url}?t={int(time.time())}",
                timeout=timeout,
                headers={"User-Agent": f"OnLuyenUpdater/{self.current_version}", "Cache-Control": "no-cache"},
            )
            if not 200 <= int(status) < 300:
                return None, f"Không tải được manifest (HTTP {status})."
            parsed = json.loads(raw.decode("utf-8"))
        except (NetError, ValueError, UnicodeDecodeError) as exc:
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
        user_ch = str(self.config.get("update_channel") or "stable").lower()
        if user_ch == "stable" and manifest.channel != "stable":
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
        newer = parse_version_tuple(manifest.version) > parse_version_tuple(self.current_version)
        return {
            "ok": True,
            "current_version": self.current_version,
            "remote_version": manifest.version,
            "has_update": newer,
            "channel": manifest.channel,
            "release_notes": manifest.release_notes,
            "message": (f"Có bản cập nhật mới v{manifest.version}!" if newer else f"Đang ở phiên bản mới nhất (v{self.current_version})."),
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
