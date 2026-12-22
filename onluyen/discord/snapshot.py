"""Deduplicated automatic Excel account/key snapshot uploader for Discord."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from typing import Any

from onluyen.config import ConfigStore, get_config
from onluyen.discord.channels import DiscordRestClient, resolve_discord_channel
from onluyen.export.xlsx import build_accounts_snapshot_xlsx
from onluyen.utils.logging_setup import log_event


DEFAULT_QUIZPEEK_USERPASS_CHANNEL_ID = "1584928401859551323"


def merge_quizpeek_users_for_export(auth_data: dict[str, Any], auth_service: Any) -> dict[str, Any]:
    """Return a shallow copy of ``auth_data`` with QuizPeek tool cloud users merged into ``users``."""
    merged = dict(auth_data or {})
    users_copy = {k: dict(v) for k, v in (merged.get("users") or {}).items() if isinstance(v, dict)}
    kv = getattr(auth_service, "key_vault", None)
    gh = getattr(kv, "github_vault", None) if kv is not None else None
    if gh is not None and hasattr(gh, "pull_quizpeek_users"):
        try:
            qp_users = gh.pull_quizpeek_users()
        except Exception:
            qp_users = {}
        for uk, rec in (qp_users or {}).items():
            if not isinstance(rec, dict):
                continue
            key_low = str(uk or rec.get("username_key") or "").strip().casefold()
            if not key_low:
                continue
            if key_low in users_copy:
                cur = users_copy[key_low]
                if not cur.get("source_app"):
                    cur["source_app"] = "OnLuyen + QuizPeek"
                if not cur.get("email") and rec.get("email"):
                    cur["email"] = rec["email"]
                continue
            users_copy[key_low] = {
                "username": str(rec.get("username") or key_low),
                "email": str(rec.get("email") or ""),
                "role": str(rec.get("role") or "user"),
                "provider": str(rec.get("provider") or "password"),
                "status": str(rec.get("status") or "active"),
                "created_at_str": str(rec.get("created_at_str") or ""),
                "last_login_at_str": str(rec.get("last_login_at_str") or ""),
                "source_app": "QuizPeek tool",
                "license": {},
            }
    merged["users"] = users_copy
    return merged


def accounts_snapshot_fingerprint(config: ConfigStore, auth_data: dict[str, Any]) -> str:
    """Compute a stable SHA-256 fingerprint of users, keys, and slot credentials/names."""
    creds = config.get("account_credentials") or {}
    names = config.get("account_names") or {}
    users = auth_data.get("users") or {}
    compact: dict[str, Any] = {}
    for key, user in users.items():
        lic = user.get("license") or {}
        compact[key] = {
            "username": user.get("username"),
            "key": lic.get("key"),
            "deleted_key": lic.get("deleted_key"),
            "deleted_by_admin": bool(lic.get("deleted_by_admin")),
            "delete_reason": lic.get("delete_reason"),
            "activated": lic.get("activated_at"),
            "expires": lic.get("expires_at"),
            "revoked": lic.get("revoked"),
            "device": lic.get("bound_device_id"),
        }
    raw = json.dumps({"creds": creds, "names": names, "users": compact}, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class SnapshotLoop:
    """Periodically uploads a fresh ``.xlsx`` snapshot whenever account/key state changes."""

    def __init__(
        self,
        registry: Any,
        auth_service: Any,
        client: DiscordRestClient,
        config: ConfigStore | None = None,
    ) -> None:
        self.registry = registry
        self.auth_service = auth_service
        self.client = client
        self.config = config or get_config()
        self._lock = threading.Lock()
        self._last_fp = ""
        self._last_sent = 0.0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def send_snapshot(self, force: bool = False, reason: str = "auto") -> tuple[bool, str]:
        tok = self.client.token()
        cid = resolve_discord_channel("danhsach", self.config)
        if not tok or not cid:
            return False, "missing_bot_channel"
        if not force and not self.config.get("discord_accounts_snapshot_enabled"):
            return False, "disabled"
        auth = self.auth_service.load_auth()
        merged_auth = merge_quizpeek_users_for_export(auth, self.auth_service)
        xlsx = build_accounts_snapshot_xlsx(merged_auth, self.registry.list_accounts(), config=self.config)
        filename = f"OnLuyen_QuizPeek_danh_sach_{time.strftime('%Y%m%d_%H%M%S')}.xlsx"
        payload = {"content": f"📊 File Excel chung **OnLuyen + QuizPeek tool** (TK / MK / Key / Thiết bị) — {time.strftime('%H:%M:%S %d/%m/%Y')}"}
        try:
            status, _ = self.client.upload_file(cid, payload, filename, xlsx, bot_token=tok)
            qp_cid = str(self.config.get("discord_quizpeek_userpass_channel_id") or DEFAULT_QUIZPEEK_USERPASS_CHANNEL_ID).strip()
            if qp_cid and qp_cid != cid:
                try:
                    self.client.upload_file(qp_cid, payload, filename, xlsx, bot_token=tok)
                except Exception:
                    pass
        except Exception as exc:
            log_event("DISCORD", "Excel snapshot upload failed", error=exc, paths=self.config.paths)
            return False, f"{type(exc).__name__}: {str(exc)[:160]}"
        if 200 <= int(status) < 300:
            with self._lock:
                self._last_fp = accounts_snapshot_fingerprint(self.config, auth)
                self._last_sent = time.time()
            log_event("DISCORD", f"Uploaded Excel snapshot ({reason})", paths=self.config.paths)
            return True, "sent_xlsx"
        return False, f"http_{status}"

    def start(self) -> None:
        if not self.config.get("discord_accounts_snapshot_enabled"):
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="discord-snapshot-loop", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    def _run(self) -> None:
        if self._stop.wait(8.0):
            return
        while not self._stop.is_set():
            try:
                auth = self.auth_service.load_auth()
                cur = accounts_snapshot_fingerprint(self.config, auth)
                with self._lock:
                    last, sent = self._last_fp, self._last_sent
                if cur != last and (time.time() - sent) >= 45.0:
                    self.send_snapshot(force=True, reason="changed")
            except Exception as exc:
                log_event("DISCORD", "Snapshot loop error", error=exc, paths=self.config.paths)
            self._stop.wait(20.0)
