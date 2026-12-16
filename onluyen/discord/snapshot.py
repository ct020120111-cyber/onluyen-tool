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
        xlsx = build_accounts_snapshot_xlsx(auth, self.registry.list_accounts(), config=self.config)
        filename = f"OnLuyen_danh_sach_{time.strftime('%Y%m%d_%H%M%S')}.xlsx"
        payload = {"content": f"📊 File Excel **Danh sách tài khoản / Mật khẩu / Key / Thiết bị** — {time.strftime('%H:%M:%S %d/%m/%Y')}"}
        try:
            status, _ = self.client.upload_file(cid, payload, filename, xlsx, bot_token=tok)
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
