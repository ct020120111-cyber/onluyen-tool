"""Centralized filesystem paths, platform detection, and legacy layout migration.

Public interface:
- ``AppPaths``: immutable-like dataclass holding canonical project paths.
- ``detect_platform()``: returns ``windows``, ``linux``, or ``termux`` plus arch/sandbox hints.
- ``get_paths(root=None)`` / ``set_paths_override(paths)``: resolve paths respecting ``ONLUYEN_HOME`` and ``ONLUYEN_DATA_DIR``.
- ``migrate_storage_layout(paths=None)``: moves loose v1/v2 root files cleanly into ``data/``, ``logs/``, ``backups/``.
"""

from __future__ import annotations

import logging
import os
import platform
import shutil
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

_LOGGER = logging.getLogger("onluyen.paths")
_PATHS_LOCK = threading.RLock()
_PATHS_OVERRIDE: AppPaths | None = None


@dataclass(frozen=True)
class PlatformInfo:
    """Detected OS platform, CPU architecture, and runtime environment flags."""

    os_name: str  # 'windows' | 'linux' | 'termux' | 'darwin'
    arch: str
    is_termux: bool
    is_windows: bool
    is_linux: bool
    has_display: bool


def detect_platform() -> PlatformInfo:
    """Identify the current execution platform (Windows, Linux, or Termux/Android)."""
    prefix = str(os.environ.get("PREFIX") or "")
    is_termux = bool(
        os.environ.get("TERMUX_VERSION")
        or os.environ.get("ANDROID_ROOT")
        or "com.termux" in prefix
        or Path("/data/data/com.termux").exists()
    )
    sys_low = platform.system().lower()
    is_windows = os.name == "nt" or sys_low.startswith("win")
    is_linux = (sys_low == "linux") and not is_termux
    if is_termux:
        os_name = "termux"
    elif is_windows:
        os_name = "windows"
    elif sys_low == "darwin":
        os_name = "darwin"
    else:
        os_name = "linux"
    has_display = True if is_windows else bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    return PlatformInfo(
        os_name=os_name,
        arch=platform.machine() or "unknown",
        is_termux=is_termux,
        is_windows=is_windows,
        is_linux=is_linux,
        has_display=has_display,
    )


@dataclass
class AppPaths:
    """Canonical directory and file layout anchored to a project/data root."""

    root: Path
    data_dir: Path
    logs_dir: Path
    answers_dir: Path
    backups_dir: Path
    screenshot_dir: Path
    releases_dir: Path
    update_tmp_dir: Path
    browser_sessions_dir: Path

    @property
    def key_file(self) -> Path:
        return self.data_dir / "api_key.txt"

    @property
    def model_file(self) -> Path:
        return self.data_dir / "model.txt"

    @property
    def openai_model_file(self) -> Path:
        return self.data_dir / "openai_model.txt"

    @property
    def ai_config_file(self) -> Path:
        return self.data_dir / "ai_config.txt"

    @property
    def openai_key_file(self) -> Path:
        return self.data_dir / "openai_api_key.txt"

    @property
    def groq_key_file(self) -> Path:
        return self.data_dir / "groq_api_key.txt"

    @property
    def dashboard_settings_file(self) -> Path:
        return self.data_dir / "dashboard_settings.json"

    @property
    def secrets_file(self) -> Path:
        return self.data_dir / "secrets.json"

    @property
    def dashboard_history_file(self) -> Path:
        return self.data_dir / "onluyen_question_history.json"

    @property
    def dashboard_stats_file(self) -> Path:
        return self.data_dir / "onluyen_account_stats.json"

    @property
    def tool_auth_file(self) -> Path:
        return self.data_dir / "tool_users.json"

    @property
    def auth_db_file(self) -> Path:
        return self.data_dir / "onluyen_rukya.db"

    @property
    def device_id_file(self) -> Path:
        return self.data_dir / ".onluyen_device_id"

    @property
    def discord_state_file(self) -> Path:
        return self.data_dir / "discord_state.json"

    @property
    def discord_commands_file(self) -> Path:
        return self.data_dir / "discord_commands.json"

    @property
    def listening_cache_file(self) -> Path:
        return self.data_dir / "listening_transcripts.json"

    @property
    def system_log_file(self) -> Path:
        return self.logs_dir / "rukya_system.log"

    @property
    def app_log_file(self) -> Path:
        return self.logs_dir / "app.log"

    @property
    def boot_log_file(self) -> Path:
        return self.logs_dir / "boot.log"

    @property
    def version_file(self) -> Path:
        return self.data_dir / "version.json"

    @property
    def bad_versions_file(self) -> Path:
        return self.data_dir / "bad_versions.json"

    def ensure_dirs(self) -> None:
        """Create standard writable runtime folders if absent."""
        for folder in (
            self.data_dir,
            self.logs_dir,
            self.answers_dir,
            self.backups_dir,
            self.screenshot_dir,
            self.browser_sessions_dir,
        ):
            folder.mkdir(parents=True, exist_ok=True)


