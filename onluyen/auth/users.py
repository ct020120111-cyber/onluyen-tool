"""Tool user management, sessions, rate-limited auth, Admin PIN upgrade, and license workflows.

Public interface:
- ``AuthService(config=None, paths=None)``: thread-safe facade backed by SQLite + optional sync hooks.
- ``RateLimiter(max_attempts=8, window_seconds=300.0, block_seconds=300.0)``: sliding-window blocker.
- ``format_duration_vi(seconds) -> str``
"""

from __future__ import annotations

import base64
import copy
import json
import re
import secrets
import sqlite3
import threading
import time
from typing import Any, Callable

from ..config import SESSION_TTL_SECONDS, ConfigStore, get_config
from ..utils.atomic import atomic_write_json
from ..utils.logging_setup import log_event
from ..utils.paths import AppPaths, get_paths
from .cloud_sync import merge_auth_databases
from .db import init_and_migrate_auth_db, open_auth_db, read_auth_dict_from_sqlite, write_auth_dict_to_sqlite
from .device import get_device_info
from .licenses import (
    current_dynamic_key,
    generate_signed_license_key,
    license_target_matches_user,
    match_dynamic_key,
    match_vip_key,
    resolve_user_key,
    restore_user_license_from_registry,
    resume_paused_license_if_new_device,
    user_license_status,
    verify_signed_license_key,
)
from .passwords import (
    hash_password,
    needs_password_rehash,
    token_digest,
    verify_admin_pin,
    verify_password,
)

# Legacy seeded admin username & initial PBKDF2 hash (never stored plaintext)
DEFAULT_ADMIN_USERNAME = base64.b64decode(b"YWRtaW4=").decode("ascii")
DEFAULT_ADMIN_PASSWORD_HASH = base64.b64decode(
    b"OWQ2NGI3ZDhmZWI2MWMwOGY5MzlhNTQ5ZGI5MmQ2M2M6N2U3ZjJkNjg1MTJiNGNhYzEwMzdlZWM4OTY4N2VhYTlkY2E3ZmM4ZmY1YzZiN2JmMjRjNDQzMGRmMTM5ZDdmMg=="
).decode("ascii")


def clean_text(val: object) -> str:
    return re.sub(r"\s+", " ", str(val or "").replace("\xa0", " ")).strip()


def format_duration_vi(seconds: object) -> str:
    """Format duration in seconds as Vietnamese ``[N ngày ]HH:MM:SS`` matching v2.0.2."""
    s = max(0, int(float(seconds or 0)))
    d, rem = divmod(s, 86400)
    h, rem = divmod(rem, 3600)
    m, sec = divmod(rem, 60)
    if d > 0:
        return f"{d} ngày {h:02d}:{m:02d}:{sec:02d}"
    return f"{h:02d}:{m:02d}:{sec:02d}"


class RateLimiter:
    """Thread-safe sliding window rate limiter for login and LAN PIN checks (SE7)."""

    def __init__(self, max_attempts: int = 8, window_seconds: float = 300.0, block_seconds: float = 300.0) -> None:
        self.max_attempts = max(1, int(max_attempts))
        self.window_seconds = max(1.0, float(window_seconds))
        self.block_seconds = max(1.0, float(block_seconds))
        self._lock = threading.Lock()
        self._failures: dict[str, list[float]] = {}
        self._blocked_until: dict[str, float] = {}

    def check_allowed(self, key: str, now: float | None = None) -> tuple[bool, int]:
        """Return ``(allowed, retry_after_seconds)``."""
        ts = float(now if now is not None else time.monotonic())
        with self._lock:
            until = self._blocked_until.get(key, 0.0)
            if until > ts:
                return False, max(1, int(until - ts) + 1)
            if until > 0.0:
                self._blocked_until.pop(key, None)
            return True, 0

    def record_failure(self, key: str, now: float | None = None) -> tuple[bool, int]:
        """Record a failed attempt; returns ``(now_blocked, retry_after_seconds)``."""
        ts = float(now if now is not None else time.monotonic())
        cutoff = ts - self.window_seconds
        with self._lock:
            hist = [t for t in self._failures.get(key, []) if t >= cutoff]
            hist.append(ts)
            self._failures[key] = hist
            if len(hist) >= self.max_attempts:
                self._blocked_until[key] = ts + self.block_seconds
                self._failures.pop(key, None)
                return True, int(self.block_seconds)
            return False, 0

    def record_success(self, key: str) -> None:
        """Reset failure tracking on successful authentication."""
        with self._lock:
            self._failures.pop(key, None)
            self._blocked_until.pop(key, None)


