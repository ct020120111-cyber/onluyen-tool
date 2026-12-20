"""SQLite authentication database, versioned migrations, backup-before-migrate, and integrity checks.

Public interface:
- ``AUTH_SCHEMA_VERSION``
- ``open_auth_db(paths)``
- ``init_and_migrate_auth_db(paths, backup=True) -> dict``: idempotent numbered migrations.
- ``read_auth_dict_from_sqlite(conn) -> dict``
- ``write_auth_dict_to_sqlite(conn, data, session_ttl=SESSION_TTL_SECONDS)``
"""

from __future__ import annotations

import json
import logging
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Any

from ..config import SESSION_TTL_SECONDS
from ..utils.logging_setup import log_event
from ..utils.paths import AppPaths, get_paths
from .passwords import token_digest

_LOGGER = logging.getLogger("onluyen.auth.db")
AUTH_SCHEMA_VERSION = 2

_BASE_DDL = """
CREATE TABLE IF NOT EXISTS users (
    username_key TEXT PRIMARY KEY UNIQUE NOT NULL,
    username TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'user',
    status TEXT NOT NULL DEFAULT 'active',
    created_at REAL NOT NULL DEFAULT 0,
    created_at_str TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL DEFAULT 0,
    last_login_at REAL NOT NULL DEFAULT 0,
    last_login_at_str TEXT NOT NULL DEFAULT '',
    device_json TEXT NOT NULL DEFAULT '{}',
    license_json TEXT NOT NULL DEFAULT '{}',
    meta_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    username_key TEXT NOT NULL,
    device_id TEXT NOT NULL DEFAULT '',
    is_admin INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    last_seen_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS licenses (
    license_key TEXT PRIMARY KEY UNIQUE NOT NULL,
    key_type TEXT NOT NULL DEFAULT 'issued',
    owner_username_key TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'issued',
    permanent INTEGER NOT NULL DEFAULT 0,
    duration_seconds INTEGER NOT NULL DEFAULT 0,
    activated_at REAL NOT NULL DEFAULT 0,
    expires_at REAL NOT NULL DEFAULT 0,
    paused INTEGER NOT NULL DEFAULT 0,
    paused_remaining_seconds INTEGER NOT NULL DEFAULT 0,
    max_devices INTEGER NOT NULL DEFAULT 1,
    revoked INTEGER NOT NULL DEFAULT 0,
    revoke_reason TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL DEFAULT 0,
    meta_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS license_devices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    license_key TEXT NOT NULL,
    device_id TEXT NOT NULL,
    device_name TEXT NOT NULL DEFAULT '',
    device_os TEXT NOT NULL DEFAULT '',
    device_summary TEXT NOT NULL DEFAULT '',
    added_at REAL NOT NULL DEFAULT 0,
    last_seen_at REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'active',
    UNIQUE(license_key, device_id)
);
CREATE TABLE IF NOT EXISTS key_requests (
    id TEXT PRIMARY KEY,
    username_key TEXT NOT NULL DEFAULT '',
    username TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    issued_key TEXT NOT NULL DEFAULT '',
    hours REAL,
    created_at REAL NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL DEFAULT 0,
    meta_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS device_change_requests (
    id TEXT PRIMARY KEY,
    username_key TEXT NOT NULL DEFAULT '',
    username TEXT NOT NULL DEFAULT '',
    license_key TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    remaining_seconds INTEGER NOT NULL DEFAULT 0,
    permanent INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL DEFAULT 0,
    meta_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS kv_meta (
    k TEXT PRIMARY KEY,
    v TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at REAL NOT NULL
);
"""


def open_auth_db(paths: AppPaths | None = None) -> sqlite3.Connection:
    """Open SQLite connection with WAL mode and generous busy timeout."""
    p = paths or get_paths()
    p.data_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p.auth_db_file), timeout=15.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.Error:
        try:
            conn.execute("PRAGMA journal_mode=DELETE")
        except sqlite3.Error:
            pass
    conn.execute("PRAGMA busy_timeout=10000")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def backup_sqlite_db(paths: AppPaths, tag: str = "premigrate") -> Path | None:
    """Create a verified copy/snapshot of ``onluyen_rukya.db`` inside ``backups/`` before migrating."""
    if not paths.auth_db_file.exists():
        return None
    paths.backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    dest = paths.backups_dir / f"{paths.auth_db_file.name}.{tag}.{stamp}.bak"
    conn = open_auth_db(paths)
    try:
        conn.execute(f"VACUUM INTO '{str(dest).replace(chr(39), chr(39)*2)}'")
        return dest
    except sqlite3.OperationalError:
        conn.close()
        shutil.copy2(paths.auth_db_file, dest)
        return dest
    finally:
        try:
            conn.close()
        except Exception:
            pass


