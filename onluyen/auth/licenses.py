"""License key generation, verification, rotation, VIP matching, and status evaluation.

Preserves exact v2.0.2 ``ONL-...`` signed key, ``DYN-...`` rotating key, and VIP key math so keys
created in v2.0.2 remain valid in v3.0 without user friction.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import time
from typing import Any

from ..config import KEY_SIGN_SECRET_LEGACY_FALLBACK


def clean_str(val: object) -> str:
    return re.sub(r"\s+", " ", str(val or "").replace("\xa0", " ")).strip()


def _sign_secret(configured_secret: str = "") -> str:
    return str(configured_secret or "").strip() or KEY_SIGN_SECRET_LEGACY_FALLBACK


def generate_signed_license_key(
    target_username: str = "",
    hours: float = 24,
    key_id: str = "",
    sign_secret: str = "",
) -> str:
    """Generate a cross-IP verifiable HMAC-signed license token (``ONL-...``)."""
    uname = clean_str(target_username).casefold() or "*"
    h_val = 0 if float(hours) == 0 else round(float(hours), 2)
    ts = int(time.time())
    kid = re.sub(r"[^A-Z0-9]", "", str(key_id or secrets.token_hex(3)).upper())[:8] or secrets.token_hex(3).upper()
    h_fmt = "0" if h_val == 0 else f"{h_val:g}"
    payload = f"{uname}|{h_fmt}|{ts}|{kid}"
    b32 = base64.b32encode(payload.encode("utf-8")).decode("ascii").rstrip("=")
    secret = _sign_secret(sign_secret)
    sig_raw = hmac.new(secret.encode("utf-8"), b32.encode("ascii"), hashlib.sha256).digest()
    sig = base64.b32encode(sig_raw[:6]).decode("ascii").rstrip("=")
    return f"ONL-{b32}-{sig}"


def verify_signed_license_key(key_input: object, sign_secret: str = "") -> dict[str, Any] | None:
    """Verify an ``ONL-...`` signed key against primary secret + legacy v2.0.2 fallback secret."""
    raw = clean_str(key_input).upper()
    m = re.match(r"^ONL-([A-Z2-7]{8,})-([A-Z2-7]{6,16})$", raw)
    if not m:
        return None
    b32, sig = m.group(1), m.group(2)

    secrets_to_try = [_sign_secret(sign_secret)]
    if KEY_SIGN_SECRET_LEGACY_FALLBACK not in secrets_to_try:
        secrets_to_try.append(KEY_SIGN_SECRET_LEGACY_FALLBACK)

    sig_valid = False
    for sec in secrets_to_try:
        exp_sig_raw = hmac.new(sec.encode("utf-8"), b32.encode("ascii"), hashlib.sha256).digest()
        exp_sig = base64.b32encode(exp_sig_raw[:6]).decode("ascii").rstrip("=")
        if hmac.compare_digest(sig, exp_sig):
            sig_valid = True
            break
    if not sig_valid:
        return None

    pad = "=" * ((8 - len(b32) % 8) % 8)
    try:
        payload = base64.b32decode(b32 + pad).decode("utf-8")
        parts = payload.split("|")
        if len(parts) != 4:
            return None
        uname, h_str, ts_str, kid = parts
        hours_val = float(h_str)
        if hours_val < 0 or hours_val > 87600:
            return None
        permanent = hours_val == 0
        dur_sec = 0 if permanent else max(60, int(round(hours_val * 3600)))
        return {
            "key": raw,
            "target_user": "" if uname == "*" else uname,
            "hours": hours_val,
            "duration_seconds": dur_sec,
            "permanent": permanent,
            "created_at": float(int(ts_str)),
            "key_id": kid,
        }
    except Exception:
        return None


def current_dynamic_key(
    secret: str = "ONLUYEN-RUKYA-DYN-2026",
    rotate_seconds: int = 300,
    now: float | None = None,
) -> dict[str, Any]:
    """Compute the rotating ``DYN-XXXXX-XXXXX`` key for the active time window."""
    ts = float(now if now is not None else time.time())
    sec = str(secret or "ONLUYEN-RUKYA-DYN-2026")
    interval = max(30, int(rotate_seconds or 300))
    step = int(ts // interval)
    next_in = max(1, int((step + 1) * interval - ts))
    digest = hmac.new(sec.encode("utf-8"), f"STEP:{step}".encode("utf-8"), hashlib.sha256).hexdigest().upper()
    code = f"DYN-{digest[:5]}-{digest[5:10]}"
    return {"key": code, "step": step, "interval": interval, "next_rotation_in": next_in}


def match_dynamic_key(
    key_input: object,
    secret: str = "ONLUYEN-RUKYA-DYN-2026",
    rotate_seconds: int = 300,
    now: float | None = None,
) -> bool:
    """Match a dynamic key using current or 30s-grace previous step via constant-time compare."""
    cleaned = clean_str(key_input).upper()
    if not cleaned:
        return False
    ts = float(now if now is not None else time.time())
    sec = str(secret or "ONLUYEN-RUKYA-DYN-2026")
    interval = max(30, int(rotate_seconds or 300))
    cur_step = int(ts // interval)
    steps_to_check = [cur_step]
    if (ts - cur_step * interval) <= 30:
        steps_to_check.append(cur_step - 1)
    for st in steps_to_check:
        digest = hmac.new(sec.encode("utf-8"), f"STEP:{st}".encode("utf-8"), hashlib.sha256).hexdigest().upper()
        expected = f"DYN-{digest[:5]}-{digest[5:10]}"
        if hmac.compare_digest(cleaned, expected):
            return True
    return False


def match_vip_key(key_input: object, vip_keys: list[str] | tuple[str, ...]) -> str:
    """Match fixed VIP key case-insensitively with ``hmac.compare_digest``."""
    cleaned = clean_str(key_input)
    if not cleaned or not isinstance(vip_keys, (list, tuple)):
        return ""
    for k in vip_keys:
        ks = clean_str(k)
        if ks and hmac.compare_digest(cleaned.casefold(), ks.casefold()):
            return ks
    return ""


def user_license_status(
    user_record: dict[str, Any] | None,
    current_device_id: str = "",
    data_snapshot: dict[str, Any] | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    """Compute effective license status (active/expired/revoked/deleted/paused/device_mismatch)."""
    empty: dict[str, Any] = {
        "active": False,
        "expired": False,
        "permanent": False,
        "revoked": False,
        "remaining_seconds": 0,
        "deleted_by_admin": False,
        "delete_reason": "",
        "deleted_at_str": "",
        "deleted_by": "",
        "key": "",
        "key_type": "",
        "activated_at": 0,
        "expires_at": 0,
        "activated_at_str": "",
        "expires_at_str": "",
        "paused": False,
        "paused_remaining_seconds": 0,
        "device_change_status": "none",
        "device_mismatch": False,
        "bound_device_id": "",
        "bound_device_summary": "",
        "old_device_id": "",
        "devices": [],
    }
    if not isinstance(user_record, dict):
        return empty
    if str(user_record.get("status") or "active") in ("locked", "revoked"):
        out = dict(empty)
        out["revoked"] = True
        out["expires_at_str"] = "Tài khoản đã bị khóa/thu hồi"
        return out
    lic = user_record.get("license") or {}
    if not isinstance(lic, dict):
        return empty
    if lic.get("deleted_by_admin"):
        out = dict(empty)
        out.update(
            {
                "expired": True,
                "revoked": True,
                "deleted_by_admin": True,
                "delete_reason": str(lic.get("delete_reason") or "Không có lý do cụ thể."),
                "deleted_at_str": str(lic.get("deleted_at_str") or ""),
                "deleted_by": str(lic.get("deleted_by") or "Admin"),
                "key": str(lic.get("deleted_key") or lic.get("key") or ""),
                "key_type": str(lic.get("key_type") or ""),
                "activated_at": float(lic.get("activated_at") or 0),
                "activated_at_str": str(lic.get("activated_at_str") or ""),
                "expires_at_str": "Key đã bị xóa bởi Admin",
                "bound_device_id": str(lic.get("bound_device_id") or ""),
                "bound_device_summary": str(lic.get("device_summary") or ""),
                "devices": list(lic.get("devices") or []),
            }
        )
        return out
    if not lic.get("key"):
        return empty

    key_up = str(lic.get("key") or "").upper()
    issued_rec = (data_snapshot or {}).get("issued_keys", {}).get(key_up) if isinstance(data_snapshot, dict) else None
    used_rec = (data_snapshot or {}).get("used_keys", {}).get(key_up) if isinstance(data_snapshot, dict) else None
    key_rec = issued_rec or used_rec or {}
    if key_rec.get("deleted_by_admin"):
        out = dict(empty)
        out.update(
            {
                "expired": True,
                "revoked": True,
                "deleted_by_admin": True,
                "delete_reason": str(key_rec.get("delete_reason") or "Không có lý do cụ thể."),
                "deleted_at_str": str(key_rec.get("deleted_at_str") or ""),
                "deleted_by": str(key_rec.get("deleted_by") or "Admin"),
                "key": str(lic.get("key", "")),
                "key_type": str(lic.get("key_type", "")),
                "activated_at": float(lic.get("activated_at") or 0),
                "activated_at_str": str(lic.get("activated_at_str", "")),
                "expires_at_str": "Key đã bị xóa bởi Admin",
                "bound_device_id": str(lic.get("bound_device_id") or ""),
                "bound_device_summary": str(lic.get("device_summary", "")),
            }
        )
        return out

    is_revoked = bool(lic.get("revoked") or key_rec.get("revoked") or key_rec.get("status") == "revoked")
    if is_revoked:
        reason = str(lic.get("revoke_reason") or key_rec.get("revoke_reason") or "")
        out = dict(empty)
        out.update(
            {
                "active": False,
                "expired": True,
                "revoked": True,
                "key": str(lic.get("key", "")),
                "key_type": str(lic.get("key_type", "")),
                "activated_at": float(lic.get("activated_at") or 0),
                "activated_at_str": str(lic.get("activated_at_str", "")),
                "expires_at_str": "Đã thu hồi" + (f" ({reason})" if reason else ""),
                "bound_device_id": str(lic.get("bound_device_id") or ""),
                "bound_device_summary": str(lic.get("device_summary", "")),
                "devices": list(lic.get("devices") or []),
            }
        )
        return out

    permanent = bool(lic.get("permanent"))
    paused = bool(lic.get("paused"))
    paused_rem = max(0, int(lic.get("paused_remaining_seconds") or 0))
    dev_status = str(lic.get("device_change_status") or "none")
    bound_id = str(lic.get("bound_device_id") or "")
    old_id = str(lic.get("old_device_id") or "")
    cur_id = str(current_device_id or "")
    is_admin_user = user_record.get("role") == "admin"

    devices_list = list(lic.get("devices") or [])
    if not devices_list and bound_id:
        devices_list = [{"device_id": bound_id, "summary": str(lic.get("device_summary", "")), "status": "active"}]
    active_ids = {d.get("device_id") for d in devices_list if isinstance(d, dict) and d.get("status", "active") == "active"}
    if bound_id:
        active_ids.add(bound_id)
    device_mismatch = bool(not is_admin_user and not paused and active_ids and cur_id and (cur_id not in active_ids))

    ts = float(now if now is not None else time.time())
    expires_at = float(lic.get("expires_at") or 0)
    if paused:
        return {
            **empty,
            "permanent": permanent,
            "remaining_seconds": -1 if permanent else paused_rem,
            "key": str(lic.get("key", "")),
            "key_type": str(lic.get("key_type", "")),
            "activated_at": float(lic.get("activated_at") or 0),
            "expires_at": expires_at,
            "activated_at_str": str(lic.get("activated_at_str", "")),
            "expires_at_str": "Đang tạm dừng (Chuyển thiết bị)",
            "paused": True,
            "paused_remaining_seconds": paused_rem,
            "device_change_status": dev_status,
            "bound_device_id": bound_id,
            "bound_device_summary": str(lic.get("device_summary", "")),
            "old_device_id": old_id,
            "devices": devices_list,
        }
    if permanent:
        return {
            **empty,
            "active": not device_mismatch,
            "permanent": True,
            "remaining_seconds": -1,
            "key": str(lic.get("key", "")),
            "key_type": str(lic.get("key_type", "vip")),
            "activated_at": float(lic.get("activated_at") or 0),
            "activated_at_str": str(lic.get("activated_at_str", "")),
            "expires_at_str": "Vĩnh viễn [VIP]",
            "device_change_status": dev_status,
            "device_mismatch": device_mismatch,
            "bound_device_id": bound_id,
            "bound_device_summary": str(lic.get("device_summary", "")),
            "old_device_id": old_id,
            "devices": devices_list,
        }
    remaining = max(0, int(expires_at - ts))
    return {
        **empty,
        "active": remaining > 0 and not device_mismatch,
        "expired": remaining <= 0,
        "remaining_seconds": remaining,
        "key": str(lic.get("key", "")),
        "key_type": str(lic.get("key_type", "dynamic")),
        "activated_at": float(lic.get("activated_at") or 0),
        "expires_at": expires_at,
        "activated_at_str": str(lic.get("activated_at_str", "")),
        "expires_at_str": str(lic.get("expires_at_str", "")),
        "device_change_status": dev_status,
        "device_mismatch": device_mismatch,
        "bound_device_id": bound_id,
        "bound_device_summary": str(lic.get("device_summary", "")),
        "old_device_id": old_id,
        "devices": devices_list,
    }


def resume_paused_license_if_new_device(
    data: dict[str, Any],
    user: dict[str, Any],
    device_info: dict[str, Any],
    now: float | None = None,
) -> bool:
    """Resume countdown when user logs in on a new device after Admin approved device change."""
    lic = user.get("license")
    if not isinstance(lic, dict) or not lic.get("paused"):
        return False
    cur_id = device_info["device_id"]
    old_id = str(lic.get("old_device_id") or "")
    if old_id and cur_id == old_id:
        return False
    ts = float(now if now is not None else time.time())
    permanent = bool(lic.get("permanent"))
    rem = max(0, int(lic.get("paused_remaining_seconds") or 0))
    if not permanent and rem <= 0:
        lic["paused"] = False
        lic["device_change_status"] = "none"
        lic["expires_at"] = ts
        lic["expires_at_str"] = time.strftime("%H:%M:%S %d/%m/%Y", time.localtime(ts))
        lic["updated_at"] = ts
        return True
    lic["paused"] = False
    lic["device_change_status"] = "none"
    lic["old_device_id"] = ""
    lic["bound_device_id"] = cur_id
    lic["device_id"] = cur_id
    lic["device_summary"] = device_info["summary"]
    lic["devices"] = [
        {
            "device_id": cur_id,
            "hostname": device_info["hostname"],
            "os": str(device_info["os"])[:50],
            "summary": device_info["summary"],
            "added_at": ts,
            "last_seen_at": ts,
            "status": "active",
        }
    ]
    lic["updated_at"] = ts
    if not permanent:
        expires_at = ts + rem
        lic["expires_at"] = expires_at
        lic["expires_at_str"] = time.strftime("%H:%M:%S %d/%m/%Y", time.localtime(expires_at))
    else:
        lic["expires_at"] = 0
        lic["expires_at_str"] = "Vĩnh viễn [VIP]"
    key_up = str(lic.get("key") or "").upper()
    for bucket in ("issued_keys", "used_keys"):
        if key_up in data.get(bucket, {}):
            data[bucket][key_up]["bound_device_id"] = cur_id
            data[bucket][key_up]["bound_device_summary"] = device_info["summary"]
            if bucket == "issued_keys":
                data[bucket][key_up]["status"] = "activated"
            data[bucket][key_up]["updated_at"] = ts
    return True


def resolve_user_key(data: dict[str, Any], target: str) -> str:
    """Resolve a user record key by username_key, username, email, Google name, sub, or unique email local-part."""
    raw = clean_str(target)
    if not raw:
        return ""
    users = data.get("users") or {}
    if not isinstance(users, dict):
        return ""
    fold = raw.casefold()
    low = raw.lower()
    if fold in users:
        return fold
    # Exact match by username, email, google_sub, or google_name
    for uk, u in users.items():
        if not isinstance(u, dict):
            continue
        if str(u.get("username") or "").strip().casefold() == fold:
            return uk
        if str(u.get("email") or "").strip().lower() == low:
            return uk
        if str(u.get("google_sub") or "").strip() == raw:
            return uk
        if str(u.get("google_name") or "").strip().casefold() == fold:
            return uk
    # Fallback: match email local-part if someone typed prefix of Gmail
    if "@" in low:
        local = low.split("@", 1)[0]
        if local in users:
            return local
    else:
        hits = [
            uk for uk, u in users.items()
            if isinstance(u, dict) and str(u.get("email") or "").strip().lower().split("@", 1)[0] == low
        ]
        if len(hits) == 1:
            return hits[0]
    return ""


def license_target_matches_user(target_user: object, user: dict[str, Any], uname_key: str) -> bool:
    """Return True if an issued key's ``target_user`` matches this account (username, email, or local-part)."""
    target = str(target_user or "").strip().casefold()
    if not target:
        return True
    user_idents = {
        str(uname_key or "").strip().casefold(),
        str(user.get("username") or "").strip().casefold(),
        str(user.get("email") or "").strip().lower(),
    }
    user_idents.discard("")
    t_local = target.split("@", 1)[0] if "@" in target else target
    u_locals = {u.split("@", 1)[0] for u in user_idents if "@" in u}
    return (target in user_idents) or (t_local in user_idents) or (target in u_locals)


