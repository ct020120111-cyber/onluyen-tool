"""Discord Bot Key Vault (`#kho-key` / `luukey`) for cross-device license storage and sync.

Stores one structured JSON embed per user in a dedicated Discord channel (auto-created by the Bot
if absent). Never stores passwords, session tokens, or API keys — only non-sensitive license state
so users keep their exact key, expiry, pause/transfer, or Admin-deletion status across devices.
"""

from __future__ import annotations

import json
import re
import threading
import time
from typing import Any

from onluyen.utils.logging_setup import log_event
from onluyen.utils.net import NetError

from .channels import (
    ChannelMessenger,
    DiscordRestClient,
    is_discord_disabled,
    resolve_discord_channel,
    strip_accents,
)

KEY_VAULT_CATEGORY = "luukey"
KEY_VAULT_DEFAULT_NAME = "kho-key"
KEY_VAULT_TOPIC = "Kho lưu trữ & đồng bộ Key bản quyền OnLuyen Studio (tự động qua Bot · không lưu mật khẩu)."
_VAULT_NAMES = ("kho-key", "luu-key", "key-vault", "khokey", "luukey", "key-sync", "dong-bo-key")
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.S)


def _norm_channel_name(raw: str) -> str:
    return re.sub(r"[\s_]+", "-", strip_accents(str(raw or "")).lower()).strip("-")


def _bot_uid_from_token(token: str) -> str:
    import base64

    try:
        part = str(token or "").split(".", 1)[0]
        return base64.b64decode(part + "=" * (-len(part) % 4)).decode("ascii") if part else ""
    except Exception:
        return ""


def _license_snapshot_timestamp(lic: dict[str, Any] | None) -> float:
    if not isinstance(lic, dict) or not lic:
        return 0.0
    return max(
        float(lic.get("updated_at") or 0),
        float(lic.get("deleted_at") or 0),
        float(lic.get("paused_at") or 0),
        float(lic.get("activated_at") or 0),
    )


def _build_vault_record(user: dict[str, Any], uname_key: str) -> dict[str, Any]:
    lic = user.get("license") if isinstance(user.get("license"), dict) else {}
    compact_lic = {
        "key": str(lic.get("key") or lic.get("deleted_key") or ""),
        "key_type": str(lic.get("key_type") or ""),
        "pending_activation": bool(lic.get("pending_activation")),
        "duration_seconds": int(lic.get("duration_seconds") or 0),
        "permanent": bool(lic.get("permanent")),
        "activated_at": float(lic.get("activated_at") or 0),
        "activated_at_str": str(lic.get("activated_at_str") or ""),
        "expires_at": float(lic.get("expires_at") or 0),
        "expires_at_str": str(lic.get("expires_at_str") or ""),
        "bound_device_id": str(lic.get("bound_device_id") or ""),
        "device_summary": str(lic.get("device_summary") or "")[:160],
        "paused": bool(lic.get("paused")),
        "paused_remaining_seconds": int(lic.get("paused_remaining_seconds") or 0),
        "device_change_status": str(lic.get("device_change_status") or "none"),
        "old_device_id": str(lic.get("old_device_id") or ""),
        "revoked": bool(lic.get("revoked")),
        "revoke_reason": str(lic.get("revoke_reason") or "")[:160],
        "deleted_by_admin": bool(lic.get("deleted_by_admin")),
        "deleted_key": str(lic.get("deleted_key") or ""),
        "delete_reason": str(lic.get("delete_reason") or "")[:200],
        "deleted_at_str": str(lic.get("deleted_at_str") or ""),
        "deleted_by": str(lic.get("deleted_by") or "")[:60],
        "updated_at": _license_snapshot_timestamp(lic) or time.time(),
    }
    return {
        "v": 1,
        "u": str(uname_key or user.get("username") or "").strip().casefold(),
        "username": str(user.get("username") or uname_key)[:64],
        "email": str(user.get("email") or "").strip().lower()[:120],
        "status": str(user.get("status") or "active"),
        "license": compact_lic,
        "updated_at": float(user.get("updated_at") or compact_lic["updated_at"] or time.time()),
    }


