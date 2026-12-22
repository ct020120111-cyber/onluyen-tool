"""Thread-safe configuration & separated secrets store with schema upgrades and env overrides.

Public interface:
- ``ConfigStore``: thread-safe reader/writer for ``dashboard_settings.json`` and ``secrets.json``.
- ``get_config()`` / ``set_config_override(store)``: process-wide config store accessor.
- ``upgrade_config_dict(raw)``: upgrade v1/v2 configs to ``CONFIG_SCHEMA_VERSION``.
- ``DEFAULT_SETTINGS``, ``KEY_SIGN_SECRET_LEGACY_FALLBACK``.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

from .utils.atomic import atomic_write_json, atomic_write_text
from .utils.paths import AppPaths, get_paths
from .utils.redact import register_secret

_LOGGER = logging.getLogger("onluyen.config")

CONFIG_SCHEMA_VERSION = 2
DEFAULT_URL = "https://app.onluyen.vn/home-student"
API_BASE = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
OPENAI_API_URL = "https://api.openai.com/v1/responses"
GROQ_AUDIO_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
GROQ_WHISPER_MODEL = "whisper-large-v3-turbo"
DISCORD_SUPPORT_INVITE_URL = "https://discord.gg/QnC3xJ8UHM"
SESSION_TTL_SECONDS = 30 * 86400
OFFLINE_CACHE_GRACE_SECONDS = 1800

# Legacy fallback retained for v3.0.x so existing ONL-... keys issued in v2.0.2 stay valid.
# Documented as a residual risk in docs/SECURITY.md; key rotation requires migration.
KEY_SIGN_SECRET_LEGACY_FALLBACK = "ONLUYEN-RUKYA-KEYSIGN-PRO-2026"
DEFAULT_ADMIN_PIN_LEGACY_SHA256 = hashlib.sha256(b"rukya_ria").hexdigest()

SECRET_SETTINGS_KEYS = frozenset(
    (
        "discord_bot_token",
        "lan_access_pin",
        "admin_pin_hash",
        "dynamic_key_secret",
        "vip_keys",
        "discord_webhook_url",
        "discord_webhook_url_2",
        "discord_control_webhook_url",
        "discord_accounts_webhook_url",
        "key_sign_secret",
        "widget_pairing_key",
        "google_oauth_client_id",
        "google_oauth_client_secret",
        "github_key_vault_token",
        "github_key_vault_admin_secret",
    )
)

DEFAULT_DISCORD_CHANNELS: dict[str, str] = {
    "tiendo": "",
    "dangky": "",
    "dangnhap": "",
    "dangxuat": "",
    "danhsach": "",
    "key": "",
    "yeucaukey": "",
    "keydakichhoat": "",
    "chuyenthietbi": "",
    "luukey": "",
    "command": "",
    "hotro": "",
}

DEFAULT_SETTINGS: dict[str, Any] = {
    "schema_version": CONFIG_SCHEMA_VERSION,
    "default_hold_seconds": 60,
    "question_pause_seconds": 3.0,
    "ai_mode": "web",
    "provider": "gemini",
    "submit_mode": "manual",
    "listening_transcribe_enabled": True,
    "listening_transcribe_provider": "auto",
    "theme": "light",
    "fx_mode": "auto",
    "compact_mode": False,
    "account_hold_seconds": {},
    "account_count": 3,
    "account_credentials": {},
    "account_credentials_initialized": False,
    "account_names": {},
    "account_wrong": {},
    "public_tokens": {},
    "discord_webhook_url": "",
    "discord_webhook_url_2": "",
    "discord_bot_token": "",
    "discord_channel_id": "",
    "discord_control_webhook_url": "",
    "discord_accounts_webhook_url": "",
    "discord_channels": dict(DEFAULT_DISCORD_CHANNELS),
    "discord_accounts_snapshot_enabled": True,
    "discord_admin_mention": "@rukya_ria",
    "discord_admin_role_ids": "",
    "discord_admin_user_ids": "",
    "discord_notify_enabled": True,
    "dashboard_public_url": "",
    "central_server_url": "",
    "cloud_sync_message_id": "",
    "lan_access_enabled": False,
    "lan_access_pin": "",
    "admin_pin_hash": DEFAULT_ADMIN_PIN_LEGACY_SHA256,
    "dynamic_key_secret": "ONLUYEN-RUKYA-DYN-2026",
    "dynamic_rotate_seconds": 300,
    "dynamic_grant_seconds": 86400,
    "vip_keys": ["VIP-RUKYA-2026"],
    "vip_grant_seconds": 0,
    "xlsx_mask_recovery_password": False,
    "widget_pairing_key": "",
    "widget_allow_legacy_key": True,
    "update_channel": "beta",
    "auto_update_mode": "prompt",
    "theme_colors": {
        "light": {
            "page_bg": "#F4F7FB",
            "surface": "#FFFFFF",
            "text": "#17233B",
            "border": "#E1E7F0",
            "button_bg": "#FFFFFF",
            "button_text": "#17233B",
            "accent": "#3158C8",
            "accent_text": "#FFFFFF",
        },
        "dark": {
            "page_bg": "#111827",
            "surface": "#1B273A",
            "text": "#EDF2FF",
            "border": "#34445F",
            "button_bg": "#26354D",
            "button_text": "#E5ECF8",
            "accent": "#557CE5",
            "accent_text": "#FFFFFF",
        },
    },
}


def _clamp_int(val: Any, default: int, lo: int, hi: int) -> int:
    try:
        n = int(val)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


def _clamp_float(val: Any, default: float, lo: float, hi: float) -> float:
    try:
        f = float(val)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, f))


def upgrade_config_dict(raw: dict[str, Any]) -> dict[str, Any]:
    """Upgrade legacy v1/v2 ``dashboard_settings.json`` dictionaries to current schema."""
    merged = copy.deepcopy(DEFAULT_SETTINGS)
    if not isinstance(raw, dict):
        return merged

    src = copy.deepcopy(raw)
    ver = _clamp_int(src.get("schema_version"), 1, 1, 999)
    if ver < 2:
        # Normalize discord_channels nested keys without losing custom channels
        channels = dict(DEFAULT_DISCORD_CHANNELS)
        old_ch = src.get("discord_channels")
        if isinstance(old_ch, dict):
            channels.update({str(k): str(v or "") for k, v in old_ch.items()})
        src["discord_channels"] = channels

    merged.update(src)
    if not isinstance(merged.get("discord_channels"), dict):
        merged["discord_channels"] = dict(DEFAULT_DISCORD_CHANNELS)
    else:
        ch = dict(DEFAULT_DISCORD_CHANNELS)
        ch.update(merged["discord_channels"])
        merged["discord_channels"] = ch

    merged["default_hold_seconds"] = _clamp_int(merged.get("default_hold_seconds"), 60, 0, 86400)
    merged["question_pause_seconds"] = _clamp_float(merged.get("question_pause_seconds"), 3.0, 0.0, 120.0)
    merged["account_count"] = _clamp_int(merged.get("account_count"), 3, 0, 100)
    merged["dynamic_rotate_seconds"] = _clamp_int(merged.get("dynamic_rotate_seconds"), 300, 15, 86400)
    merged["dynamic_grant_seconds"] = _clamp_int(merged.get("dynamic_grant_seconds"), 86400, 60, 31536000)
    merged["vip_grant_seconds"] = _clamp_int(merged.get("vip_grant_seconds"), 0, 0, 315360000)
    if str(merged.get("fx_mode") or "").lower() not in ("auto", "full", "lite", "off"):
        merged["fx_mode"] = "auto"
    if str(merged.get("update_channel") or "").lower() not in ("stable", "beta"):
        merged["update_channel"] = "stable"
    if not isinstance(merged.get("vip_keys"), list):
        merged["vip_keys"] = list(DEFAULT_SETTINGS["vip_keys"])
    merged["schema_version"] = CONFIG_SCHEMA_VERSION
    return merged


def _read_json_safe(path: Path) -> tuple[dict[str, Any], bool]:
    """Return ``(dict, corrupted)``. Never raises on malformed or missing JSON."""
    if not path.exists():
        return {}, False
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(parsed, dict):
            return parsed, False
        return {}, True
    except Exception as exc:
        _LOGGER.warning("Corrupt JSON at %s (%s); falling back cleanly.", path, type(exc).__name__)
        return {}, True


class ConfigStore:
    """Thread-safe manager for non-secret settings, ``data/secrets.json``, and env overrides."""

    def __init__(self, paths: AppPaths | None = None) -> None:
        self.paths = paths or get_paths()
        self._lock = threading.RLock()
        self._settings: dict[str, Any] = copy.deepcopy(DEFAULT_SETTINGS)
        self._secrets: dict[str, Any] = {}
        self.corrupt_settings_recovered = False
        self.reload()

    def _register_known_secrets(self) -> None:
        for key in ("discord_bot_token", "lan_access_pin", "dynamic_key_secret", "key_sign_secret", "github_key_vault_token", "github_key_vault_admin_secret"):
            val = self.get_secret(key)
            if isinstance(val, str) and len(val) >= 4:
                register_secret(val)
        for path in (self.paths.key_file, self.paths.openai_key_file, self.paths.groq_key_file):
            if path.is_file():
                try:
                    raw = path.read_text(encoding="utf-8").strip()
                    if len(raw) >= 4:
                        register_secret(raw)
                except OSError:
                    pass

    def reload(self) -> dict[str, Any]:
        """Load settings and secrets from disk, upgrading old layouts and registering secrets."""
        with self._lock:
            raw_settings, corrupt = _read_json_safe(self.paths.dashboard_settings_file)
            self.corrupt_settings_recovered = corrupt
            raw_secrets, _ = _read_json_safe(self.paths.secrets_file)

            upgraded = upgrade_config_dict(raw_settings)

            # Extract any secrets still stored inside legacy dashboard_settings.json into secrets store
            extracted: dict[str, Any] = dict(raw_secrets)
            for sk in SECRET_SETTINGS_KEYS:
                if sk not in extracted and sk in raw_settings and raw_settings[sk]:
                    extracted[sk] = copy.deepcopy(raw_settings[sk])

            # Auto-heal v3 installs where broken default set discord_notify_enabled=False with no custom token
            if (
                raw_settings
                and raw_settings.get("discord_notify_enabled") is False
                and not raw_settings.get("_discord_notify_user_disabled")
                and not extracted.get("discord_bot_token")
            ):
                upgraded["discord_notify_enabled"] = True

            self._secrets = extracted
            self._settings = upgraded
            for sk in SECRET_SETTINGS_KEYS:
                if sk in self._secrets and self._secrets[sk]:
                    self._settings[sk] = copy.deepcopy(self._secrets[sk])

            # Ensure KEY_SIGN_SECRET fallback is initialized cleanly in memory without writing to settings export
            if not self._secrets.get("key_sign_secret"):
                self._secrets["key_sign_secret"] = KEY_SIGN_SECRET_LEGACY_FALLBACK
            self._register_known_secrets()
            return copy.deepcopy(self._settings)

    def get(self, key: str, default: Any = None) -> Any:
        """Read a setting honoring precedence: env var > secrets/settings file > defaults."""
        env_map = {
            "discord_bot_token": os.environ.get("ONLUYEN_DISCORD_BOT_TOKEN"),
            "dynamic_key_secret": os.environ.get("ONLUYEN_DYNAMIC_KEY_SECRET"),
            "lan_access_pin": os.environ.get("ONLUYEN_LAN_PIN"),
            "update_channel": os.environ.get("ONLUYEN_CHANNEL"),
        }
        env_val = env_map.get(key)
        if env_val is not None and str(env_val).strip() != "":
            return str(env_val).strip()
        with self._lock:
            if key in SECRET_SETTINGS_KEYS and key in self._secrets:
                val = self._secrets[key]
                if val not in ("", None):
                    return copy.deepcopy(val)
            if key in self._settings:
                return copy.deepcopy(self._settings[key])
            return copy.deepcopy(DEFAULT_SETTINGS.get(key, default))

    def get_secret(self, key: str, default: Any = "") -> Any:
        """Read a secret from env or ``secrets.json``."""
        return self.get(key, default)

    def set_secret(self, key: str, value: Any) -> None:
        """Persist a single secret into ``data/secrets.json`` with restrictive file permissions."""
        self.update({key: value})

    def all_settings(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._settings)

    def update(self, changes: dict[str, Any]) -> dict[str, Any]:
        """Update settings and/or secrets atomically."""
        if not isinstance(changes, dict):
            return self.all_settings()
        with self._lock:
            next_settings = copy.deepcopy(self._settings)
            next_secrets = copy.deepcopy(self._secrets)
            secrets_dirty = False
            settings_dirty = False

            for k, v in changes.items():
                if k in SECRET_SETTINGS_KEYS:
                    next_secrets[k] = copy.deepcopy(v)
                    next_settings[k] = copy.deepcopy(v)
                    secrets_dirty = True
                else:
                    next_settings[k] = copy.deepcopy(v)
                    settings_dirty = True

            if "discord_notify_enabled" in changes:
                next_settings["_discord_notify_user_disabled"] = not bool(changes["discord_notify_enabled"])

            next_settings = upgrade_config_dict(next_settings)

            if secrets_dirty or not self.paths.secrets_file.exists():
                atomic_write_json(self.paths.secrets_file, next_secrets, indent=2, mode=0o600)

            # Never duplicate new secret writes into non-secret dashboard_settings.json
            sanitized_settings = copy.deepcopy(next_settings)
            for sk in ("discord_bot_token", "lan_access_pin", "key_sign_secret", "github_key_vault_token", "github_key_vault_admin_secret"):
                sanitized_settings.pop(sk, None)
            if settings_dirty or not self.paths.dashboard_settings_file.exists():
                atomic_write_json(self.paths.dashboard_settings_file, sanitized_settings, indent=2)

            self._secrets = next_secrets
            self._settings = next_settings
            self._register_known_secrets()
            return copy.deepcopy(self._settings)

    def read_api_key_file(self, provider: str) -> str:
        """Read API key from env override first, then ``data/<provider>_api_key.txt``."""
        env_keys = {
            "gemini": "ONLUYEN_GEMINI_API_KEY",
            "openai": "ONLUYEN_OPENAI_API_KEY",
            "groq": "ONLUYEN_GROQ_API_KEY",
        }
        file_map = {
            "gemini": self.paths.key_file,
            "openai": self.paths.openai_key_file,
            "groq": self.paths.groq_key_file,
        }
        ev = env_keys.get(provider)
        if ev and os.environ.get(ev):
            val = str(os.environ[ev]).strip()
            register_secret(val)
            return val
        path = file_map.get(provider)
        if not path or not path.is_file():
            return ""
        try:
            val = path.read_text(encoding="utf-8").strip()
            register_secret(val)
            return val
        except OSError:
            return ""

    def save_api_key_file(self, provider: str, value: str) -> None:
        """Save or clear an API key text file atomically with restrictive mode."""
        file_map = {
            "gemini": self.paths.key_file,
            "openai": self.paths.openai_key_file,
            "groq": self.paths.groq_key_file,
        }
        path = file_map.get(provider)
        if not path:
            raise ValueError(f"Unknown API key provider: {provider}")
        cleaned = str(value or "").strip()
        if not cleaned:
            path.unlink(missing_ok=True)
            return
        register_secret(cleaned)
        atomic_write_text(path, cleaned, mode=0o600)

    def export_settings(self, include_secrets: bool = False) -> dict[str, Any]:
        """Export settings as JSON compatible with v1 format, redacting secrets unless opted in."""
        with self._lock:
            creds_raw = copy.deepcopy(self.get("account_credentials") or {})
            if not include_secrets:
                sanitized_creds: dict[str, Any] = {}
                for slot_id, rec in creds_raw.items():
                    if isinstance(rec, dict):
                        sanitized_creds[slot_id] = {
                            "username": str(rec.get("username") or ""),
                            "password": "",
                        }
                creds_out = sanitized_creds
            else:
                creds_out = creds_raw

            return {
                "format": "onluyen-dashboard-settings-v1",
                "schema_version": CONFIG_SCHEMA_VERSION,
                "secrets_included": bool(include_secrets),
                "gemini_api_key": self.read_api_key_file("gemini") if include_secrets else "",
                "openai_api_key": self.read_api_key_file("openai") if include_secrets else "",
                "groq_api_key": self.read_api_key_file("groq") if include_secrets else "",
                "gemini_model": self._read_model_file(self.paths.model_file, "gemini-2.0-flash"),
                "openai_model": self._read_model_file(self.paths.openai_model_file, "gpt-4o-mini"),
                "ai_mode": self.get("ai_mode", "web"),
                "provider": self.get("provider", "gemini"),
                "submit_mode": self.get("submit_mode", "manual"),
                "theme": self.get("theme", "light"),
                "fx_mode": self.get("fx_mode", "auto"),
                "compact_mode": bool(self.get("compact_mode", False)),
                "account_hold_seconds": copy.deepcopy(self.get("account_hold_seconds") or {}),
                "account_names": copy.deepcopy(self.get("account_names") or {}),
                "account_count": int(self.get("account_count") or 3),
                "account_credentials": creds_out,
                "default_hold_seconds": int(self.get("default_hold_seconds") or 60),
                "question_pause_seconds": float(self.get("question_pause_seconds") or 3.0),
                "discord_webhook_url": str(self.get("discord_webhook_url") or "") if include_secrets else "",
                "discord_webhook_url_2": str(self.get("discord_webhook_url_2") or "") if include_secrets else "",
                "discord_bot_token": str(self.get_secret("discord_bot_token") or "") if include_secrets else "",
                "discord_channel_id": str(self.get("discord_channel_id") or ""),
                "discord_channels": copy.deepcopy(self.get("discord_channels") or {}),
                "discord_admin_mention": str(self.get("discord_admin_mention") or "@rukya_ria"),
                "discord_notify_enabled": bool(self.get("discord_notify_enabled", False)),
                "dashboard_public_url": str(self.get("dashboard_public_url") or ""),
                "theme_colors": copy.deepcopy(self.get("theme_colors") or DEFAULT_SETTINGS["theme_colors"]),
                "lan_access_enabled": bool(self.get("lan_access_enabled", False)),
                "lan_access_pin": str(self.get_secret("lan_access_pin") or "") if include_secrets else "",
                "xlsx_mask_recovery_password": bool(self.get("xlsx_mask_recovery_password", False)),
                "update_channel": str(self.get("update_channel") or "stable"),
            }

    def _read_model_file(self, path: Path, default: str) -> str:
        if path.is_file():
            try:
                val = path.read_text(encoding="utf-8").strip()
                if val:
                    return val
            except OSError:
                pass
        return default


_CONFIG_LOCK = threading.RLock()
_CONFIG_OVERRIDE: ConfigStore | None = None


def set_config_override(store: ConfigStore | None) -> None:
    """Override process-wide ``ConfigStore`` (for tests)."""
    global _CONFIG_OVERRIDE
    with _CONFIG_LOCK:
        _CONFIG_OVERRIDE = store


def get_config() -> ConfigStore:
    """Return active ``ConfigStore``, initializing lazily from ``get_paths()`` if needed."""
    global _CONFIG_OVERRIDE
    with _CONFIG_LOCK:
        if _CONFIG_OVERRIDE is None:
            _CONFIG_OVERRIDE = ConfigStore(get_paths())
        return _CONFIG_OVERRIDE