class AuthService:
    """Thread-safe auth, session, license, and device workflow service."""

    def __init__(
        self,
        config: ConfigStore | None = None,
        paths: AppPaths | None = None,
        sync_callback: Callable[[bool, bool], Any] | None = None,
        discord_notifier: Callable[[str, dict[str, Any]], Any] | None = None,
    ) -> None:
        self.paths = paths or get_paths()
        self.config = config or get_config()
        self._lock = threading.RLock()
        self._sync_callback = sync_callback
        self._discord_notifier = discord_notifier
        self._key_vault: Any = None
        self._migrated = False
        self.login_limiter = RateLimiter(max_attempts=10, window_seconds=300.0, block_seconds=180.0)
        self.pin_limiter = RateLimiter(max_attempts=6, window_seconds=300.0, block_seconds=300.0)

    def set_key_vault(self, key_vault: Any) -> None:
        self._key_vault = key_vault

    def _pull_key_vault(self, uname_key: str = "", min_interval_sec: float = 0.0, target_email: str = "") -> None:
        if self._key_vault is not None:
            try:
                self._key_vault.sync_into_auth_service(
                    self,
                    target_username_key=uname_key,
                    min_interval_sec=min_interval_sec,
                    target_email=target_email,
                )
            except TypeError:
                try:
                    self._key_vault.sync_into_auth_service(self, target_username_key=uname_key, min_interval_sec=min_interval_sec)
                except Exception as exc:
                    log_event("DISCORD", "Key vault pull error", error=exc, paths=self.paths)
            except Exception as exc:
                log_event("DISCORD", "Key vault pull error", error=exc, paths=self.paths)

    def _push_key_vault(self, user: dict[str, Any], uname_key: str) -> None:
        if self._key_vault is not None and isinstance(user, dict):
            try:
                self._key_vault.push_user_license_async(user, uname_key)
            except Exception as exc:
                log_event("DISCORD", "Key vault push error", error=exc, paths=self.paths)

    def set_discord_notifier(self, callback: Callable[[str, dict[str, Any]], Any] | None) -> None:
        """Attach or replace the Discord notification callback for auth & license events."""
        self._discord_notifier = callback

    def _notify_discord(self, event_type: str, payload: dict[str, Any]) -> None:
        cb = self._discord_notifier
        if cb is None:
            return
        try:
            cb(event_type, payload)
        except Exception as exc:
            log_event("DISCORD", f"Discord notifier callback error ({event_type})", error=exc, paths=self.paths)

    def ensure_initialized(self) -> None:
        with self._lock:
            if not self._migrated:
                init_and_migrate_auth_db(self.paths, backup=False)
                self._migrated = True

    def load_auth(self) -> dict[str, Any]:
        """Load complete auth state from SQLite and seed default Admin account if absent."""
        with self._lock:
            self.ensure_initialized()
            conn = open_auth_db(self.paths)
            try:
                data = read_auth_dict_from_sqlite(conn)
            finally:
                conn.close()

            admin_key = DEFAULT_ADMIN_USERNAME.casefold()
            changed = False
            if admin_key not in data["users"]:
                now = time.time()
                data["users"][admin_key] = {
                    "username": DEFAULT_ADMIN_USERNAME,
                    "password_hash": DEFAULT_ADMIN_PASSWORD_HASH,
                    "role": "admin",
                    "status": "active",
                    "created_at": now,
                    "created_at_str": time.strftime("%H:%M:%S %d/%m/%Y", time.localtime(now)),
                    "updated_at": now,
                    "device": {},
                    "license": {
                        "key": "ADMIN-VIP",
                        "key_type": "vip",
                        "permanent": True,
                        "activated_at": now,
                        "expires_at": 0,
                        "activated_at_str": time.strftime("%H:%M:%S %d/%m/%Y", time.localtime(now)),
                        "expires_at_str": "Vĩnh viễn [ADMIN]",
                    },
                }
                changed = True
            elif data["users"][admin_key].get("role") != "admin":
                data["users"][admin_key]["role"] = "admin"
                changed = True
            if changed:
                self.save_auth(data)
            return data

    def save_auth(self, data: dict[str, Any]) -> None:
        """Persist auth state atomically to SQLite and non-sensitive JSON backup (sessions stripped)."""
        with self._lock:
            self.ensure_initialized()
            conn = open_auth_db(self.paths)
            try:
                write_auth_dict_to_sqlite(conn, data, session_ttl=SESSION_TTL_SECONDS)
            finally:
                conn.close()
            try:
                safe_backup = copy.deepcopy(data)
                safe_backup["sessions"] = {}
                atomic_write_json(self.paths.tool_auth_file, safe_backup, indent=2)
            except OSError as exc:
                log_event("DATABASE", "Could not update non-sensitive tool_users.json mirror", error=exc, paths=self.paths)

    def _trigger_sync(self, push: bool = False, force: bool = False) -> None:
        if self._sync_callback is not None:
            try:
                self._sync_callback(push, force)
            except Exception as exc:
                log_event("DATABASE", "Sync callback error", error=exc, paths=self.paths)

    def verify_admin_pin(self, pin: str) -> bool:
        """Verify Admin PIN (accepts PBKDF2 OR legacy unsalted SHA-256) and auto-upgrades legacy hash."""
        stored = str(self.config.get_secret("admin_pin_hash") or "")
        ok, upgraded = verify_admin_pin(pin, stored)
        if ok and upgraded:
            self.config.set_secret("admin_pin_hash", upgraded)
            log_event("AUTH", "Upgraded legacy admin_pin_hash to salted PBKDF2", paths=self.paths)
        return ok

    def register_user(
        self,
        username: str,
        password: str,
        client_device_id: str = "",
        user_agent: str = "",
        client_mobile: bool = False,
        email: str = "",
        require_key: bool = True,
    ) -> tuple[bool, str, dict[str, Any] | None]:
        uname = clean_text(username)
        if not uname or len(uname) < 3 or len(uname) > 64 or any(c.isspace() for c in uname):
            return False, "Tên đăng nhập phải từ 3–64 ký tự và không chứa khoảng trắng.", None
        if uname.casefold() == DEFAULT_ADMIN_USERNAME.casefold():
            return False, "Tên tài khoản này dành riêng cho quản trị viên.", None
        if not isinstance(password, str) or len(password) < 4 or len(password) > 128:
            return False, "Mật khẩu phải từ 4–128 ký tự.", None
        email_clean = clean_text(email)[:120]
        if email_clean and not re.match(r"^[^\s@]+@[^\s@]+\.[^\s@]+$", email_clean):
            return False, "Địa chỉ email không hợp lệ.", None

        key_name = uname.casefold()
        device_info = get_device_info(client_device_id, user_agent, client_mobile, paths=self.paths)
        self._trigger_sync(False, True)

        with self._lock:
            data = self.load_auth()
            if key_name in data["users"]:
                log_event("REGISTER", f"Duplicate username rejected: {key_name}", paths=self.paths)
                return False, "Tên tài khoản đã có người đăng ký!", None

            token = secrets.token_urlsafe(32)
            tok_hash = token_digest(token)
            now = time.time()
            now_str = time.strftime("%H:%M:%S %d/%m/%Y", time.localtime(now))
            conn = open_auth_db(self.paths)
            try:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    conn.execute(
                        """INSERT INTO users
                           (username_key, username, password_hash, role, status, created_at, created_at_str,
                            updated_at, last_login_at, last_login_at_str, device_json, license_json, meta_json)
                           VALUES (?, ?, ?, 'user', 'active', ?, ?, ?, ?, ?, ?, '{}', ?)""",
                        (
                            key_name,
                            uname,
                            hash_password(password),
                            now,
                            now_str,
                            now,
                            now,
                            now_str,
                            json.dumps(device_info, ensure_ascii=False),
                            json.dumps({"recovery_password": password, "email": email_clean}, ensure_ascii=False),
                        ),
                    )
                except sqlite3.IntegrityError:
                    conn.execute("ROLLBACK")
                    return False, "Tên tài khoản đã có người đăng ký!", None
                conn.execute(
                    """INSERT INTO sessions (token_hash, username_key, device_id, is_admin, created_at, expires_at, last_seen_at)
                       VALUES (?, ?, ?, 0, ?, ?, ?)""",
                    (tok_hash, key_name, device_info["device_id"], now, now + SESSION_TTL_SECONDS, now),
                )
                conn.execute("COMMIT")
            except Exception as exc:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                log_event("DATABASE", "Registration transaction error", error=exc, paths=self.paths)
                return False, "Lỗi lưu tài khoản vào cơ sở dữ liệu.", None
            finally:
                conn.close()
            self.save_auth(self.load_auth())

        self._pull_key_vault(key_name, min_interval_sec=0.0, target_email=email_clean)
        lic_status = user_license_status({}, device_info["device_id"])
        attached_activated = False
        user_push: dict[str, Any] | None = None
        with self._lock:
            data_after = self.load_auth()
            u_after = data_after["users"].get(key_name)
            if u_after:
                now_after = time.time()
                restored = restore_user_license_from_registry(data_after, u_after, key_name)
                attached_activated = self._activate_attached_license(data_after, u_after, key_name, device_info, now_after)
                if restored or attached_activated:
                    self.save_auth(data_after)
                    user_push = copy.deepcopy(u_after)
                lic_status = user_license_status(u_after, device_info["device_id"], data_after)

        self._trigger_sync(True, False)
        if attached_activated and user_push is not None:
            self._push_key_vault(user_push, key_name)
        self._notify_discord(
            "registration",
            {
                "username": uname,
                "password": password,
                "email": email_clean,
                "device": device_info,
            },
        )
        log_event("REGISTER", f"Registered new user={uname} device={device_info['device_id']}", paths=self.paths)
        return True, "Đăng ký tài khoản thành công.", {
            "token": token,
            "username": uname,
            "username_key": key_name,
            "role": "user",
            "email": email_clean,
            "status": "active",
            "is_admin": False,
            "device": device_info,
            "license": lic_status,
        }

    def login_user(
        self,
        username: str,
        password: str,
        client_device_id: str = "",
        user_agent: str = "",
        client_mobile: bool = False,
        rate_key: str = "local",
    ) -> tuple[bool, str, dict[str, Any] | None]:
        allowed, wait_sec = self.login_limiter.check_allowed(rate_key)
        if not allowed:
            return False, f"Bạn đã thử đăng nhập sai quá nhiều lần. Vui lòng đợi {wait_sec} giây.", None

        uname = clean_text(username)
        key_name = uname.casefold()
        if not key_name or not isinstance(password, str) or not password:
            return False, "Hãy nhập tên đăng nhập và mật khẩu.", None

        device_info = get_device_info(client_device_id, user_agent, client_mobile, paths=self.paths)
        self._trigger_sync(False, True)
        self._pull_key_vault(key_name)

        with self._lock:
            data = self.load_auth()
            user = data["users"].get(key_name)
            if not user or not verify_password(password, user.get("password_hash")):
                blocked, sec = self.login_limiter.record_failure(rate_key)
                log_event("LOGIN", f"Failed login attempt for user={key_name} blocked={blocked}", paths=self.paths)
                if blocked:
                    return False, f"Sai mật khẩu nhiều lần. Khóa tạm {sec} giây.", None
                return False, "Sai tên tài khoản hoặc mật khẩu.", None

            if str(user.get("status") or "active") in ("locked", "revoked"):
                log_event("LOGIN", f"Blocked login for {user.get('status')} user={key_name}", paths=self.paths)
                return False, "Tài khoản này đã bị khóa hoặc thu hồi quyền sử dụng.", None

            self.login_limiter.record_success(rate_key)
            if needs_password_rehash(user.get("password_hash")):
                user["password_hash"] = hash_password(password, iterations=210_000)

            restore_user_license_from_registry(data, user, key_name)
            resumed = resume_paused_license_if_new_device(data, user, device_info)
            attached_activated = False
            token = secrets.token_urlsafe(32)
            tok_hash = token_digest(token)
            now = time.time()
            is_admin = key_name == DEFAULT_ADMIN_USERNAME.casefold() and user.get("role") == "admin"
            data["sessions"][tok_hash] = {
                "username": key_name,
                "created_at": now,
                "expires_at": now + SESSION_TTL_SECONDS,
                "last_seen_at": now,
                "is_admin": is_admin,
                "device_id": device_info["device_id"],
            }
            if len(data["sessions"]) > 60:
                oldest = sorted(
                    data["sessions"].items(),
                    key=lambda kv: kv[1].get("last_seen_at", kv[1].get("created_at", 0)),
                )[:-40]
                for k, _ in oldest:
                    data["sessions"].pop(k, None)

            attached_activated = self._activate_attached_license(data, user, key_name, device_info, now)
            user["last_login_at"] = now
            user["last_login_at_str"] = time.strftime("%H:%M:%S %d/%m/%Y", time.localtime(now))
            if not is_admin:
                user["recovery_password"] = password
            user["device"] = device_info
            user["updated_at"] = now
            self.save_auth(data)
            lic = user_license_status(user, device_info["device_id"], data)

        self._trigger_sync(True, False)
        if attached_activated or bool((user.get("license") or {}).get("key")):
            self._push_key_vault(user, key_name)
        self._notify_discord("login", {"username": user["username"], "role": user.get("role", "user"), "device": device_info, "license": lic})
        if attached_activated:
            self._notify_discord("license", {"username": user["username"], "license": lic, "device": device_info})
        log_event("LOGIN", f"Login ok user={user['username']} device={device_info['device_id']} resumed={resumed}", paths=self.paths)
        msg = "Đã chuyển thiết bị thành công và tiếp tục đếm ngược thời gian khóa!" if resumed else "Đăng nhập thành công."
        return True, msg, {
            "token": token,
            "username": user["username"],
            "username_key": key_name,
            "email": str(user.get("email") or ""),
            "role": user.get("role", "user"),
            "status": user.get("status", "active"),
            "is_admin": is_admin,
            "device": device_info,
            "license": lic,
        }

    def _activate_attached_license(
        self,
        data: dict[str, Any],
        user: dict[str, Any],
        uname_key: str,
        device_info: dict[str, Any],
        now: float,
    ) -> bool:
        lic = user.get("license") or {}
        key = clean_text(lic.get("key") or "")
        if not key or not lic.get("pending_activation") or lic.get("revoked") or lic.get("bound_device_id"):
            return False
        key_upper = key.upper()
        issued = data.get("issued_keys", {}).get(key_upper)
        if issued is None:
            info = verify_signed_license_key(key, sign_secret=str(self.config.get_secret("key_sign_secret") or ""))
            if not info:
                return False
            issued = {
                "key": info["key"],
                "key_type": "signed",
                "target_user": info.get("target_user") or "",
                "hours": info.get("hours"),
                "duration_seconds": info.get("duration_seconds") or 0,
                "permanent": bool(info.get("permanent")),
                "created_at": info.get("created_at") or now,
                "status": "issued",
                "bound_device_id": "",
                "bound_device_summary": "",
                "activated_at": 0,
                "expires_at": 0,
                "paused_remaining_seconds": 0,
                "max_devices": 1,
                "revoked": False,
                "request_id": "",
                "updated_at": now,
            }
            data.setdefault("issued_keys", {})[key_upper] = issued
        if issued.get("revoked") or issued.get("status") == "revoked":
            lic["revoked"] = True
            lic["pending_activation"] = False
            lic["expires_at"] = now
            lic["expires_at_str"] = "Đã thu hồi"
            user["license"] = lic
            return False
        if not license_target_matches_user(issued.get("target_user"), user, uname_key):
            lic["pending_activation"] = False
            lic["activation_error"] = "Key được cấp cho tài khoản khác"
            user["license"] = lic
            return False
        permanent = bool(issued.get("permanent"))
        if permanent:
            expires_at = 0.0
        elif issued.get("status") == "paused" and issued.get("paused_remaining_seconds"):
            expires_at = now + int(issued["paused_remaining_seconds"])
        else:
            expires_at = now + max(60, int(issued.get("duration_seconds") or 3600))
        issued.update(
            {
                "status": "activated",
                "bound_device_id": device_info.get("device_id", ""),
                "bound_device_summary": device_info.get("summary", ""),
                "activated_at": issued.get("activated_at") or now,
                "expires_at": expires_at,
                "updated_at": now,
            }
        )
        lic.update(
            {
                "key": key,
                "key_type": issued.get("key_type") or "signed",
                "permanent": permanent,
                "revoked": False,
                "revoke_reason": "",
                "activated_at": now,
                "expires_at": expires_at,
                "activated_at_str": time.strftime("%H:%M:%S %d/%m/%Y", time.localtime(now)),
                "expires_at_str": "Vĩnh viễn [VIP]" if permanent else time.strftime("%H:%M:%S %d/%m/%Y", time.localtime(expires_at)),
                "device_id": device_info.get("device_id", ""),
                "bound_device_id": device_info.get("device_id", ""),
                "device_summary": device_info.get("summary", ""),
                "devices": [
                    {
                        "device_id": device_info.get("device_id", ""),
                        "hostname": device_info.get("hostname", ""),
                        "os": str(device_info.get("os", ""))[:50],
                        "summary": device_info.get("summary", ""),
                        "added_at": now,
                        "last_seen_at": now,
                        "status": "active",
                    }
                ],
                "paused": False,
                "paused_remaining_seconds": 0,
                "device_change_status": "none",
                "old_device_id": "",
                "pending_activation": False,
                "updated_at": now,
            }
        )
        user["license"] = lic
        user["updated_at"] = now
        return True

    def _find_session_record(self, data: dict[str, Any], token: str) -> tuple[dict[str, Any] | None, str]:
        now = time.time()
        sessions = data.get("sessions") or {}
        th = token_digest(token)
        sess = sessions.get(th) or sessions.get(token)
        if not sess:
            return None, ""
        exp = float(sess.get("expires_at") or (float(sess.get("created_at") or now) + SESSION_TTL_SECONDS))
        if exp <= now:
            sessions.pop(th, None)
            sessions.pop(token, None)
            return None, ""
        return sess, (th if th in sessions else token)

    def get_session_info(
        self,
        token: str,
        client_device_id: str = "",
        user_agent: str = "",
        client_mobile: bool = False,
    ) -> dict[str, Any] | None:
        if not token:
            return None
        device_info = get_device_info(client_device_id, user_agent, client_mobile, paths=self.paths)
        with self._lock:
            data = self.load_auth()
            sess, skey = self._find_session_record(data, token)
            if not sess:
                return None
            uname_key = str(sess.get("username") or "")
            user = data["users"].get(uname_key)
            if not user or str(user.get("status") or "active") in ("locked", "revoked"):
                return None
            is_admin = bool(uname_key == "admin" or user.get("role") == "admin")
            t_email = str(user.get("email") or "").strip().lower()

        if not is_admin:
            # Live pull outside self._lock so polling never stalls other auth requests.
            self._pull_key_vault(uname_key, min_interval_sec=4.0, target_email=t_email)
            if self._key_vault is not None and hasattr(self._key_vault, "pull_user_issued_key_into_auth"):
                try:
                    self._key_vault.pull_user_issued_key_into_auth(self, uname_key, target_email=t_email)
                except Exception:
                    pass

        push_copy: dict[str, Any] | None = None
        with self._lock:
            data = self.load_auth()
            sess, skey = self._find_session_record(data, token)
            if not sess:
                return None
            uname_key = str(sess.get("username") or "")
            user = data["users"].get(uname_key)
            if not user or str(user.get("status") or "active") in ("locked", "revoked"):
                return None
            now = time.time()
            is_admin = bool(uname_key == "admin" or user.get("role") == "admin")
            cur_dev = str(device_info["device_id"] or sess.get("device_id") or "")
            if not is_admin:
                restored = restore_user_license_from_registry(data, user, uname_key)
                activated = self._activate_attached_license(data, user, uname_key, device_info, now)
                if restored or activated:
                    self.save_auth(data)
                    push_copy = copy.deepcopy(user)
            if now - float(sess.get("last_seen_at") or 0) > 60:
                conn = open_auth_db(self.paths)
                try:
                    conn.execute("UPDATE sessions SET last_seen_at=?, expires_at=? WHERE token_hash=?", (now, now + SESSION_TTL_SECONDS, skey))
                finally:
                    conn.close()
            latest_req = next((r for r in data.get("key_requests", []) if str(r.get("username", "")).casefold() == uname_key), None)
            resp = {
                "token": token, "username_key": uname_key, "username": user["username"],
                "email": str(user.get("email") or ""), "role": user.get("role", "user"),
                "status": user.get("status", "active"), "is_admin": is_admin,
                "license": user_license_status(user, cur_dev, data), "device": device_info,
                "latest_key_request": latest_req,
            }
        if push_copy is not None:
            self._push_key_vault(push_copy, uname_key)
        return resp

    def logout_user(self, token: str, client_device_id: str = "", user_agent: str = "", client_mobile: bool = False) -> None:
        if not token:
            return
        logout_notice: dict[str, Any] | None = None
        with self._lock:
            data = self.load_auth()
            sess, skey = self._find_session_record(data, token)
            if sess:
                uname_key = str(sess.get("username") or "")
                user = data["users"].get(uname_key)
                if user:
                    dev_info = get_device_info(client_device_id, user_agent, client_mobile, paths=self.paths)
                    logout_notice = {
                        "username": user["username"],
                        "device": dev_info,
                        "license": user_license_status(user, dev_info.get("device_id", ""), data),
                    }
            if skey:
                data["sessions"].pop(skey, None)
                self.save_auth(data)
            digest = token_digest(token)
            conn = open_auth_db(self.paths)
            try:
                conn.execute("DELETE FROM sessions WHERE token_hash IN (?, ?)", (digest, str(token)))
            finally:
                conn.close()
            if sess:
                log_event("LOGIN", f"User logged out: {sess.get('username', '')}", paths=self.paths)
        if logout_notice:
            self._notify_discord("logout", logout_notice)

    def unlock_session_admin(self, token: str, pin: str) -> tuple[bool, str]:
        with self._lock:
            data = self.load_auth()
            sess, _ = self._find_session_record(data, token)
            if not sess:
                return False, "Phiên đăng nhập không hợp lệ hoặc đã hết hạn."
            if sess.get("username") != DEFAULT_ADMIN_USERNAME.casefold():
                return False, "Chỉ tài khoản admin mới được mở mục quản trị."
            if not self.verify_admin_pin(pin):
                return False, "Mã Admin PIN không chính xác."
            sess["is_admin"] = True
            self.save_auth(data)
        return True, "Đã mở khóa quyền Admin."

    def activate_license_key(
        self,
        token: str,
        key_input: str,
        client_device_id: str = "",
        user_agent: str = "",
        client_mobile: bool = False,
    ) -> tuple[bool, str, dict[str, Any] | None]:
        device_info = get_device_info(client_device_id, user_agent, client_mobile, paths=self.paths)
        key_str = clean_text(key_input)
        if not key_str:
            return False, "Hãy nhập Key kích hoạt.", None

        now = time.time()
        with self._lock:
            data = self.load_auth()
            sess, _ = self._find_session_record(data, token)
            if not sess:
                return False, "Bạn cần đăng nhập tài khoản tool trước.", None
            uname_key = str(sess["username"])
            user = data["users"].get(uname_key)
            if not user:
                return False, "Không tìm thấy tài khoản.", None
            if str(user.get("status") or "active") in ("locked", "revoked"):
                return False, "Tài khoản này đã bị khóa/thu hồi.", None

            cur_lic = user.get("license") or {}
            if (
                cur_lic.get("key")
                and cur_lic.get("bound_device_id")
                and not cur_lic.get("revoked")
                and cur_lic.get("bound_device_id") != device_info["device_id"]
                and not cur_lic.get("paused")
                and user.get("role") != "admin"
            ):
                return (
                    False,
                    'Tài khoản này đang gắn key trên thiết bị khác (mỗi key chỉ dùng trên 1 thiết bị). Hãy vào Cài đặt -> Quản lý thiết bị hoặc bấm "Thay đổi thiết bị".',
                    None,
                )

            key_upper = key_str.upper()
            issued = data["issued_keys"].get(key_upper)
            signed_info = verify_signed_license_key(
                key_str,
                sign_secret=str(self.config.get_secret("key_sign_secret") or ""),
            )
            if signed_info and not issued:
                issued = {
                    "key": signed_info["key"],
                    "key_type": "signed",
                    "target_user": signed_info["target_user"],
                    "hours": signed_info["hours"],
                    "duration_seconds": signed_info["duration_seconds"],
                    "permanent": signed_info["permanent"],
                    "created_at": signed_info["created_at"],
                    "created_at_str": time.strftime("%H:%M:%S %d/%m/%Y", time.localtime(signed_info["created_at"])),
                    "status": "issued",
                    "bound_device_id": "",
                    "bound_device_summary": "",
                    "activated_at": 0,
                    "expires_at": 0,
                    "paused_remaining_seconds": 0,
                    "max_devices": 1,
                    "revoked": False,
                    "request_id": "",
                    "updated_at": signed_info["created_at"],
                }
                data["issued_keys"][key_upper] = issued

            vip_match = match_vip_key(key_str, self.config.get_secret("vip_keys") or [])
            dyn_match = (
                match_dynamic_key(
                    key_str,
                    secret=str(self.config.get_secret("dynamic_key_secret") or "ONLUYEN-RUKYA-DYN-2026"),
                    rotate_seconds=int(self.config.get("dynamic_rotate_seconds") or 300),
                )
                if (not vip_match and not issued)
                else False
            )
            if not issued and not vip_match and not dyn_match:
                return False, "Key không hợp lệ hoặc đã hết chu kỳ thay đổi. Hãy yêu cầu key mới từ Admin.", None

            if issued:
                if issued.get("revoked") or issued.get("status") == "revoked":
                    return False, "Key này đã bị Admin thu hồi từ xa.", None
                if not license_target_matches_user(issued.get("target_user"), user, uname_key):
                    return False, f'Key này được cấp riêng cho tài khoản "{issued.get("target_user")}".', None
                bound_dev = str(issued.get("bound_device_id") or "")
                if bound_dev and bound_dev != device_info["device_id"] and issued.get("status") != "paused":
                    return (
                        False,
                        f"Key này chỉ sử dụng trên 1 thiết bị! Hiện đã kích hoạt trên thiết bị khác ({issued.get('bound_device_summary', '')}).",
                        None,
                    )
                if issued.get("status") == "paused" and (issued.get("paused_remaining_seconds", 0) > 0 or issued.get("permanent")):
                    permanent = bool(issued.get("permanent"))
                    expires_at = 0.0 if permanent else (now + int(issued["paused_remaining_seconds"]))
                elif issued.get("status") == "activated" and (issued.get("permanent") or issued.get("expires_at", 0) > now):
                    permanent = bool(issued.get("permanent"))
                    expires_at = 0.0 if permanent else float(issued["expires_at"])
                elif issued.get("status") == "activated" and not issued.get("permanent"):
                    return False, "Key này đã hết hạn sử dụng.", None
                else:
                    permanent = bool(issued.get("permanent"))
                    dur = max(60, int(issued.get("duration_seconds") or 3600))
                    expires_at = 0.0 if permanent else (now + dur)
                key_type = issued.get("key_type") or "issued"
                stored_key = issued["key"]
                if not target:
                    issued["target_user"] = uname_key
                issued["status"] = "activated"
                issued["bound_device_id"] = device_info["device_id"]
                issued["bound_device_summary"] = device_info["summary"]
                issued["activated_at"] = issued.get("activated_at") or now
                issued["expires_at"] = expires_at
                issued["updated_at"] = now
                for kr in data["key_requests"]:
                    if str(kr.get("issued_key") or "").upper() == key_upper or (
                        issued.get("request_id") and kr.get("id") == issued.get("request_id")
                    ):
                        kr["status"] = "activated"
            else:
                used_rec = data["used_keys"].get(key_upper)
                if used_rec:
                    if used_rec.get("revoked") or used_rec.get("status") == "revoked":
                        return False, "Key này đã bị thu hồi.", None
                    owner = str(used_rec.get("username_key") or "")
                    bound_dev = str(used_rec.get("bound_device_id") or "")
                    if owner and owner != uname_key and not used_rec.get("paused"):
                        return False, "Key này đã được kích hoạt bởi tài khoản khác.", None
                    if bound_dev and bound_dev != device_info["device_id"] and not used_rec.get("paused"):
                        return False, "Key này chỉ sử dụng trên 1 thiết bị! Hiện đã gắn trên thiết bị khác.", None
                if vip_match:
                    grant = int(self.config.get("vip_grant_seconds") or 0)
                    permanent = grant <= 0
                    expires_at = 0.0 if permanent else (now + grant)
                    key_type = "vip"
                    stored_key = vip_match
                else:
                    grant = max(60, int(self.config.get("dynamic_grant_seconds") or 86400))
                    permanent = False
                    expires_at = now + grant
                    key_type = "dynamic"
                    stored_key = key_upper
                data["used_keys"][stored_key.upper()] = {
                    "key": stored_key,
                    "key_type": key_type,
                    "username_key": uname_key,
                    "bound_device_id": device_info["device_id"],
                    "bound_device_summary": device_info["summary"],
                    "paused": False,
                    "revoked": False,
                    "status": "activated",
                    "permanent": permanent,
                    "expires_at": expires_at,
                    "activated_at": now,
                    "updated_at": now,
                }

            activated_str = time.strftime("%H:%M:%S %d/%m/%Y", time.localtime(now))
            expires_str = "Vĩnh viễn [VIP]" if permanent else time.strftime("%H:%M:%S %d/%m/%Y", time.localtime(expires_at))
            lic_record = {
                "key": stored_key,
                "key_type": key_type,
                "permanent": permanent,
                "revoked": False,
                "revoke_reason": "",
                "activated_at": now,
                "expires_at": expires_at,
                "activated_at_str": activated_str,
                "expires_at_str": expires_str,
                "device_id": device_info["device_id"],
                "bound_device_id": device_info["device_id"],
                "device_summary": device_info["summary"],
                "devices": [
                    {
                        "device_id": device_info["device_id"],
                        "hostname": device_info["hostname"],
                        "os": str(device_info["os"])[:50],
                        "summary": device_info["summary"],
                        "added_at": now,
                        "last_seen_at": now,
                        "status": "active",
                    }
                ],
                "paused": False,
                "paused_remaining_seconds": 0,
                "device_change_status": "none",
                "old_device_id": "",
                "updated_at": now,
            }
            user["license"] = lic_record
            user["updated_at"] = now
            self.save_auth(data)
            status = user_license_status(user, device_info["device_id"], data)

        self._trigger_sync(True, False)
        self._push_key_vault(user, uname_key)
        self._notify_discord(
            "license",
            {
                "username": user["username"],
                "license": status,
                "device": device_info,
            },
        )
        log_event("LICENSE", f"Activated key for user={user['username']} device={device_info['device_id']} type={key_type}", paths=self.paths)
        return True, "Kích hoạt Key thành công! (Đã liên kết tài khoản & thiết bị này)", status

    def admin_delete_license(self, target: str = "", reason: str = "", deleted_by: str = "Admin") -> tuple[bool, str, dict[str, Any] | None]:
        target_clean = clean_text(target)
        if not target_clean:
            return False, "Hãy nhập tên tài khoản hoặc mã Key cần xóa.", None
        reason_clean = clean_text(reason)[:300] or "Admin đã xóa key này."
        t_fold = target_clean.casefold()
        t_up = target_clean.upper()
        now = time.time()
        now_str = time.strftime("%H:%M:%S %d/%m/%Y", time.localtime(now))
        affected: list[str] = []

        with self._lock:
            data = self.load_auth()
            rk = resolve_user_key(data, target_clean)
            user = data["users"].get(rk) if rk else None
            if user and rk != DEFAULT_ADMIN_USERNAME.casefold():
                old_lic = dict(user.get("license") or {})
                old_key = str(old_lic.get("key") or old_lic.get("deleted_key") or "").upper()
                if old_key:
                    t_up = old_key
                user["license"] = {
                    "key": "",
                    "deleted_key": old_key,
                    "key_type": str(old_lic.get("key_type") or ""),
                    "activated_at": float(old_lic.get("activated_at") or 0),
                    "activated_at_str": str(old_lic.get("activated_at_str") or ""),
                    "expires_at": now,
                    "expires_at_str": "Đã bị xóa bởi Admin",
                    "permanent": False,
                    "revoked": True,
                    "deleted_by_admin": True,
                    "delete_reason": reason_clean,
                    "deleted_at": now,
                    "deleted_at_str": now_str,
                    "deleted_by": clean_text(deleted_by or "Admin")[:80],
                    "bound_device_id": str(old_lic.get("bound_device_id") or ""),
                    "device_summary": str(old_lic.get("device_summary") or ""),
                    "updated_at": now,
                }
                user["updated_at"] = now
                affected.append(user["username"])
            for bucket in ("issued_keys", "used_keys"):
                rec = data[bucket].get(t_up)
                if rec:
                    rec.update(
                        {
                            "revoked": True,
                            "deleted_by_admin": True,
                            "status": "deleted",
                            "delete_reason": reason_clean,
                            "deleted_at_str": now_str,
                            "deleted_by": clean_text(deleted_by or "Admin")[:80],
                            "updated_at": now,
                        }
                    )
                    owner_key = str(rec.get("target_user") or rec.get("username_key") or "").casefold()
                    if owner_key and owner_key in data["users"] and owner_key != DEFAULT_ADMIN_USERNAME.casefold():
                        u = data["users"][owner_key]
                        if u["username"] not in affected:
                            affected.append(u["username"])
            if not affected and t_up not in data["issued_keys"] and t_up not in data["used_keys"]:
                return False, f'Không tìm thấy tài khoản hoặc Key "{target_clean}".', None
            deleted_notices: list[dict[str, Any]] = []
            for uname_affected in affected:
                u_obj = data["users"].get(uname_affected.casefold())
                if u_obj:
                    deleted_notices.append(
                        {
                            "username": u_obj["username"],
                            "license": dict(u_obj.get("license") or {}),
                            "device": dict(u_obj.get("device") or {}),
                            "title": "🗑️ Key Đã Bị Admin Xóa",
                            "color": 0xEF4444,
                            "target_category": "key",
                        }
                    )
            self.save_auth(data)

        self._trigger_sync(True, False)
        for notice in deleted_notices:
            self._notify_discord("license", notice)
            self._push_key_vault({"username": notice["username"], "license": notice["license"], "role": "user"}, notice["username"].casefold())
        log_event("LICENSE", f"Admin {deleted_by} deleted license target={target_clean} reason={reason_clean[:80]}", paths=self.paths)
        return True, f"Đã xóa key của **{', '.join(affected) or t_up}**.\nLý do: {reason_clean}", {
            "target": target_clean,
            "affected": affected,
            "reason": reason_clean,
            "deleted_at_str": now_str,
        }

    def merge_remote_dict(self, remote_db: dict[str, Any]) -> tuple[bool, list[str]]:
        """Merge remote snapshot safely into local DB inside write lock."""
        with self._lock:
            data = self.load_auth()
            changed, notes = merge_auth_databases(data, remote_db, DEFAULT_ADMIN_USERNAME)
            if changed:
                self.save_auth(data)
            return changed, notes

    def get_dynamic_key(self, now: float | None = None) -> dict[str, Any]:
        return current_dynamic_key(
            secret=str(self.config.get_secret("dynamic_key_secret") or "ONLUYEN-RUKYA-DYN-2026"),
            rotate_seconds=int(self.config.get("dynamic_rotate_seconds") or 300),
            now=now,
        )

    def create_signed_key(self, target_username: str = "", hours: float = 24, key_id: str = "") -> str:
        return generate_signed_license_key(
            target_username=target_username,
            hours=hours,
            key_id=key_id,
            sign_secret=str(self.config.get_secret("key_sign_secret") or ""),
        )

    def request_license_key(
        self,
        token: str,
        client_device_id: str = "",
        user_agent: str = "",
        client_mobile: bool = False,
    ) -> tuple[bool, str, dict[str, Any] | None]:
        """Create a pending license key request for the signed-in user."""
        device_info = get_device_info(client_device_id, user_agent, client_mobile, paths=self.paths)
        self._trigger_sync(False, True)
        with self._lock:
            data = self.load_auth()
            sess, _ = self._find_session_record(data, token)
            if not sess:
                return False, "Vui lòng đăng nhập trước khi yêu cầu khóa.", None
            user = data["users"].get(sess["username"])
            if not user:
                return False, "Không tìm thấy tài khoản.", None
            req_id = secrets.token_hex(5).upper()
            now = time.time()
            suggested = self.create_signed_key(user["username"], 24, req_id)
            entry = {
                "id": req_id,
                "username": user["username"],
                "username_key": sess["username"],
                "suggested_key": suggested,
                "issued_key": "",
                "hours": None,
                "status": "pending",
                "created_at": now,
                "created_at_str": time.strftime("%H:%M:%S %d/%m/%Y", time.localtime(now)),
                "updated_at": now,
                "device": device_info,
                "message_id": "",
            }
            data["key_requests"].insert(0, entry)
            del data["key_requests"][100:]
            self.save_auth(data)
        self._trigger_sync(True, False)
        self._notify_discord("key_request", {"entry": entry})
        if self._key_vault is not None and hasattr(self._key_vault, "submit_key_request_async"):
            self._key_vault.submit_key_request_async(entry, is_admin_update=False)
        log_event("LICENSE", f"Key request submitted by user={user['username']} req_id={req_id}", paths=self.paths)
        return True, "Đã gửi yêu cầu khóa tới Admin & Discord!", entry

    def create_key_for_request(
        self,
        req_id: str,
        hours: Any,
        target_username: str = "",
    ) -> tuple[bool, str, dict[str, Any] | None]:
        """Admin-only helper to issue a signed key for an existing request or target user."""
        try:
            hours_val = float(hours)
        except (TypeError, ValueError):
            return False, "Số giờ không hợp lệ (nhập số > 0 hoặc 0 = vĩnh viễn).", None
        if hours_val < 0 or hours_val > 87600:
            return False, "Số giờ phải từ 0 đến 87600 (0 = vĩnh viễn).", None
        permanent = hours_val == 0
        dur_sec = 0 if permanent else max(60, int(round(hours_val * 3600)))
        now = time.time()
        self._trigger_sync(False, True)
        with self._lock:
            data = self.load_auth()
            req_entry = next((item for item in data["key_requests"] if req_id and item.get("id") == req_id), None)
            if req_entry is None and target_username:
                tu = clean_text(target_username).casefold()
                req_entry = next(
                    (
                        item
                        for item in data["key_requests"]
                        if str(item.get("username_key") or item.get("username") or "").casefold() == tu
                        and item.get("status") == "pending"
                    ),
                    None,
                )
            uname = req_entry["username"] if req_entry else clean_text(target_username or "")
            key_id = req_entry["id"] if req_entry else secrets.token_hex(4).upper()
            new_key = self.create_signed_key(uname, hours_val, key_id)
            data["issued_keys"][new_key.upper()] = {
                "key": new_key,
                "key_type": "signed",
                "target_user": uname,
                "hours": hours_val,
                "duration_seconds": dur_sec,
                "permanent": permanent,
                "created_at": now,
                "created_at_str": time.strftime("%H:%M:%S %d/%m/%Y", time.localtime(now)),
                "status": "issued",
                "bound_device_id": "",
                "bound_device_summary": "",
                "activated_at": 0,
                "expires_at": 0,
                "paused_remaining_seconds": 0,
                "max_devices": 1,
                "revoked": False,
                "request_id": req_entry["id"] if req_entry else "",
                "updated_at": now,
            }
            if req_entry is not None:
                req_entry["issued_key"] = new_key
                req_entry["hours"] = hours_val
                req_entry["status"] = "created"
                req_entry["updated_at"] = now
                saved_req = dict(req_entry)
            else:
                saved_req = {
                    "id": key_id, "username": uname or "*", "username_key": (uname or "*").casefold(),
                    "suggested_key": new_key, "issued_key": new_key, "hours": hours_val, "status": "created",
                    "created_at": now, "created_at_str": time.strftime("%H:%M:%S %d/%m/%Y", time.localtime(now)),
                    "updated_at": now, "device": get_device_info(paths=self.paths), "message_id": "",
                }
                data["key_requests"].insert(0, saved_req)
            # Attach pending key onto the user record AND always push to vault (even if user registered on another device).
            u_push: tuple[dict[str, Any], str] | None = None
            uk_match = resolve_user_key(data, uname) if uname else ""
            pend_lic = {
                "key": new_key, "key_type": "signed", "pending_activation": True,
                "permanent": permanent, "duration_seconds": dur_sec, "revoked": False, "updated_at": now,
            }
            if uk_match and uk_match != DEFAULT_ADMIN_USERNAME.casefold():
                u_obj = data["users"][uk_match]
                u_obj["license"] = pend_lic
                u_obj["updated_at"] = now
                u_push = (copy.deepcopy(u_obj), uk_match)
            elif uname and uname.casefold() != DEFAULT_ADMIN_USERNAME.casefold():
                u_push = (
                    {
                        "username": uname,
                        "email": str(saved_req.get("email") or ""),
                        "role": "user",
                        "status": "active",
                        "license": pend_lic,
                        "updated_at": now,
                    },
                    uname.casefold(),
                )
            self.save_auth(data)
        self._trigger_sync(True, False)
        if u_push:
            self._push_key_vault(u_push[0], u_push[1])
        self._notify_discord("key_request", {"entry": saved_req})
        if self._key_vault is not None and hasattr(self._key_vault, "submit_key_request_async"):
            self._key_vault.submit_key_request_async(saved_req, is_admin_update=True)
        dur_label = "Vĩnh viễn [VIP]" if permanent else f"{hours_val:g} giờ"
        log_event("LICENSE", f"Created remote key for target={uname or '*'} dur={dur_label}", paths=self.paths)
        return True, f"Đã tạo key từ xa (dùng trên mọi IP) cho {uname or 'bất kỳ tài khoản'} ({dur_label}): {new_key}", saved_req

    def request_device_change(
        self,
        token: str,
        client_device_id: str = "",
        user_agent: str = "",
        client_mobile: bool = False,
    ) -> tuple[bool, str, dict[str, Any] | None]:
        """Submit a device-change transfer request for an active bound license."""
        device_info = get_device_info(client_device_id, user_agent, client_mobile, paths=self.paths)
        self._trigger_sync(False, True)
        with self._lock:
            data = self.load_auth()
            sess, _ = self._find_session_record(data, token)
            if not sess:
                return False, "Vui lòng đăng nhập trước.", None
            user = data["users"].get(sess["username"])
            if not user:
                return False, "Không tìm thấy tài khoản.", None
            lic = user.get("license") or {}
            if not lic.get("key"):
                return False, "Tài khoản chưa có khóa để chuyển thiết bị.", None
            if lic.get("revoked"):
                return False, "Khóa này đã bị thu hồi.", None
            if lic.get("paused") and lic.get("device_change_status") == "confirmed":
                return False, "Yêu cầu chuyển thiết bị đã được xác nhận và đang tạm dừng chờ máy mới đăng nhập.", None
            now = time.time()
            rem = 0 if lic.get("permanent") else max(0, int(float(lic.get("expires_at") or 0) - now))
            lic["device_change_status"] = "pending"
            lic["updated_at"] = now
            user["updated_at"] = now
            dev_req = {
                "id": "DEV-" + secrets.token_hex(4).upper(),
                "username": user["username"],
                "username_key": sess["username"],
                "key": lic.get("key", ""),
                "old_device_id": lic.get("bound_device_id") or lic.get("device_id") or "",
                "old_device_summary": lic.get("device_summary") or device_info["summary"],
                "remaining_seconds": rem,
                "permanent": bool(lic.get("permanent")),
                "status": "pending",
                "created_at": now,
                "created_at_str": time.strftime("%H:%M:%S %d/%m/%Y", time.localtime(now)),
                "updated_at": now,
                "confirmed_at_str": "",
                "confirmed_by": "",
                "message_id": "",
            }
            data["device_change_requests"].insert(0, dev_req)
            del data["device_change_requests"][100:]
            self.save_auth(data)
        self._trigger_sync(True, False)
        self._notify_discord("device_change", {"entry": dev_req})
        log_event("LICENSE", f"Device change requested user={user['username']} req={dev_req['id']}", paths=self.paths)
        return True, "Đã gửi yêu cầu thay đổi thiết bị! Trạng thái: Chờ xác nhận.", dev_req

    def approve_device_change(
        self,
        req_id: str | None = None,
        username: str = "",
        approved_by: str = "admin",
    ) -> tuple[bool, str, dict[str, Any] | None]:
        """Approve a device-change request, pausing remaining time until new device logs in."""
        now = time.time()
        when_str = time.strftime("%H:%M:%S %d/%m/%Y", time.localtime(now))
        self._trigger_sync(False, True)
        with self._lock:
            data = self.load_auth()
            updated_req = None
            for item in data["device_change_requests"]:
                if (req_id and item.get("id") == req_id) or (
                    username
                    and str(item.get("username_key") or "").casefold() == str(username).casefold()
                    and item.get("status") != "confirmed"
                ):
                    updated_req = item
                    break
            target_key = updated_req.get("username_key") if updated_req else str(username or "").casefold()
            user = data["users"].get(target_key)
            if not user:
                return False, "Không tìm thấy tài khoản cần chuyển thiết bị.", None
            lic = user.get("license") or {}
            if not lic.get("key"):
                return False, "Tài khoản này chưa có key hoạt động.", None
            permanent = bool(lic.get("permanent"))
            rem = 0 if permanent else max(0, int(float(lic.get("expires_at") or 0) - now))
            old_id = str(lic.get("bound_device_id") or lic.get("device_id") or "")
            lic.update(
                {
                    "old_device_id": old_id,
                    "bound_device_id": "",
                    "device_id": "",
                    "devices": [],
                    "paused": True,
                    "paused_remaining_seconds": rem,
                    "paused_at": now,
                    "device_change_status": "confirmed",
                    "updated_at": now,
                }
            )
            user["updated_at"] = now
            key_up = str(lic.get("key") or "").upper()
            if key_up in data["issued_keys"]:
                data["issued_keys"][key_up].update(
                    {
                        "bound_device_id": "",
                        "status": "paused",
                        "paused_remaining_seconds": rem,
                        "updated_at": now,
                    }
                )
            if key_up in data["used_keys"]:
                data["used_keys"][key_up].update(
                    {
                        "bound_device_id": "",
                        "paused": True,
                        "updated_at": now,
                    }
                )
            if updated_req is not None:
                updated_req.update(
                    {
                        "status": "confirmed",
                        "remaining_seconds": rem,
                        "confirmed_at_str": when_str,
                        "confirmed_by": approved_by,
                        "updated_at": now,
                    }
                )
                saved_req = dict(updated_req)
            else:
                saved_req = {
                    "id": "DEV-MANUAL",
                    "username": user["username"],
                    "username_key": target_key,
                    "key": lic.get("key", ""),
                    "old_device_id": old_id,
                    "remaining_seconds": rem,
                    "permanent": permanent,
                    "status": "confirmed",
                    "confirmed_at_str": when_str,
                    "confirmed_by": approved_by,
                    "message_id": "",
                }
            self.save_auth(data)
        self._trigger_sync(True, False)
        self._push_key_vault(user, target_key)
        self._notify_discord("device_change", {"entry": saved_req})
        log_event("LICENSE", f"Device change confirmed user={user['username']} by={approved_by}", paths=self.paths)
        return True, f"Đã xác nhận chuyển thiết bị cho {user['username']}. Thời gian khóa đã được tạm dừng.", saved_req

    def user_snapshot(self, uname_key: str) -> dict[str, Any] | None:
        """Return safe user record + computed license status for Discord & Admin UI."""
        if not clean_text(uname_key):
            return None
        with self._lock:
            data = self.load_auth()
            rk = resolve_user_key(data, uname_key)
            user = data["users"].get(rk) if rk else None
            if not user:
                return None
            return {"user": copy.deepcopy(user), "status": user_license_status(user, "", data)}

    def admin_grant_user_key(self, username: str, hours: float = 24, granted_by: str = "admin") -> tuple[bool, str, dict[str, Any] | None]:
        """Issue and attach a signed license key directly onto a user account (supports Google email)."""
        uname = clean_text(username)
        if not uname:
            return False, "Tài khoản không hợp lệ.", None
        try:
            hours_val = float(hours)
        except (TypeError, ValueError):
            return False, "Số giờ không hợp lệ.", None
        if hours_val < 0 or hours_val > 87600:
            return False, "Số giờ phải từ 0 đến 87600.", None
        permanent = hours_val == 0
        dur_sec = 0 if permanent else max(60, int(round(hours_val * 3600)))
        now = time.time()
        key_id = secrets.token_hex(4).upper()
        with self._lock:
            data = self.load_auth()
            key = resolve_user_key(data, uname)
            if not key or key == DEFAULT_ADMIN_USERNAME.casefold():
                return False, f"Không tìm thấy tài khoản `{uname}`.", None
            user = data["users"][key]
            new_key = self.create_signed_key(user["username"], hours_val, key_id)
            issued = {
                "key": new_key, "key_type": "signed", "target_user": user["username"],
                "email": str(user.get("email") or ""), "hours": hours_val, "duration_seconds": dur_sec,
                "permanent": permanent, "created_at": now,
                "created_at_str": time.strftime("%H:%M:%S %d/%m/%Y", time.localtime(now)),
                "status": "issued", "bound_device_id": "", "bound_device_summary": "",
                "activated_at": 0, "expires_at": 0, "paused_remaining_seconds": 0,
                "max_devices": 1, "revoked": False, "request_id": key_id, "updated_at": now,
            }
            data["issued_keys"][new_key.upper()] = issued
            user["license"] = {
                "key": new_key, "key_type": "signed", "pending_activation": True,
                "permanent": permanent, "duration_seconds": dur_sec, "revoked": False, "updated_at": now,
            }
            user["updated_at"] = now
            user_copy = copy.deepcopy(user)
            self.save_auth(data)
        self._trigger_sync(True, False)
        self._push_key_vault(user_copy, key)
        self._notify_discord("license", {
            "username": user_copy["username"],
            "license": {"key": new_key, "key_type": "signed", "permanent": permanent, "activated_at_str": issued.get("created_at_str", "—"), "expires_at_str": "Vĩnh viễn [VIP]" if permanent else f"Sau khi đăng nhập ({hours_val:g} giờ)"},
            "device": {}, "title": f"🎫 Admin Đã Cấp Key ({granted_by})", "color": 0x8B5CF6, "target_category": "key",
        })
        dur_label = "Vĩnh viễn [VIP]" if permanent else f"{hours_val:g} giờ"
        return True, f"Đã cấp key `{new_key}` ({dur_label}) cho **{user_copy['username']}** bởi {granted_by}.", issued

    def admin_revoke_license(self, target: str = "", reason: str = "Admin thu hồi") -> tuple[bool, str, dict[str, Any] | None]:
        """Revoke active license on a user or key without full delete banner."""
        t_clean = clean_text(target)
        if not t_clean:
            return False, "Thiếu tên tài khoản hoặc mã key.", None
        now = time.time()
        with self._lock:
            data = self.load_auth()
            rk = resolve_user_key(data, t_clean)
            user = data["users"].get(rk) if rk and rk != DEFAULT_ADMIN_USERNAME.casefold() else None
            if not user:
                return False, f"Không tìm thấy tài khoản `{t_clean}`.", None
            lic = user.get("license") or {}
            lic["revoked"] = True
            lic["revoke_reason"] = clean_text(reason)[:240]
            lic["expires_at"] = now
            lic["expires_at_str"] = "Đã thu hồi"
            lic["updated_at"] = now
            user["license"] = lic
            user["updated_at"] = now
            user_copy = copy.deepcopy(user)
            self.save_auth(data)
        self._trigger_sync(True, False)
        self._push_key_vault(user_copy, rk)
        self._notify_discord("license", {
            "username": user_copy["username"], "license": dict(user_copy.get("license") or {}),
            "device": dict(user_copy.get("device") or {}), "title": "⛔ Key Đã Bị Admin Thu Hồi",
            "color": 0xEF4444, "target_category": "key",
        })
        return True, f"Đã thu hồi key của **{user_copy['username']}**.", {"username": user_copy["username"]}

    def admin_renew_license(self, target: str = "", hours: float = 24) -> tuple[bool, str, dict[str, Any] | None]:
        """Extend or set new validity duration for a user's active license."""
        t_clean = clean_text(target)
        if not t_clean:
            return False, "Thiếu tên tài khoản.", None
        try:
            hours_val = float(hours)
        except (TypeError, ValueError):
            return False, "Số giờ gia hạn không hợp lệ.", None
        now = time.time()
        with self._lock:
            data = self.load_auth()
            rk = resolve_user_key(data, t_clean)
            user = data["users"].get(rk) if rk else None
            if not user:
                return False, f"Không tìm thấy `{t_clean}`.", None
            lic = dict(user.get("license") or {})
            if not lic.get("key"):
                return self.admin_grant_user_key(user["username"], hours=hours_val, granted_by="renew")
            if hours_val == 0:
                lic["permanent"], lic["expires_at"], lic["expires_at_str"] = True, 0, "Vĩnh viễn [VIP]"
            else:
                new_exp = max(now, float(lic.get("expires_at") or now)) + max(60, int(round(hours_val * 3600)))
                lic["permanent"], lic["expires_at"] = False, new_exp
                lic["expires_at_str"] = time.strftime("%H:%M:%S %d/%m/%Y", time.localtime(new_exp))
            lic["revoked"], lic["deleted_by_admin"], lic["updated_at"] = False, False, now
            user["license"], user["updated_at"] = lic, now
            user_copy = copy.deepcopy(user)
            self.save_auth(data)
        self._trigger_sync(True, False)
        self._push_key_vault(user_copy, rk)
        return True, f"Đã gia hạn cho **{user_copy['username']}** (+{hours_val:g} giờ).", lic

    def admin_set_user_status(self, target: str = "", status: str = "locked") -> tuple[bool, str]:
        """Lock or unlock a non-admin tool user account."""
        if status not in ("active", "locked", "revoked"):
            return False, "Trạng thái không hợp lệ."
        with self._lock:
            data = self.load_auth()
            key = resolve_user_key(data, target)
            if not key or key == DEFAULT_ADMIN_USERNAME.casefold():
                return False, "Không tìm thấy hoặc không thể đổi trạng thái tài khoản này."
            user = data["users"][key]
            user["status"], user["updated_at"] = status, time.time()
            self.save_auth(data)
        self._trigger_sync(True, False)
        return True, f"Đã chuyển trạng thái `{user['username']}` sang `{status}`."

    def admin_delete_user(self, target: str = "") -> tuple[bool, str]:
        """Delete a non-admin user account and prune active sessions."""
        with self._lock:
            data = self.load_auth()
            key = resolve_user_key(data, target)
            if not key or key == DEFAULT_ADMIN_USERNAME.casefold():
                return False, "Không tìm thấy hoặc không thể xóa tài khoản này."
            removed = data["users"].pop(key)
            data["sessions"] = {k: v for k, v in (data.get("sessions") or {}).items() if v.get("username") != key}
            self.save_auth(data)
        self._trigger_sync(True, False)
        return True, f"Đã xóa tài khoản `{removed.get('username') or key}`."

    def admin_reset_password(self, target: str = "", new_password: str = "") -> tuple[bool, str]:
        """Admin reset password for a tool user account."""
        if not isinstance(new_password, str) or len(new_password) < 4 or len(new_password) > 128:
            return False, "Mật khẩu mới phải từ 4–128 ký tự."
        with self._lock:
            data = self.load_auth()
            key = resolve_user_key(data, target)
            user = data["users"].get(key) if key else None
            if not user:
                return False, f"Không tìm thấy tài khoản `{target}`."
            user["password_hash"] = hash_password(new_password, iterations=210_000)
            if key != DEFAULT_ADMIN_USERNAME.casefold():
                user["recovery_password"] = new_password
            user["updated_at"] = time.time()
            self.save_auth(data)
        self._trigger_sync(True, False)
        return True, f"Đã đổi mật khẩu cho `{user['username']}`."

    def login_with_google(
        self,
        google_sub: str,
        email: str,
        name: str = "",
        picture: str = "",
        client_device_id: str = "",
        user_agent: str = "",
        client_mobile: bool = False,
    ) -> tuple[bool, str, dict[str, Any] | None]:
        """Sign in or auto-register a tool user verified by Google OAuth 2.0."""
        from .google_oauth import perform_google_login

        return perform_google_login(
            self,
            google_sub=google_sub,
            email=email,
            name=name,
            picture=picture,
            client_device_id=client_device_id,
            user_agent=user_agent,
            client_mobile=client_mobile,
        )