def _parse_vault_message(msg: dict[str, Any]) -> dict[str, Any] | None:
    """Extract a validated key-vault JSON record from a Discord message/embed."""
    if not isinstance(msg, dict):
        return None
    texts: list[str] = [str(msg.get("content") or "")]
    for emb in msg.get("embeds") or []:
        if not isinstance(emb, dict):
            continue
        texts.append(str(emb.get("description") or ""))
        for fld in emb.get("fields") or []:
            if isinstance(fld, dict):
                texts.append(str(fld.get("value") or ""))
    for txt in texts:
        m = _JSON_FENCE_RE.search(txt)
        if not m:
            continue
        try:
            obj = json.loads(m.group(1))
        except ValueError:
            continue
        if isinstance(obj, dict) and obj.get("v") == 1 and isinstance(obj.get("license"), dict):
            uk = str(obj.get("u") or obj.get("username") or "").strip().casefold()
            if uk and uk != "admin":
                obj["u"] = uk
                return obj
    return None


def _build_vault_embed(record: dict[str, Any]) -> dict[str, Any]:
    uname = str(record.get("username") or record.get("u") or "?")
    email = str(record.get("email") or "")
    lic = record.get("license") or {}
    key_val = str(lic.get("key") or lic.get("deleted_key") or "—")
    if lic.get("deleted_by_admin"):
        state_lbl = f"🗑️ Đã xóa bởi Admin ({lic.get('delete_reason') or 'Không rõ lý do'})"
        color = 0xEF4444
    elif lic.get("revoked"):
        state_lbl = "⛔ Đã thu hồi"
        color = 0xDC2626
    elif lic.get("paused"):
        state_lbl = "⏸️ Tạm dừng chuyển thiết bị"
        color = 0xF59E0B
    elif lic.get("permanent"):
        state_lbl = "👑 VIP Vĩnh viễn"
        color = 0x8B5CF6
    elif key_val and key_val != "—":
        state_lbl = f"✅ Đang lưu ({lic.get('expires_at_str') or '—'})"
        color = 0x10B981
    else:
        state_lbl = "Chưa có key"
        color = 0x64748B

    json_blob = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
    fields: list[dict[str, Any]] = [
        {"name": "👤 Tài khoản", "value": f"`{uname[:64]}`", "inline": True},
        {"name": "🗝️ Mã Key", "value": f"`{key_val[:80]}`", "inline": True},
        {"name": "📌 Trạng thái", "value": state_lbl[:180], "inline": True},
    ]
    if email:
        fields.append({"name": "📧 Email", "value": f"`{email[:100]}`", "inline": True})
    dev_id = str(lic.get("bound_device_id") or "")
    dev_sum = str(lic.get("device_summary") or dev_id or "Chưa gắn thiết bị")
    fields.append({"name": "💻 Thiết bị gắn", "value": f"`{dev_sum[:160]}`", "inline": True})
    fields.append({"name": "🕒 Cập nhật", "value": time.strftime("%H:%M:%S %d/%m/%Y", time.localtime(float(record.get("updated_at") or time.time()))), "inline": True})
    return {
        "embeds": [
            {
                "title": f"🗄️ Lưu trữ Key · {uname[:64]}",
                "description": f"```json\n{json_blob[:1900]}\n```",
                "color": color,
                "fields": fields,
                "footer": {"text": f"OnLuyen Key Vault · [id:{KEY_VAULT_CATEGORY}:vault:{record['u']}]"},
            }
        ]
    }


def _email_local(val: str) -> str:
    s = str(val or "").strip().lower()
    return s.split("@", 1)[0] if "@" in s else ""


def vault_record_matches_user(record: dict[str, Any], target_uk: str = "", target_email: str = "") -> bool:
    """Match a vault record against a user identifier across username, email, and unambiguous local-part."""
    if not isinstance(record, dict):
        return False
    r_u = str(record.get("u") or "").strip().casefold()
    r_name = str(record.get("username") or "").strip().casefold()
    r_email = str(record.get("email") or "").strip().lower()
    targets = {t for t in (str(target_uk or "").strip().casefold(), str(target_email or "").strip().lower()) if t}
    if not targets:
        return True
    if r_u in targets or r_name in targets or (r_email and r_email in targets):
        return True
    t_locals = {_email_local(t) for t in targets if "@" in t}
    t_locals.discard("")
    if t_locals and (r_u in t_locals or r_name in t_locals):
        return True
    r_email_val = r_email or (r_u if "@" in r_u else "") or (r_name if "@" in r_name else "")
    r_local = _email_local(r_email_val)
    if r_local and r_local in targets:
        return True
    return False