def build_paths(root: Path | str | None = None, data_dir: Path | str | None = None) -> AppPaths:
    """Construct ``AppPaths`` from explicit paths or environment overrides."""
    if getattr(sys, "frozen", False):
        default_root = Path(sys.executable).resolve().parent
    else:
        default_root = Path(__file__).resolve().parents[2]
    env_home = str(os.environ.get("ONLUYEN_HOME") or "").strip()
    resolved_root = Path(root or env_home or default_root).resolve()
    env_data = str(os.environ.get("ONLUYEN_DATA_DIR") or "").strip()
    resolved_data = Path(data_dir or env_data or (resolved_root / "data")).resolve()
    logs_dir = resolved_root / "logs"
    return AppPaths(
        root=resolved_root,
        data_dir=resolved_data,
        logs_dir=logs_dir,
        answers_dir=logs_dir / "answers",
        backups_dir=resolved_root / "backups",
        screenshot_dir=resolved_root / "OnLuyen_Submitted",
        releases_dir=resolved_root / "releases",
        update_tmp_dir=resolved_root / ".update",
        browser_sessions_dir=resolved_root / "browser_sessions",
    )


def set_paths_override(paths: AppPaths | None) -> None:
    """Override process-wide ``AppPaths`` (primarily for isolated tests and CLI ``--data-dir``)."""
    global _PATHS_OVERRIDE
    with _PATHS_LOCK:
        _PATHS_OVERRIDE = paths


def get_paths(root: Path | str | None = None) -> AppPaths:
    """Return active ``AppPaths``, honoring overrides and environment variables."""
    with _PATHS_LOCK:
        if root is not None:
            return build_paths(root=root)
        if _PATHS_OVERRIDE is not None:
            return _PATHS_OVERRIDE
        return build_paths()


def migrate_storage_layout(paths: AppPaths | None = None) -> list[str]:
    """Move legacy loose files from project root into ``data/``, ``logs/``, and ``backups/`` once.

    Preserves exact v2.0.2 semantics (including appending/removing root ``boot.log`` and
    ``rukya_system.log`` if targets already exist) while avoiding silent exception swallowing.
    """
    p = paths or get_paths()
    try:
        p.ensure_dirs()
    except OSError as exc:
        _LOGGER.warning("Could not create runtime directories: %s", exc)
        return []

    moved: list[str] = []
    moves = [
        ("api_key.txt", p.key_file),
        ("model.txt", p.model_file),
        ("openai_model.txt", p.openai_model_file),
        ("ai_config.txt", p.ai_config_file),
        ("openai_api_key.txt", p.openai_key_file),
        ("groq_api_key.txt", p.groq_key_file),
        ("dashboard_settings.json", p.dashboard_settings_file),
        ("onluyen_question_history.json", p.dashboard_history_file),
        ("onluyen_account_stats.json", p.dashboard_stats_file),
        ("tool_users.json", p.tool_auth_file),
        ("onluyen_rukya.db", p.auth_db_file),
        (".onluyen_device_id", p.device_id_file),
        ("discord_state.json", p.discord_state_file),
        ("discord_commands.json", p.discord_commands_file),
        ("listening_transcripts.json", p.listening_cache_file),
        ("boot.log", p.boot_log_file),
        ("rukya_system.log", p.system_log_file),
        ("chrome_launch.log", p.logs_dir / "chrome_launch.log"),
        ("public_run.out.log", p.logs_dir / "public_run.out.log"),
        ("public_run.err.log", p.logs_dir / "public_run.err.log"),
    ]
    for name, target in moves:
        source = p.root / name
        if not source.is_file():
            continue
        try:
            if target.exists():
                if target.name in ("boot.log", "rukya_system.log"):
                    content = source.read_text(encoding="utf-8", errors="replace")
                    with open(target, "a", encoding="utf-8", errors="replace") as handle:
                        handle.write(content)
                    source.unlink()
                    moved.append(name)
                continue
            shutil.move(str(source), str(target))
            moved.append(name)
        except OSError as exc:
            _LOGGER.warning("Failed to migrate legacy file %s -> %s: %s", source, target, exc)

    for pattern, target_dir in (
        ("onluyen_ai_answers_*.txt", p.answers_dir),
        ("tool_users.json.bak*", p.backups_dir),
        ("onluyen_rukya.db-*", p.data_dir),
    ):
        for source in p.root.glob(pattern):
            if not source.is_file():
                continue
            target = target_dir / source.name
            if target.exists():
                continue
            try:
                shutil.move(str(source), str(target))
                moved.append(source.name)
            except OSError as exc:
                _LOGGER.warning("Failed to migrate legacy glob file %s: %s", source, exc)
    return moved