def restore_user_license_from_registry(
    data: dict[str, Any],
    user: dict[str, Any],
    uname_key: str,
) -> bool:
    """Restore a user's license from ``used_keys`` / ``issued_keys`` if missing on the user record.

    Never overrides an existing key or an Admin-deleted key record.
    """
    if not isinstance(user, dict) or user.get("role") == "admin":
        return False
    lic = user.get("license")
    if isinstance(lic, dict) and (lic.get("key") or lic.get("deleted_by_admin")):
        return False
    targets = {
        str(uname_key or "").strip().casefold(),
        str(user.get("username") or "").strip().casefold(),
        str(user.get("email") or "").strip().lower(),
    }
    targets.discard("")
    t_locals = {t.split("@", 1)[0] for t in targets if "@" in t}
    targets |= t_locals
    if not targets:
        return False

    candidates: list[dict[str, Any]] = []
    for bucket_name in ("used_keys", "issued_keys"):
        bucket = data.get(bucket_name)
        if not isinstance(bucket, dict):
            continue
        for k_up, rec in bucket.items():
            if not isinstance(rec, dict):
                continue
            if rec.get("deleted_by_admin") or rec.get("revoked") or rec.get("status") == "revoked":
                continue
            owners = {
                str(rec.get("username_key") or "").strip().casefold(),
                str(rec.get("username") or "").strip().casefold(),
                str(rec.get("target_user") or "").strip().casefold(),
                str(rec.get("email") or "").strip().lower(),
            }
            owners.discard("")
            o_locals = {o.split("@", 1)[0] for o in owners if "@" in o}
            owners |= o_locals
            if not (targets & owners):
                continue
            key_val = str(rec.get("key") or k_up or "").strip()
            if not key_val:
                continue
            # Prefer activated/used records and newest timestamp
            score = (
                1 if (rec.get("activated_at") or bucket_name == "used_keys") else 0,
                float(rec.get("updated_at") or rec.get("activated_at") or rec.get("created_at") or 0),
            )
            candidates.append({"score": score, "key": key_val, "rec": rec, "bucket": bucket_name})

    if not candidates:
        return False

    best = max(candidates, key=lambda c: c["score"])
    rec = best["rec"]
    key_val = best["key"]
    permanent = bool(rec.get("permanent"))
    activated_at = float(rec.get("activated_at") or 0)
    expires_at = float(rec.get("expires_at") or 0)
    bound_id = str(rec.get("bound_device_id") or "")
    bound_sum = str(rec.get("bound_device_summary") or rec.get("device_summary") or "")
    is_pending = (not activated_at and best["bucket"] == "issued_keys" and not rec.get("used"))
    user["license"] = {
        "key": key_val,
        "key_type": str(rec.get("key_type") or ("vip" if permanent else "issued")),
        "permanent": permanent,
        "pending_activation": is_pending,
        "duration_seconds": int(rec.get("duration_seconds") or 0),
        "activated_at": activated_at,
        "activated_at_str": str(rec.get("activated_at_str") or ""),
        "expires_at": 0 if permanent else expires_at,
        "expires_at_str": "Vĩnh viễn [VIP]" if permanent else str(rec.get("expires_at_str") or ""),
        "bound_device_id": bound_id,
        "device_id": bound_id,
        "device_summary": bound_sum,
        "devices": (
            [{"device_id": bound_id, "summary": bound_sum, "status": "active"}]
            if bound_id
            else []
        ),
        "updated_at": float(rec.get("updated_at") or time.time()),
    }
    return True