def apply_vault_record_to_auth_dict(
    data: dict[str, Any],
    record: dict[str, Any],
) -> tuple[bool, str]:
    """Merge one Discord Key Vault record into an in-memory auth dict deterministically.

    Returns ``(changed, note)``.
    """
    uk = str(record.get("u") or "").strip().casefold()
    r_name = str(record.get("username") or "").strip().casefold()
    email = str(record.get("email") or "").strip().lower()
    if not uk or uk == "admin":
        return False, ""
    r_lic = record.get("license")
    if not isinstance(r_lic, dict):
        return False, ""
    r_key = str(r_lic.get("key") or r_lic.get("deleted_key") or "").strip()
    if not r_key and not r_lic.get("deleted_by_admin"):
        return False, ""

    users = data.setdefault("users", {})
    target_key = uk if uk in users else (r_name if r_name in users else "")
    if not target_key:
        r_email_candidates = {e for e in (email, uk if "@" in uk else "", r_name if "@" in r_name else "") if e}
        r_locals = {_email_local(e) for e in r_email_candidates}
        r_locals.discard("")
        # Prefer exact email match against local user's email/username
        for cand_k, cand_u in users.items():
            if cand_k == "admin" or not isinstance(cand_u, dict):
                continue
            c_email = str(cand_u.get("email") or "").strip().lower()
            c_name = str(cand_u.get("username") or "").strip().casefold()
            if (c_email and (c_email in r_email_candidates or c_email in (uk, r_name))) or (c_name in r_email_candidates):
                target_key = cand_k
                break
        # Fallback: unambiguous local-part match when either side uses email as username
        if not target_key:
            hits = []
            for cand_k, cand_u in users.items():
                if cand_k == "admin" or not isinstance(cand_u, dict):
                    continue
                c_email = str(cand_u.get("email") or "").strip().lower()
                c_local = _email_local(c_email or (cand_k if "@" in cand_k else ""))
                if (c_local and c_local in (uk, r_name)) or (cand_k in r_locals):
                    hits.append(cand_k)
            if len(hits) == 1:
                target_key = hits[0]
    if not target_key:
        return False, ""

    user = users[target_key]
    if user.get("role") == "admin":
        return False, ""

    l_lic = user.get("license") if isinstance(user.get("license"), dict) else {}
    l_key = str(l_lic.get("key") or l_lic.get("deleted_key") or "").strip()
    l_ts = _license_snapshot_timestamp(l_lic)
    r_ts = _license_snapshot_timestamp(r_lic) or float(record.get("updated_at") or 0)

    r_deleted_or_revoked = bool(r_lic.get("deleted_by_admin") or r_lic.get("revoked"))
    l_deleted_or_revoked = bool(l_lic.get("deleted_by_admin") or l_lic.get("revoked"))

    should_apply = False
    if r_deleted_or_revoked and (not l_deleted_or_revoked) and r_ts >= l_ts:
        should_apply = True
    elif l_deleted_or_revoked and (not r_deleted_or_revoked) and r_ts <= l_ts:
        should_apply = False
    elif not l_key and r_key:
        should_apply = True
    elif r_ts > l_ts:
        should_apply = True

    if not should_apply:
        return False, ""

    merged_lic = dict(r_lic)
    if merged_lic.get("bound_device_id") and not merged_lic.get("devices"):
        merged_lic["devices"] = [
            {
                "device_id": merged_lic["bound_device_id"],
                "summary": merged_lic.get("device_summary", ""),
                "status": "active",
            }
        ]
    merged_lic["device_id"] = str(merged_lic.get("bound_device_id") or "")
    merged_lic["updated_at"] = r_ts or time.time()
    user["license"] = merged_lic
    user["updated_at"] = max(float(user.get("updated_at") or 0), merged_lic["updated_at"])

    # Mirror into used_keys so restore_user_license_from_registry() also stays consistent.
    if r_key:
        key_up = r_key.upper()
        used_bucket = data.setdefault("used_keys", {})
        used_entry = dict(used_bucket.get(key_up) or {})
        used_entry.update(
            {
                "key": r_key,
                "key_type": str(merged_lic.get("key_type") or "issued"),
                "username": str(user.get("username") or uk),
                "username_key": target_key,
                "permanent": bool(merged_lic.get("permanent")),
                "activated_at": float(merged_lic.get("activated_at") or 0),
                "activated_at_str": str(merged_lic.get("activated_at_str") or ""),
                "expires_at": float(merged_lic.get("expires_at") or 0),
                "expires_at_str": str(merged_lic.get("expires_at_str") or ""),
                "bound_device_id": str(merged_lic.get("bound_device_id") or ""),
                "bound_device_summary": str(merged_lic.get("device_summary") or ""),
                "deleted_by_admin": bool(merged_lic.get("deleted_by_admin")),
                "delete_reason": str(merged_lic.get("delete_reason") or ""),
                "revoked": bool(merged_lic.get("revoked")),
                "status": (
                    "revoked"
                    if merged_lic.get("revoked")
                    else ("deleted" if merged_lic.get("deleted_by_admin") else ("paused" if merged_lic.get("paused") else "activated"))
                ),
                "updated_at": merged_lic["updated_at"],
            }
        )
        used_bucket[key_up] = used_entry

    return True, f"vault_sync:{target_key}={r_key}"


