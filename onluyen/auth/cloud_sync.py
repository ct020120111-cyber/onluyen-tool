"""Deterministic cloud database merge with conflict reporting for multi-host sync."""

from __future__ import annotations

import copy
from typing import Any

from ..utils.logging_setup import log_event


def merge_auth_databases(
    local_db: dict[str, Any],
    remote_db: dict[str, Any],
    admin_username_key: str = "admin",
) -> tuple[bool, list[str]]:
    """Merge local and remote auth dicts deterministically by newest timestamps.

    Returns ``(changed, audit_notes)`` without blindly overwriting newer local records.
    """
    if not isinstance(remote_db, dict):
        return False, []
    changed = False
    notes: list[str] = []

    l_users = local_db.setdefault("users", {})
    r_users = remote_db.get("users") or {}
    for uk, ru in r_users.items():
        if not isinstance(ru, dict) or str(uk).casefold() == admin_username_key.casefold():
            continue
        lu = l_users.get(uk)
        if lu is None:
            l_users[uk] = copy.deepcopy(ru)
            changed = True
            notes.append(f"added_user:{uk}")
            continue
        l_ts = float(lu.get("updated_at") or lu.get("created_at") or 0)
        r_ts = float(ru.get("updated_at") or ru.get("created_at") or 0)
        if not lu.get("password_hash") and ru.get("password_hash"):
            lu["password_hash"] = ru["password_hash"]
            changed = True
        if r_ts > l_ts:
            lu["status"] = ru.get("status") or lu.get("status") or "active"
            if float(ru.get("last_login_at") or 0) > float(lu.get("last_login_at") or 0):
                lu["last_login_at"] = ru.get("last_login_at", 0)
                lu["last_login_at_str"] = ru.get("last_login_at_str", "")
                lu["device"] = copy.deepcopy(ru.get("device") or lu.get("device") or {})
            l_lic = lu.get("license") or {}
            r_lic = ru.get("license") or {}
            l_lic_ts = float(l_lic.get("updated_at") or l_lic.get("paused_at") or l_lic.get("activated_at") or 0)
            r_lic_ts = float(r_lic.get("updated_at") or r_lic.get("paused_at") or r_lic.get("activated_at") or 0)
            if r_lic and (not l_lic or r_lic_ts >= l_lic_ts):
                lu["license"] = copy.deepcopy(r_lic)
            lu["updated_at"] = r_ts
            changed = True
            notes.append(f"updated_user:{uk}")
        elif (ru.get("status") in ("locked", "revoked")) and r_ts >= l_ts:
            if lu.get("status") != ru["status"]:
                lu["status"] = ru["status"]
                changed = True
                notes.append(f"status_sync:{uk}={ru['status']}")

    rank_issued = {"issued": 1, "activated": 2, "paused": 3, "deleted": 4, "revoked": 5}
    for bucket in ("issued_keys", "used_keys"):
        lb = local_db.setdefault(bucket, {})
        rb = remote_db.get(bucket) or {}
        for kk, rv in rb.items():
            if not isinstance(rv, dict):
                continue
            lv = lb.get(kk)
            if lv is None:
                lb[kk] = copy.deepcopy(rv)
                changed = True
                notes.append(f"added_key:{kk}")
                continue
            l_upd = float(lv.get("updated_at") or lv.get("activated_at") or lv.get("created_at") or 0)
            r_upd = float(rv.get("updated_at") or rv.get("activated_at") or rv.get("created_at") or 0)
            if r_upd > l_upd or rank_issued.get(rv.get("status", ""), 0) > rank_issued.get(lv.get("status", ""), 0):
                lb[kk] = copy.deepcopy(rv)
                changed = True
                notes.append(f"updated_key:{kk}")

    for list_key, rank_map in (
        ("key_requests", {"pending": 1, "created": 2, "activated": 3}),
        ("device_change_requests", {"pending": 1, "confirmed": 2}),
    ):
        l_list = local_db.setdefault(list_key, [])
        by_id = {x.get("id"): x for x in l_list if isinstance(x, dict) and x.get("id")}
        for rx in (remote_db.get(list_key) or []):
            if not isinstance(rx, dict) or not rx.get("id"):
                continue
            lx = by_id.get(rx["id"])
            if lx is None:
                by_id[rx["id"]] = copy.deepcopy(rx)
                changed = True
            elif rank_map.get(rx.get("status", ""), 0) > rank_map.get(lx.get("status", ""), 0):
                by_id[rx["id"]] = copy.deepcopy(rx)
                changed = True
        merged_items = sorted(by_id.values(), key=lambda x: float(x.get("created_at") or 0), reverse=True)[:150]
        if merged_items != l_list:
            local_db[list_key] = merged_items
            changed = True

    if notes:
        log_event("DATABASE", f"Cloud merge applied ({len(notes)} changes): {', '.join(notes[:12])}")
    return changed, notes