def check_db_integrity(conn: sqlite3.Connection) -> tuple[bool, dict[str, int]]:
    """Run ``PRAGMA integrity_check`` and count rows per core table."""
    res = conn.execute("PRAGMA integrity_check").fetchone()
    ok = bool(res and str(res[0]).lower() == "ok")
    counts: dict[str, int] = {}
    for tbl in ("users", "sessions", "licenses", "license_devices", "key_requests", "device_change_requests"):
        row = conn.execute(f"SELECT COUNT(*) AS n FROM {tbl}").fetchone()
        counts[tbl] = int(row["n"] if row else 0)
    return ok, counts


def write_auth_dict_to_sqlite(
    conn: sqlite3.Connection,
    data: dict[str, Any],
    session_ttl: int = SESSION_TTL_SECONDS,
) -> None:
    """Persist full auth dictionary cleanly inside an explicit ``BEGIN IMMEDIATE`` transaction."""
    now = time.time()
    conn.execute("BEGIN IMMEDIATE")
    try:
        users = data.get("users") or {}
        conn.execute("DELETE FROM users")
        for uk, u in users.items():
            if not isinstance(u, dict):
                continue
            key_norm = str(uk).casefold()
            lic = u.get("license") if isinstance(u.get("license"), dict) else {}
            extra = {
                k: v
                for k, v in u.items()
                if k
                not in (
                    "username",
                    "password_hash",
                    "role",
                    "status",
                    "created_at",
                    "created_at_str",
                    "updated_at",
                    "last_login_at",
                    "last_login_at_str",
                    "device",
                    "license",
                )
            }
            conn.execute(
                """INSERT OR REPLACE INTO users
                   (username_key, username, password_hash, role, status, created_at, created_at_str,
                    updated_at, last_login_at, last_login_at_str, device_json, license_json, meta_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    key_norm,
                    str(u.get("username") or key_norm),
                    str(u.get("password_hash") or ""),
                    str(u.get("role") or "user"),
                    str(u.get("status") or "active"),
                    float(u.get("created_at") or now),
                    str(u.get("created_at_str") or ""),
                    float(u.get("updated_at") or u.get("created_at") or now),
                    float(u.get("last_login_at") or 0),
                    str(u.get("last_login_at_str") or ""),
                    json.dumps(u.get("device") or {}, ensure_ascii=False),
                    json.dumps(lic, ensure_ascii=False),
                    json.dumps(extra, ensure_ascii=False),
                ),
            )
            if lic.get("key"):
                lk = str(lic["key"]).upper()
                if lk != "ADMIN-VIP":
                    dev_id = str(lic.get("bound_device_id") or lic.get("device_id") or "")
                    if dev_id and not lic.get("paused"):
                        conn.execute(
                            """INSERT OR REPLACE INTO license_devices
                               (license_key, device_id, device_name, device_os, device_summary, added_at, last_seen_at, status)
                               VALUES (?, ?, ?, ?, ?, ?, ?, 'active')""",
                            (
                                lk,
                                dev_id,
                                str((u.get("device") or {}).get("hostname") or ""),
                                str((u.get("device") or {}).get("os") or ""),
                                str(lic.get("device_summary") or ""),
                                float(lic.get("activated_at") or now),
                                now,
                            ),
                        )

        sessions = data.get("sessions") or {}
        conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
        for tok, s in sessions.items():
            if not isinstance(s, dict):
                continue
            tok_str = str(tok)
            th = (
                tok_str
                if (len(tok_str) == 64 and all(c in "0123456789abcdef" for c in tok_str.lower()))
                else token_digest(tok_str)
            )
            cat = float(s.get("created_at") or now)
            eat = float(s.get("expires_at") or (cat + session_ttl))
            if eat > now:
                conn.execute(
                    """INSERT OR REPLACE INTO sessions
                       (token_hash, username_key, device_id, is_admin, created_at, expires_at, last_seen_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        th,
                        str(s.get("username") or "").casefold(),
                        str(s.get("device_id") or ""),
                        1 if s.get("is_admin") else 0,
                        cat,
                        eat,
                        float(s.get("last_seen_at") or now),
                    ),
                )

        conn.execute("DELETE FROM licenses")
        for bucket_name in ("issued_keys", "used_keys"):
            bucket = data.get(bucket_name) or {}
            for k, rec in bucket.items():
                if not isinstance(rec, dict):
                    continue
                lk = str(rec.get("key") or k).upper()
                owner = str(rec.get("target_user") or rec.get("username_key") or "").casefold()
                is_rev = 1 if (rec.get("revoked") or rec.get("status") == "revoked") else 0
                status_val = "revoked" if is_rev else str(rec.get("status") or ("activated" if bucket_name == "used_keys" else "issued"))
                meta = dict(rec)
                meta["_bucket"] = bucket_name
                conn.execute(
                    """INSERT OR REPLACE INTO licenses
                       (license_key, key_type, owner_username_key, status, permanent, duration_seconds,
                        activated_at, expires_at, paused, paused_remaining_seconds, max_devices,
                        revoked, revoke_reason, updated_at, meta_json)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        lk,
                        str(rec.get("key_type") or ("issued" if bucket_name == "issued_keys" else "dynamic")),
                        owner,
                        status_val,
                        1 if rec.get("permanent") else 0,
                        int(rec.get("duration_seconds") or 0),
                        float(rec.get("activated_at") or 0),
                        float(rec.get("expires_at") or 0),
                        1 if (rec.get("paused") or status_val == "paused") else 0,
                        int(rec.get("paused_remaining_seconds") or 0),
                        max(1, int(rec.get("max_devices") or 1)),
                        is_rev,
                        str(rec.get("revoke_reason") or ""),
                        float(rec.get("updated_at") or rec.get("activated_at") or rec.get("created_at") or now),
                        json.dumps(meta, ensure_ascii=False),
                    ),
                )

        conn.execute("DELETE FROM key_requests")
        for kr in (data.get("key_requests") or [])[:200]:
            if not isinstance(kr, dict) or not kr.get("id"):
                continue
            conn.execute(
                """INSERT OR REPLACE INTO key_requests
                   (id, username_key, username, status, issued_key, hours, created_at, updated_at, meta_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    str(kr["id"]),
                    str(kr.get("username_key") or kr.get("username") or "").casefold(),
                    str(kr.get("username") or ""),
                    str(kr.get("status") or "pending"),
                    str(kr.get("issued_key") or ""),
                    kr.get("hours"),
                    float(kr.get("created_at") or now),
                    float(kr.get("updated_at") or kr.get("created_at") or now),
                    json.dumps(kr, ensure_ascii=False),
                ),
            )

        conn.execute("DELETE FROM device_change_requests")
        for dr in (data.get("device_change_requests") or [])[:200]:
            if not isinstance(dr, dict) or not dr.get("id"):
                continue
            conn.execute(
                """INSERT OR REPLACE INTO device_change_requests
                   (id, username_key, username, license_key, status, remaining_seconds, permanent,
                    created_at, updated_at, meta_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    str(dr["id"]),
                    str(dr.get("username_key") or dr.get("username") or "").casefold(),
                    str(dr.get("username") or ""),
                    str(dr.get("key") or ""),
                    str(dr.get("status") or "pending"),
                    int(dr.get("remaining_seconds") or 0),
                    1 if dr.get("permanent") else 0,
                    float(dr.get("created_at") or now),
                    float(dr.get("updated_at") or dr.get("created_at") or now),
                    json.dumps(dr, ensure_ascii=False),
                ),
            )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


def read_auth_dict_from_sqlite(conn: sqlite3.Connection) -> dict[str, Any]:
    """Read auth dictionary from SQLite matching v2.0.2 JSON/dict structure."""
    now = time.time()
    out: dict[str, Any] = {
        "users": {},
        "sessions": {},
        "issued_keys": {},
        "used_keys": {},
        "key_requests": [],
        "device_change_requests": [],
    }
    for row in conn.execute("SELECT * FROM users"):
        try:
            extra = json.loads(row["meta_json"] or "{}")
        except json.JSONDecodeError:
            extra = {}
        u = dict(extra) if isinstance(extra, dict) else {}
        u.update(
            {
                "username": row["username"],
                "password_hash": row["password_hash"],
                "role": row["role"],
                "status": row["status"] or "active",
                "created_at": row["created_at"],
                "created_at_str": row["created_at_str"],
                "updated_at": row["updated_at"],
                "last_login_at": row["last_login_at"],
                "last_login_at_str": row["last_login_at_str"],
                "device": json.loads(row["device_json"] or "{}"),
                "license": json.loads(row["license_json"] or "{}"),
            }
        )
        out["users"][row["username_key"]] = u

    for row in conn.execute("SELECT * FROM sessions WHERE expires_at > ?", (now,)):
        out["sessions"][row["token_hash"]] = {
            "username": row["username_key"],
            "device_id": row["device_id"],
            "is_admin": bool(row["is_admin"]),
            "created_at": row["created_at"],
            "expires_at": row["expires_at"],
            "last_seen_at": row["last_seen_at"],
        }

    for row in conn.execute("SELECT * FROM licenses"):
        try:
            rec = json.loads(row["meta_json"] or "{}")
        except json.JSONDecodeError:
            rec = {}
        if not isinstance(rec, dict):
            rec = {}
        bucket = rec.pop("_bucket", "issued_keys" if row["key_type"] in ("issued", "signed") else "used_keys")
        rec.update(
            {
                "key": row["license_key"],
                "key_type": row["key_type"],
                "status": row["status"],
                "permanent": bool(row["permanent"]),
                "duration_seconds": row["duration_seconds"],
                "activated_at": row["activated_at"],
                "expires_at": row["expires_at"],
                "paused": bool(row["paused"]),
                "paused_remaining_seconds": row["paused_remaining_seconds"],
                "max_devices": row["max_devices"],
                "revoked": bool(row["revoked"]),
                "revoke_reason": row["revoke_reason"],
                "updated_at": row["updated_at"],
            }
        )
        out[bucket][row["license_key"]] = rec

    for row in conn.execute("SELECT meta_json FROM key_requests ORDER BY created_at DESC LIMIT 200"):
        try:
            out["key_requests"].append(json.loads(row["meta_json"] or "{}"))
        except json.JSONDecodeError:
            pass
    for row in conn.execute("SELECT meta_json FROM device_change_requests ORDER BY created_at DESC LIMIT 200"):
        try:
            out["device_change_requests"].append(json.loads(row["meta_json"] or "{}"))
        except json.JSONDecodeError:
            pass
    return out


def init_and_migrate_auth_db(paths: AppPaths | None = None, backup: bool = True) -> dict[str, Any]:
    """Initialize schema, run sequential idempotent migrations, and verify DB integrity."""
    p = paths or get_paths()
    backup_path = None
    if backup and p.auth_db_file.exists():
        backup_path = backup_sqlite_db(p, tag="premigrate")

    conn = open_auth_db(p)
    try:
        conn.executescript(_BASE_DDL)
        cur_ver = int(conn.execute("PRAGMA user_version").fetchone()[0] or 0)

        # Migration 1: ensure base schema & record 0001_init_schema
        if cur_ver < 1:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    "INSERT OR IGNORE INTO schema_migrations(version, name, applied_at) VALUES (1, '0001_init_schema', ?)",
                    (time.time(),),
                )
                conn.execute("PRAGMA user_version = 1")
                conn.execute("COMMIT")
                cur_ver = 1
            except Exception:
                conn.execute("ROLLBACK")
                raise

        # Migration 2: idempotent import from legacy tool_users.json + schema_version=2
        if cur_ver < 2:
            migrated_row = conn.execute("SELECT v FROM kv_meta WHERE k='migrated_json_v1'").fetchone()
            already_imported = bool(migrated_row and migrated_row["v"] == "1")
            if not already_imported and p.tool_auth_file.exists():
                p.backups_dir.mkdir(parents=True, exist_ok=True)
                json_bak = p.backups_dir / f"{p.tool_auth_file.name}.bak.{time.strftime('%Y%m%d_%H%M%S')}"
                json_bak.write_bytes(p.tool_auth_file.read_bytes())
                raw = json.loads(p.tool_auth_file.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and raw.get("users"):
                    existing = conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()
                    if not (existing and int(existing["n"] or 0) > 0):
                        write_auth_dict_to_sqlite(conn, raw)
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute("INSERT OR REPLACE INTO kv_meta(k, v) VALUES ('migrated_json_v1', '1')")
                conn.execute(
                    "INSERT OR IGNORE INTO schema_migrations(version, name, applied_at) VALUES (2, '0002_import_legacy_json', ?)",
                    (time.time(),),
                )
                conn.execute(f"PRAGMA user_version = {AUTH_SCHEMA_VERSION}")
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        ok, counts = check_db_integrity(conn)
        if not ok:
            raise sqlite3.DatabaseError("SQLite PRAGMA integrity_check failed after migration")
        log_event(
            "DATABASE",
            f"SQLite ready schema_v={AUTH_SCHEMA_VERSION} users={counts['users']} licenses={counts['licenses']}",
            paths=p,
        )
        return {
            "ok": ok,
            "schema_version": AUTH_SCHEMA_VERSION,
            "counts": counts,
            "backup": str(backup_path) if backup_path else "",
        }
    finally:
        conn.close()