class DiscordKeyVault:
    """Manages the `#kho-key` Discord channel: auto-create, push user key records, and pull across devices."""

    def __init__(self, client: DiscordRestClient, messenger: ChannelMessenger) -> None:
        self.client = client
        self.messenger = messenger
        self.config = client.config
        self._lock = threading.RLock()
        self._last_pull_at: float = 0.0
        self._last_pull_by_user: dict[str, float] = {}
        self._ensure_attempted: bool = False
        self._cache: dict[str, dict[str, Any]] = {}

    def ensure_channel(self, force_create: bool = False) -> str:
        """Return configured `#kho-key` channel ID, finding or creating it via Bot if absent."""
        if is_discord_disabled():
            return ""
        tok = self.client.token()
        if not tok:
            return ""
        cfg_channels = dict(self.config.get("discord_channels") or {})
        existing = str(cfg_channels.get(KEY_VAULT_CATEGORY) or "").strip()
        if re.fullmatch(r"\d{15,25}", existing):
            return existing

        with self._lock:
            if self._ensure_attempted and not force_create:
                return ""
            self._ensure_attempted = True

        guilds = self.client.guild_ids(tok)
        if not guilds:
            return ""

        for gid in guilds:
            try:
                g_chans = self.client.request("GET", f"/guilds/{gid}/channels", None, tok) or []
            except (NetError, OSError, ValueError):
                continue
            if not isinstance(g_chans, list):
                continue
            for ch in g_chans:
                if not isinstance(ch, dict) or int(ch.get("type") or 0) not in (0, 5):
                    continue
                cid = str(ch.get("id") or "").strip()
                norm = _norm_channel_name(str(ch.get("name") or ""))
                if cid and norm in _VAULT_NAMES:
                    cfg_channels[KEY_VAULT_CATEGORY] = cid
                    self.config.update({"discord_channels": cfg_channels})
                    log_event("DISCORD", f"Bound existing key vault channel #{ch.get('name')} ({cid})", paths=self.config.paths)
                    return cid

        # No existing vault channel found — create `#kho-key` in the first guild via Bot!
        gid = guilds[0]
        bot_uid = _bot_uid_from_token(tok)
        parent_id = ""
        try:
            g_chans = self.client.request("GET", f"/guilds/{gid}/channels", None, tok) or []
            key_cid = resolve_discord_channel("key", self.config)
            if isinstance(g_chans, list) and key_cid:
                for ch in g_chans:
                    if isinstance(ch, dict) and str(ch.get("id") or "") == key_cid and ch.get("parent_id"):
                        parent_id = str(ch["parent_id"])
                        break
        except (NetError, OSError, ValueError):
            pass

        overwrites: list[dict[str, Any]] = [
            # Deny @everyone VIEW_CHANNEL (1024) so the key vault stays private to Bot/Admin.
            {"id": str(gid), "type": 0, "allow": "0", "deny": "1024"},
        ]
        if bot_uid:
            # Allow Bot VIEW_CHANNEL | SEND_MESSAGES | MANAGE_MESSAGES | READ_MESSAGE_HISTORY
            overwrites.append({"id": bot_uid, "type": 1, "allow": str(1024 | 2048 | 8192 | 65536), "deny": "0"})

        base_payload: dict[str, Any] = {
            "name": KEY_VAULT_DEFAULT_NAME,
            "type": 0,
            "topic": KEY_VAULT_TOPIC,
        }
        if parent_id:
            base_payload["parent_id"] = parent_id

        created: Any = None
        for payload in ({**base_payload, "permission_overwrites": overwrites}, base_payload):
            try:
                created = self.client.request("POST", f"/guilds/{gid}/channels", payload, tok)
                if isinstance(created, dict) and created.get("id"):
                    break
            except NetError as exc:
                if exc.status in (400, 403) and "permission_overwrites" in payload:
                    continue
                log_event("DISCORD", f"Could not create #{KEY_VAULT_DEFAULT_NAME} (HTTP {exc.status})", paths=self.config.paths)
                return ""
            except OSError as exc:
                log_event("DISCORD", f"Could not create #{KEY_VAULT_DEFAULT_NAME}: {type(exc).__name__}", paths=self.config.paths)
                return ""

        new_cid = str((created or {}).get("id") or "").strip()
        if re.fullmatch(r"\d{15,25}", new_cid):
            cfg_channels[KEY_VAULT_CATEGORY] = new_cid
            self.config.update({"discord_channels": cfg_channels})
            log_event("DISCORD", f"Created Discord key vault channel #{KEY_VAULT_DEFAULT_NAME} ({new_cid})", paths=self.config.paths)
            return new_cid
        return ""

    def push_user_license(self, user: dict[str, Any], uname_key: str) -> tuple[bool, str]:
        """Upsert one user's structured key record into `#kho-key`."""
        if is_discord_disabled() or not self.client.token():
            return False, "discord_disabled"
        uk = str(uname_key or user.get("username") or "").strip().casefold()
        if not uk or uk == "admin" or user.get("role") == "admin":
            return False, "skip_admin"
        rec = _build_vault_record(user, uk)
        lic = rec["license"]
        if not (lic.get("key") or lic.get("deleted_key") or lic.get("deleted_by_admin")):
            return False, "no_key"
        cid = self.ensure_channel()
        if not cid:
            return False, "no_channel"
        payload = _build_vault_embed(rec)
        ok, mode, _mid = self.messenger.upsert_category_message(
            KEY_VAULT_CATEGORY,
            f"vault:{uk}",
            payload,
            match_terms=(f"vault:{uk}", f"`{rec['username']}`"),
            category_markers=("onluyen key vault", "lưu trữ key"),
            dedupe=True,
        )
        if ok:
            with self._lock:
                self._cache[uk] = rec
        return ok, mode

    def push_user_license_async(self, user: dict[str, Any], uname_key: str) -> None:
        if is_discord_disabled() or not self.client.token():
            return
        user_copy = json.loads(json.dumps(user, ensure_ascii=False))
        t = threading.Thread(
            target=lambda: self.push_user_license(user_copy, uname_key),
            name=f"key-vault-push-{uname_key[:16]}",
            daemon=True,
        )
        t.start()

    def fetch_all_records(self, max_pages: int = 5, timeout: float = 8.0) -> list[dict[str, Any]]:
        """Read saved key-vault records from `#kho-key` (newest first, up to 500 records)."""
        if is_discord_disabled() or not self.client.token():
            return []
        cid = self.ensure_channel()
        if not cid:
            return []
        tok = self.client.token()
        records: dict[str, dict[str, Any]] = {}
        before = ""
        for _ in range(max(1, int(max_pages))):
            qs = f"?limit=100&before={before}" if before else "?limit=100"
            try:
                batch = self.client.request("GET", f"/channels/{cid}/messages{qs}", None, tok, timeout=timeout) or []
            except (NetError, OSError, ValueError):
                break
            if not isinstance(batch, list) or not batch:
                break
            for m in batch:
                rec = _parse_vault_message(m)
                if not rec:
                    continue
                uk = rec["u"]
                prev = records.get(uk)
                if prev is None or float(rec.get("updated_at") or 0) > float(prev.get("updated_at") or 0):
                    records[uk] = rec
            if len(batch) < 100:
                break
            last_id = str(batch[-1].get("id") or "")
            if not last_id or last_id == before:
                break
            before = last_id
        with self._lock:
            self._cache.update(records)
            self._last_pull_at = time.time()
        return list(records.values())

    def sync_into_auth_service(
        self,
        auth_service: Any,
        target_username_key: str = "",
        push_all_local: bool = False,
        min_interval_sec: float = 0.0,
        target_email: str = "",
    ) -> tuple[bool, int, str]:
        """Pull `#kho-key` records into local SQLite auth DB and optionally push missing local keys."""
        if is_discord_disabled() or not self.client.token():
            return False, 0, "Discord Bot đang tắt."
        now = time.time()
        target_uk = str(target_username_key or "").strip().casefold()
        throttle_key = target_uk or str(target_email or "").strip().lower() or "__all__"
        with self._lock:
            last_at = self._last_pull_by_user.get(throttle_key, 0.0) if throttle_key != "__all__" else self._last_pull_at
            if min_interval_sec > 0 and (now - last_at) < min_interval_sec:
                return True, 0, "Vừa đồng bộ gần đây."
            if throttle_key == "__all__":
                self._last_pull_at = now
            else:
                self._last_pull_by_user[throttle_key] = now
        records = self.fetch_all_records()
        if not records and not push_all_local:
            return True, 0, "Kênh #kho-key chưa có bản ghi key nào."

        applied = 0
        notes: list[str] = []
        with auth_service._lock:
            data = auth_service.load_auth()
            t_email = str(target_email or "").strip().lower()
            if not t_email and target_uk:
                tu = data.get("users", {}).get(target_uk) or {}
                t_email = str(tu.get("email") or "").strip().lower()
                if not t_email and "@" in target_uk:
                    t_email = target_uk
            for rec in records:
                if (target_uk or t_email) and not vault_record_matches_user(rec, target_uk, t_email):
                    continue
                ch, note = apply_vault_record_to_auth_dict(data, rec)
                if ch:
                    applied += 1
                    notes.append(note)
            if applied:
                auth_service.save_auth(data)
                log_event("DATABASE", f"Synced {applied} license(s) from Discord #kho-key: {', '.join(notes[:8])}", paths=auth_service.paths)

            local_users_to_push: list[tuple[str, dict[str, Any]]] = []
            if push_all_local:
                vault_by_u = {r["u"]: r for r in records}
                for uk, u in (data.get("users") or {}).items():
                    if uk == "admin" or u.get("role") == "admin":
                        continue
                    lic = u.get("license") or {}
                    if not (lic.get("key") or lic.get("deleted_key") or lic.get("deleted_by_admin")):
                        continue
                    remote_r = vault_by_u.get(uk)
                    local_ts = _license_snapshot_timestamp(lic)
                    remote_ts = _license_snapshot_timestamp((remote_r or {}).get("license"))
                    if remote_r is None or local_ts > remote_ts:
                        local_users_to_push.append((uk, json.loads(json.dumps(u, ensure_ascii=False))))

        pushed = 0
        for uk, u_copy in local_users_to_push:
            ok_p, _ = self.push_user_license(u_copy, uk)
            if ok_p:
                pushed += 1
        msg = f"Đã đồng bộ từ Discord #kho-key (cập nhật {applied}, đẩy lên {pushed})."
        return True, applied, msg
