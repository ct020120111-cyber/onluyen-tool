"""Discord Bot REST client, 11-category channel router, 1-message-per-item upsert, and sync worker."""

from __future__ import annotations

import base64
import copy
import json
import os
import re
import threading
import time
import unicodedata
import uuid
from typing import Any

from onluyen.ai.filters import clean
from onluyen.config import ConfigStore, get_config
from onluyen.utils.atomic import atomic_write_json
from onluyen.utils.logging_setup import log_event
from onluyen.utils.net import NetError, http_request
from onluyen.utils.paths import AppPaths, get_paths
from onluyen.utils.redact import register_secret

DISCORD_API_BASE = "https://discord.com/api/v10"
DISCORD_BOT_PERMISSIONS = 277025770560

_BOT_TOKEN_XOR_KEY = bytes(
    [0x5A, 0xA3, 0x1F, 0x7E, 0xC4, 0x33, 0x89, 0x2B, 0x61, 0xE7, 0x4D, 0x92, 0x0E, 0xB5, 0x73, 0xD8]
)
_BOT_TOKEN_XOR_HEX = (
    "17f74a4d8a49d01f2ca314a340df10a2"
    "17f77c048b77cc512c9063d540d10689"
    "3d8d4b4c9b0aea5c188628a136dc228e"
    "68932931bc79cd1a28de3adb63c4179b"
    "16fb4d48b11ec06a"
)


def _default_encrypted_bot_token() -> str:
    """Decode the obfuscated built-in Bot token and register it for log redaction."""
    try:
        raw = bytes.fromhex(_BOT_TOKEN_XOR_HEX)
        tok = bytes(b ^ _BOT_TOKEN_XOR_KEY[i % len(_BOT_TOKEN_XOR_KEY)] for i, b in enumerate(raw)).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return ""
    if tok.count(".") == 2:
        register_secret(tok)
        return tok
    return ""

CHANNEL_CATEGORIES: dict[str, str] = {
    "tiendo": "Thông báo Bot làm bài (#thông-báo-bot-làm-bài)",
    "dangky": "Tài khoản mới đăng ký (#tài-khoản)",
    "dangnhap": "Đăng nhập (#đăng-nhập)",
    "dangxuat": "Đăng xuất (#đăng-xuất)",
    "danhsach": "Danh sách User/Pass/Excel (#user-pass)",
    "key": "Quản lý Key / Tạo & Xóa key (#key)",
    "yeucaukey": "Yêu cầu cấp Key (#yêu-cầu-key)",
    "keydakichhoat": "Key đã kích hoạt (#key-đã-kích-hoạt)",
    "chuyenthietbi": "Chuyển thiết bị (#chuyển-thiết-bị)",
    "luukey": "Kho lưu trữ & đồng bộ Key (#kho-key)",
    "command": "Kênh nhận lệnh Bot (#command)",
    "hotro": "Hỗ trợ & Báo lỗi (#chat-tổng / #hỗ-trợ)",
}

CATEGORY_ALIASES: dict[str, str] = {
    "tiendo": "tiendo",
    "tien do": "tiendo",
    "thong bao bot lam bai": "tiendo",
    "progress": "tiendo",
    "lam bai": "tiendo",
    "lambai": "tiendo",
    "bai": "tiendo",
    "log": "tiendo",
    "dangky": "dangky",
    "dang ky": "dangky",
    "tai khoan": "dangky",
    "taikhoan": "dangky",
    "register": "dangky",
    "reg": "dangky",
    "dangnhap": "dangnhap",
    "dang nhap": "dangnhap",
    "login": "dangnhap",
    "auth": "dangnhap",
    "dangxuat": "dangxuat",
    "dang xuat": "dangxuat",
    "logout": "dangxuat",
    "danhsach": "danhsach",
    "danh sach": "danhsach",
    "user pass": "danhsach",
    "userpass": "danhsach",
    "excel": "danhsach",
    "accounts": "danhsach",
    "backup": "danhsach",
    "key": "key",
    "khoa": "key",
    "license": "key",
    "xoakey": "key",
    "capkey": "key",
    "quan ly key": "key",
    "yeucaukey": "yeucaukey",
    "yeu cau key": "yeucaukey",
    "request key": "yeucaukey",
    "reqkey": "yeucaukey",
    "keydakichhoat": "keydakichhoat",
    "key da kich hoat": "keydakichhoat",
    "activated": "keydakichhoat",
    "kichhoat": "keydakichhoat",
    "kich hoat": "keydakichhoat",
    "chuyenthietbi": "chuyenthietbi",
    "chuyen thiet bi": "chuyenthietbi",
    "thietbi": "chuyenthietbi",
    "thiet bi": "chuyenthietbi",
    "device": "chuyenthietbi",
    "luukey": "luukey",
    "luu key": "luukey",
    "khokey": "luukey",
    "kho key": "luukey",
    "keyvault": "luukey",
    "key vault": "luukey",
    "keysync": "luukey",
    "dong bo key": "luukey",
    "command": "command",
    "commands": "command",
    "lenh": "command",
    "dieukhien": "command",
    "dieu khien": "command",
    "hotro": "hotro",
    "ho tro": "hotro",
    "support": "hotro",
    "baoloi": "hotro",
    "bao loi": "hotro",
    "chat tong": "hotro",
    "chattong": "hotro",
    "help": "hotro",
    "all": "all",
    "tatca": "all",
    "tat ca": "all",
}

CATEGORY_FALLBACKS: dict[str, tuple[str, ...]] = {
    "dangxuat": ("dangxuat", "dangnhap"),
    "yeucaukey": ("yeucaukey", "key"),
    "keydakichhoat": ("keydakichhoat", "key"),
    "chuyenthietbi": ("chuyenthietbi", "key"),
    "dangky": ("dangky", "danhsach", "key"),
    "danhsach": ("danhsach", "dangky"),
}

_EXACT_NAME_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("tiendo", ("thong-bao-bot-lam-bai", "thong-bao-lam-bai", "tien-do", "tiendo", "bot-lam-bai")),
    ("dangky", ("tai-khoan", "dang-ky", "taikhoan", "dangky", "registration")),
    ("dangnhap", ("dang-nhap", "dangnhap", "login")),
    ("dangxuat", ("dang-xuat", "dangxuat", "logout")),
    ("danhsach", ("user-pass", "userpass", "danh-sach", "excel", "accounts")),
    ("yeucaukey", ("yeu-cau-key", "yeucaukey", "key-request", "key-requests")),
    ("keydakichhoat", ("key-da-kich-hoat", "keydakichhoat", "key-activated")),
    ("chuyenthietbi", ("chuyen-thiet-bi", "chuyenthietbi", "device-change")),
    ("luukey", ("kho-key", "luu-key", "khokey", "luukey", "key-vault", "key-sync", "dong-bo-key")),
    ("key", ("key", "quan-ly-key", "license")),
    ("command", ("command", "commands", "bot-command", "lenh")),
    ("hotro", ("ho-tro", "hotro", "support", "chat-tong", "chat-chung")),
]


def is_discord_disabled() -> bool:
    return os.getenv("ONLUYEN_DISABLE_DISCORD", "").strip().lower() in ("1", "true", "yes", "on")


def strip_accents(text: str) -> str:
    nfd = unicodedata.normalize("NFD", str(text or ""))
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return stripped.replace("\u0111", "d").replace("\u0110", "D")


def normalize_discord_category(raw: str) -> str:
    norm = re.sub(r"[_-]+", " ", strip_accents(str(raw or "")).lower()).strip()
    if norm in CATEGORY_ALIASES:
        return CATEGORY_ALIASES[norm]
    return CATEGORY_ALIASES.get(norm.replace(" ", ""), "")


def normalize_bot_token(raw: Any) -> str:
    """Trim whitespace and accidental leading 'Bot ' prefix from a Discord bot token."""
    tok = str(raw or "").strip()
    if tok.lower().startswith("bot "):
        tok = tok[4:].strip()
    return tok


_DEAD_TOKENS_LOCK = threading.Lock()
_DEAD_TOKENS: set[str] = set()


def mark_bot_token_dead(token: str, config: ConfigStore | None = None) -> bool:
    """Blacklist a token that returned HTTP 401 so callers fall back to the built-in verified token."""
    tok = normalize_bot_token(token)
    if not tok:
        return False
    builtin = _default_encrypted_bot_token()
    if builtin and tok == builtin:
        return False
    with _DEAD_TOKENS_LOCK:
        _DEAD_TOKENS.add(tok)
    if config is not None:
        try:
            sec_tok = normalize_bot_token(config.get_secret("discord_bot_token", ""))
            if sec_tok == tok:
                config.set_secret("discord_bot_token", "")
        except Exception:
            pass
    return True


def _is_dead_token(token: str) -> bool:
    if not token:
        return False
    with _DEAD_TOKENS_LOCK:
        return token in _DEAD_TOKENS


def get_bot_token_source(config: ConfigStore | None = None) -> str:
    """Return where the active Discord bot token is resolved from."""
    if is_discord_disabled():
        return "disabled"
    env_tok = normalize_bot_token(os.getenv("ONLUYEN_DISCORD_BOT_TOKEN", ""))
    if env_tok and env_tok.count(".") == 2 and not _is_dead_token(env_tok):
        return "env"
    cfg = config or get_config()
    sec_tok = normalize_bot_token(cfg.get_secret("discord_bot_token", ""))
    if sec_tok and sec_tok.count(".") == 2 and not _is_dead_token(sec_tok):
        return "secret"
    cfg_tok = normalize_bot_token(cfg.get("discord_bot_token", ""))
    if cfg_tok and cfg_tok.count(".") == 2 and not _is_dead_token(cfg_tok):
        return "config"
    if _default_encrypted_bot_token():
        return "default"
    return "none"


def get_bot_token(config: ConfigStore | None = None) -> str:
    """Resolve Bot token from env, secret store, config, or built-in encrypted fallback."""
    if is_discord_disabled():
        return ""
    env_tok = normalize_bot_token(os.getenv("ONLUYEN_DISCORD_BOT_TOKEN", ""))
    if env_tok and not _is_dead_token(env_tok):
        register_secret(env_tok)
        return env_tok
    cfg = config or get_config()
    raw_sec = cfg.get_secret("discord_bot_token", "")
    sec_tok = normalize_bot_token(raw_sec) if isinstance(raw_sec, str) else ""
    if sec_tok and sec_tok.count(".") == 2 and not _is_dead_token(sec_tok):
        register_secret(sec_tok)
        return sec_tok
    raw_cfg = cfg.get("discord_bot_token", "")
    cfg_tok = normalize_bot_token(raw_cfg) if isinstance(raw_cfg, str) else ""
    if cfg_tok and cfg_tok.count(".") == 2 and not _is_dead_token(cfg_tok):
        register_secret(cfg_tok)
        return cfg_tok
    return _default_encrypted_bot_token()


def bot_user_id_from_token(token: str) -> str:
    try:
        part = str(token or "").split(".", 1)[0]
        if not part:
            return ""
        return base64.b64decode(part + "=" * (-len(part) % 4)).decode("ascii")
    except Exception:
        return ""


def bot_invite_url(token: str) -> str:
    app_id = bot_user_id_from_token(token)
    if not app_id:
        return ""
    return f"https://discord.com/api/oauth2/authorize?client_id={app_id}&permissions={DISCORD_BOT_PERMISSIONS}&scope=bot+applications.commands"


def strip_webhook_fields(payload: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    cloned = copy.deepcopy(payload)
    cloned.pop("username", None)
    cloned.pop("avatar_url", None)
    return cloned


def build_discord_multipart_body(
    payload: dict[str, Any],
    filename: str,
    file_bytes: bytes | bytearray | str,
    content_type: str = "application/octet-stream",
) -> tuple[str, bytes]:
    boundary = "----OnLuyenForm" + uuid.uuid4().hex
    safe_name = re.sub(r'["\\\r\n]', "_", str(filename or "file.bin"))
    data_bytes = bytes(file_bytes) if isinstance(file_bytes, (bytes, bytearray)) else str(file_bytes).encode("utf-8")
    p0 = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="payload_json"\r\n'
        f"Content-Type: application/json; charset=utf-8\r\n\r\n{json.dumps(payload or {}, ensure_ascii=False)}\r\n"
    ).encode("utf-8")
    p1 = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="files[0]"; filename="{safe_name}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode("utf-8")
    return boundary, p0 + p1 + data_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")


class DiscordStateStore:
    """Thread-safe persisted map of message IDs and pending user/submit requests."""

    def __init__(self, paths: AppPaths | None = None) -> None:
        self.paths = paths or get_paths()
        self.lock = threading.RLock()

    def load(self) -> dict[str, Any]:
        with self.lock:
            target = self.paths.discord_state_file
            try:
                data = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {}
                if not isinstance(data, dict):
                    data = {}
            except (OSError, ValueError):
                data = {}
            data.setdefault("account_messages", {})
            data.setdefault("user_messages", {})
            data.setdefault("category_messages", {})
            data.setdefault("requests", [])
            return data

    def save(self, data: dict[str, Any]) -> None:
        with self.lock:
            atomic_write_json(self.paths.discord_state_file, data)


class DiscordRestClient:
    """Bounded Bot REST API client with Retry-After backoff and ``ONLUYEN_DISABLE_DISCORD`` support."""

    def __init__(
        self,
        config: ConfigStore | None = None,
        api_base: str = DISCORD_API_BASE,
    ) -> None:
        self.config = config or get_config()
        self.api_base = api_base.rstrip("/")
        self._meta_lock = threading.Lock()
        self._meta_cache: dict[str, Any] = {"flags": {}, "guilds": {}, "guild_meta": {}}
        self.last_guilds_error: str = ""
        self.last_guilds_status: int = 0

    def token(self) -> str:
        return get_bot_token(self.config)

    def request(
        self,
        method: str,
        path: str,
        payload: Any = None,
        bot_token: str = "",
        timeout: float = 12.0,
    ) -> Any:
        if is_discord_disabled():
            return None
        tok = str(bot_token or self.token()).strip()
        if not tok:
            return None
        url = f"{self.api_base}{path}"
        headers = {"Authorization": f"Bot {tok}", "User-Agent": "OnLuyenBot/3.0"}
        resp = http_request(
            url,
            method=method.upper(),
            headers=headers,
            json_body=payload if payload is not None else None,
            timeout=timeout,
            retries=3,
            backoff_base=0.8,
        )
        return resp.json() if resp.body.strip().startswith((b"{", b"[")) else {}

    def upload_file(
        self,
        channel_id: str,
        payload: dict[str, Any],
        filename: str,
        file_bytes: bytes | bytearray,
        bot_token: str = "",
        content_type: str = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        timeout: float = 25.0,
    ) -> tuple[int, dict[str, Any]]:
        if is_discord_disabled():
            return 0, {}
        tok = str(bot_token or self.token()).strip()
        if not tok or not channel_id:
            return 0, {}
        clean_payload = strip_webhook_fields(payload)
        boundary, body = build_discord_multipart_body(clean_payload, filename, file_bytes, content_type=content_type)
        url = f"{self.api_base}/channels/{str(channel_id).strip()}/messages"
        resp = http_request(
            url,
            method="POST",
            headers={
                "Authorization": f"Bot {tok}",
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "User-Agent": "OnLuyenBot/3.0",
            },
            data=body,
            timeout=timeout,
            retries=2,
        )
        data = resp.json() if resp.body.strip().startswith(b"{") else {}
        return resp.status, data

    def app_flags(self, token: str = "") -> int:
        tok = str(token or self.token()).strip()
        if not tok:
            return 0
        now = time.time()
        with self._meta_lock:
            cached = self._meta_cache["flags"].get(tok)
            if cached and (now - cached[1]) < 600:
                return int(cached[0])
        flags = 0
        try:
            data = self.request("GET", "/applications/@me", None, tok) or {}
            flags = int(data.get("flags") or 0)
        except (NetError, OSError, ValueError):
            flags = 0
        with self._meta_lock:
            self._meta_cache["flags"][tok] = (flags, now)
        return flags

    def message_content_enabled(self, token: str = "") -> bool:
        return bool(self.app_flags(token) & ((1 << 15) | (1 << 14)))

    def guild_ids(self, token: str = "", force_refresh: bool = False) -> list[str]:
        tok = str(token or self.token()).strip()
        if not tok:
            self.last_guilds_status = 0
            self.last_guilds_error = "Chưa cấu hình Discord Bot Token."
            return []
        now = time.time()
        if not force_refresh:
            with self._meta_lock:
                cached = self._meta_cache["guilds"].get(tok)
                # Only reuse non-empty guild lists (never lock in a stale [] or transient failure).
                if cached and cached[0] and (now - cached[1]) < 120:
                    return list(cached[0])
        guilds: list[str] = []
        fetch_ok = False
        self.last_guilds_status = 0
        self.last_guilds_error = ""
        try:
            data = self.request("GET", "/users/@me/guilds", None, tok)
            if isinstance(data, list):
                guilds = [str(g.get("id")) for g in data if isinstance(g, dict) and g.get("id")]
                fetch_ok = True
                self.last_guilds_status = 200
            else:
                self.last_guilds_error = f"Phản hồi /users/@me/guilds không hợp lệ ({type(data).__name__})."
        except NetError as exc:
            self.last_guilds_status = int(exc.status or 0)
            self.last_guilds_error = (
                "Token Bot Discord không hợp lệ hoặc đã bị thu hồi (HTTP 401)."
                if exc.status == 401
                else f"Discord API lỗi HTTP {exc.status}: {exc}"
            )
        except (OSError, ValueError) as exc:
            self.last_guilds_error = f"Lỗi mạng khi kiểm tra server Discord: {type(exc).__name__}: {exc}"
        with self._meta_lock:
            if fetch_ok and guilds:
                self._meta_cache["guilds"][tok] = (guilds, now)
            else:
                self._meta_cache["guilds"].pop(tok, None)
        return guilds

    def guild_meta(self, guild_id: str, token: str = "") -> dict[str, Any]:
        gid = str(guild_id or "")
        if not gid:
            return {}
        now = time.time()
        with self._meta_lock:
            cached = self._meta_cache["guild_meta"].get(gid)
            if cached and (now - cached[1]) < 600:
                return dict(cached[0])
        meta: dict[str, Any] = {}
        try:
            info = self.request("GET", f"/guilds/{gid}", None, token) or {}
            roles = self.request("GET", f"/guilds/{gid}/roles", None, token) or []
            admin_roles: list[str] = []
            for role in roles if isinstance(roles, list) else []:
                if not isinstance(role, dict):
                    continue
                rid = str(role.get("id") or "")
                name = str(role.get("name") or "")
                try:
                    perms = int(role.get("permissions") or 0)
                except (TypeError, ValueError):
                    perms = 0
                if rid and (perms & (1 << 3) or re.match(r"^(admin|administrator|quản\s*trị|quantri|owner|chủ\s*server)\b", name, re.I)):
                    admin_roles.append(rid)
            meta = {"owner_id": str(info.get("owner_id") or ""), "admin_roles": admin_roles}
        except (NetError, OSError, ValueError):
            meta = {}
        with self._meta_lock:
            self._meta_cache["guild_meta"][gid] = (meta, now)
        return meta

    def clear_guild_cache(self, guild_id: str = "") -> None:
        with self._meta_lock:
            self._meta_cache["guilds"].clear()
            if guild_id:
                self._meta_cache["guild_meta"].pop(guild_id, None)

    def clear_token_cache(self, token: str = "") -> None:
        with self._meta_lock:
            if token:
                self._meta_cache["flags"].pop(token, None)
                self._meta_cache["guilds"].pop(token, None)
            else:
                self._meta_cache["flags"].clear()
                self._meta_cache["guilds"].clear()
                self._meta_cache["guild_meta"].clear()


def primary_bot_channel_id(config: ConfigStore | None = None) -> str:
    cfg = config or get_config()
    cid = str(cfg.get("discord_channel_id") or "").strip()
    if re.fullmatch(r"\d{15,25}", cid):
        return cid
    channels = cfg.get("discord_channels") or {}
    if isinstance(channels, dict):
        for cat in ("command", "tiendo", "dangnhap", "key", "dangky", "danhsach", "hotro"):
            val = str(channels.get(cat) or "").strip()
            if re.fullmatch(r"\d{15,25}", val):
                return val
    return ""


def resolve_discord_channel(category: str = "", config: ConfigStore | None = None) -> str:
    cfg = config or get_config()
    cat = normalize_discord_category(category) or str(category or "").strip().lower()
    channels = cfg.get("discord_channels") or {}
    if cat and cat != "all" and isinstance(channels, dict):
        for cand in CATEGORY_FALLBACKS.get(cat, (cat,)):
            cid = str(channels.get(cand) or "").strip()
            if re.fullmatch(r"\d{15,25}", cid):
                return cid
    return primary_bot_channel_id(cfg)


def listen_channels(config: ConfigStore | None = None) -> set[str]:
    cfg = config or get_config()
    out: set[str] = set()
    primary = str(cfg.get("discord_channel_id") or "").strip()
    if re.fullmatch(r"\d{15,25}", primary):
        out.add(primary)
    cat_map = cfg.get("discord_channels") or {}
    if isinstance(cat_map, dict):
        for cid in cat_map.values():
            cid_s = str(cid or "").strip()
            if re.fullmatch(r"\d{15,25}", cid_s):
                out.add(cid_s)
    return out


def auto_map_guild_channels(
    client: DiscordRestClient, token: str = "", force: bool = False
) -> tuple[bool, str, dict[str, str]]:
    """Inspect connected guilds and auto-bind channels by Vietnamese/standard names."""
    tok = str(token or client.token()).strip()
    if not tok:
        return False, "Chưa cấu hình Discord Bot Token.", {}
    guilds = client.guild_ids(tok, force_refresh=True)
    if not guilds:
        err = getattr(client, "last_guilds_error", "")
        if err:
            return False, err, {}
        inv = bot_invite_url(tok)
        bid = bot_user_id_from_token(tok)
        extra = f" (Bot ID: {bid})" if bid else ""
        hint = f" Mời Bot vào server: {inv}" if inv else ""
        return False, f"Bot chưa tham gia server Discord nào{extra}.{hint}", {}
    channels_cfg = dict(client.config.get("discord_channels") or {})
    all_channels: list[tuple[str, str, str]] = []
    for gid in guilds:
        try:
            g_chans = client.request("GET", f"/guilds/{gid}/channels", None, tok) or []
        except (NetError, OSError, ValueError):
            continue
        if not isinstance(g_chans, list):
            continue
        excluded_parents = {
            str(ch.get("id") or "")
            for ch in g_chans
            if isinstance(ch, dict)
            and int(ch.get("type") or 0) == 4
            and "quizpeek" in strip_accents(str(ch.get("name") or "")).lower()
        }
        for ch in g_chans:
            if not isinstance(ch, dict) or int(ch.get("type") or 0) not in (0, 5):
                continue
            if str(ch.get("parent_id") or "") in excluded_parents:
                continue
            cid = str(ch.get("id") or "").strip()
            raw_name = str(ch.get("name") or "").strip()
            norm_name = re.sub(r"[\s_]+", "-", strip_accents(raw_name).lower()).strip("-")
            if norm_name.endswith("-qp"):
                continue
            if cid and norm_name:
                all_channels.append((cid, raw_name, norm_name))

    valid_ids = {cid for cid, _raw, _norm in all_channels}
    stale_cleared = False
    if valid_ids:
        for cat_k, old_cid in list(channels_cfg.items()):
            cur = str(old_cid or "").strip()
            if cur and cur not in valid_ids:
                channels_cfg[cat_k] = ""
                stale_cleared = True

    matched: dict[str, tuple[str, str]] = {}
    exact_cats: set[str] = set()
    scanned = len(all_channels)

    # Pass 1: exact name rules win over broad substring rules (e.g., #key beats #mua-key).
    for cid, raw_name, norm_name in all_channels:
        for cat_key, patterns in _EXACT_NAME_RULES:
            if norm_name in patterns:
                if cat_key not in exact_cats and (force or not str(channels_cfg.get(cat_key) or "").strip()):
                    channels_cfg[cat_key] = cid
                    matched[cat_key] = (cid, raw_name)
                exact_cats.add(cat_key)
                break

    # Pass 2: substring fallback only for categories not bound by exact match.
    for cid, raw_name, norm_name in all_channels:
        for cat_key, patterns in _EXACT_NAME_RULES:
            if cat_key in exact_cats or cat_key in matched:
                continue
            if any(p in norm_name for p in patterns):
                if force or not str(channels_cfg.get(cat_key) or "").strip():
                    channels_cfg[cat_key] = cid
                    matched[cat_key] = (cid, raw_name)
                break

    cur_default = str(client.config.get("discord_channel_id") or "").strip()
    default_invalid = bool(valid_ids and cur_default and cur_default not in valid_ids)
    if matched or stale_cleared or default_invalid:
        changes: dict[str, Any] = {"discord_channels": channels_cfg}
        if not cur_default or default_invalid:
            fallback_ch = channels_cfg.get("command") or channels_cfg.get("tiendo")
            if not fallback_ch and matched:
                fallback_ch = next(iter(matched.values()))[0]
            if fallback_ch:
                changes["discord_channel_id"] = fallback_ch
        client.config.update(changes)
        log_event("DISCORD", f"Auto-mapped {len(matched)} channels ({scanned} scanned)", paths=client.config.paths)
    summary = ", ".join(f"`{k}`→#{v[1]}" for k, v in matched.items())
    msg = f"Đã tự động ghép **{len(matched)}** kênh ({summary})." if matched else f"Đã quét {scanned} kênh; các mục hiện tại đã được gán sẵn."
    return True, msg, channels_cfg


def message_search_text(msg: dict[str, Any] | None) -> str:
    parts = [str((msg or {}).get("content") or "")]
    for emb in (msg or {}).get("embeds") or []:
        parts.append(str(emb.get("title") or ""))
        parts.append(str(emb.get("description") or ""))
        footer = emb.get("footer") or {}
        if isinstance(footer, dict):
            parts.append(str(footer.get("text") or ""))
        for fld in emb.get("fields") or []:
            parts.append(str(fld.get("name") or ""))
            parts.append(str(fld.get("value") or ""))
    return "\n".join(parts).lower()


def _message_matches_tag(msg: dict[str, Any], tag: str, match_terms: tuple[str, ...], markers: tuple[str, ...]) -> bool:
    blob = message_search_text(msg)
    tag_l = str(tag or "").strip().lower()
    if tag_l and (f"[id:{tag_l}]" in blob or tag_l in blob):
        return True
    if not any(str(t).strip().lower() in blob for t in match_terms if str(t or "").strip()):
        return False
    return True if not markers else any(str(mk).strip().lower() in blob for mk in markers if str(mk or "").strip())


class ChannelMessenger:
    """Handles standardized 1-message-per-item Bot channel posting, editing, and deduplication."""

    def __init__(self, client: DiscordRestClient, state_store: DiscordStateStore) -> None:
        self.client = client
        self.state_store = state_store
        self._std_lock = threading.Lock()
        self._standardized: set[tuple[str, str]] = set()

    def upsert_category_message(
        self,
        category: str,
        unique_tag: str,
        payload: dict[str, Any],
        match_terms: tuple[str, ...] = (),
        category_markers: tuple[str, ...] = (),
        dedupe: bool = True,
        repost_bottom: bool = False,
    ) -> tuple[bool, str, str]:
        token = self.client.token()
        channel_id = resolve_discord_channel(category, self.client.config)
        if not token or not channel_id:
            return False, "bot_or_channel_missing", ""
        cat = normalize_discord_category(category) or str(category or "").strip().lower() or "default"
        s_key = f"{cat}:{str(unique_tag or '').strip().lower()}"
        bot_payload = strip_webhook_fields(payload)
        embeds = bot_payload.get("embeds")
        if isinstance(embeds, list) and embeds and isinstance(embeds[0], dict):
            footer = dict(embeds[0].get("footer") or {})
            ft = str(footer.get("text") or "").strip()
            marker = f"[id:{s_key}]"
            if marker not in ft:
                footer["text"] = f"{ft} · {marker}".strip(" ·")[:2040]
                embeds[0]["footer"] = footer

        state = self.state_store.load()
        msg_id = str((state.get("category_messages") or {}).get(s_key) or "").strip()
        bot_uid = bot_user_id_from_token(token)
        with self._std_lock:
            need_scan = (not msg_id) or ((channel_id, s_key) not in self._standardized)

        if msg_id and not need_scan:
            try:
                resp = self.client.request("PATCH", f"/channels/{channel_id}/messages/{msg_id}", bot_payload, token)
                return True, "bot_edited", str((resp or {}).get("id") or msg_id)
            except NetError as exc:
                if exc.status not in (403, 404):
                    return False, f"Bot HTTP {exc.status}", msg_id
                msg_id = ""
            except OSError as exc:
                return False, f"Bot {type(exc).__name__}", msg_id

        editable_id, dup_ids = self._scan_duplicates(channel_id, s_key, bot_uid, token, match_terms, category_markers, dedupe)
        if repost_bottom:
            old_to_drop = [x for x in [editable_id, msg_id, *dup_ids] if x]
            editable_id = ""
            msg_id = ""
            dup_ids = list(dict.fromkeys(old_to_drop))
        target_id = editable_id or msg_id
        resp: Any = None
        mode = "bot_sent"
        if target_id:
            try:
                resp = self.client.request("PATCH", f"/channels/{channel_id}/messages/{target_id}", bot_payload, token)
                mode = "bot_edited"
            except NetError as exc:
                if exc.status in (403, 404):
                    target_id = ""
                else:
                    return False, f"Bot HTTP {exc.status}", target_id
            except OSError as exc:
                return False, f"Bot {type(exc).__name__}", target_id
        if not target_id:
            try:
                resp = self.client.request("POST", f"/channels/{channel_id}/messages", bot_payload, token)
                mode = "bot_sent"
            except NetError as exc:
                return False, f"Bot HTTP {exc.status}", ""
            except OSError as exc:
                return False, f"Bot {type(exc).__name__}", ""

        new_id = str((resp or {}).get("id") or target_id or "")
        for did in dup_ids:
            if did and did != new_id:
                try:
                    self.client.request("DELETE", f"/channels/{channel_id}/messages/{did}", None, token)
                except (NetError, OSError):
                    pass
        if new_id:
            st = self.state_store.load()
            st.setdefault("category_messages", {})[s_key] = new_id
            self.state_store.save(st)
            with self._std_lock:
                self._standardized.add((channel_id, s_key))
        return True, mode, new_id

    def _scan_duplicates(
        self,
        channel_id: str,
        s_key: str,
        bot_uid: str,
        token: str,
        match_terms: tuple[str, ...],
        markers: tuple[str, ...],
        dedupe: bool,
    ) -> tuple[str, list[str]]:
        editable_id = ""
        dup_ids: list[str] = []
        try:
            recent = self.client.request("GET", f"/channels/{channel_id}/messages?limit=100", None, token) or []
        except (NetError, OSError):
            return editable_id, dup_ids
        if not isinstance(recent, list):
            return editable_id, dup_ids
        for m in recent:
            if not _message_matches_tag(m, s_key, match_terms, markers):
                continue
            mid = str(m.get("id") or "")
            author_id = str(((m.get("author") or {}).get("id")) or "")
            is_editable = (not bot_uid and bool((m.get("author") or {}).get("bot")) and not m.get("webhook_id")) or (
                bool(bot_uid) and author_id == bot_uid and not m.get("webhook_id")
            )
            if is_editable and not editable_id:
                editable_id = mid
            elif dedupe and mid:
                dup_ids.append(mid)
        return editable_id, dup_ids

    def standardize_channel(self, channel_id: str = "", category: str = "") -> tuple[bool, str]:
        token = self.client.token()
        cid = str(channel_id or resolve_discord_channel(category, self.client.config)).strip()
        if not token or not cid:
            return False, "Chưa cấu hình Bot Token hoặc Channel ID."
        try:
            recent = self.client.request("GET", f"/channels/{cid}/messages?limit=100", None, token) or []
        except (NetError, OSError) as exc:
            return False, f"Không đọc được tin nhắn trong kênh ({type(exc).__name__})."
        if not isinstance(recent, list):
            return False, "Phản hồi kênh Discord không hợp lệ."
        bot_uid = bot_user_id_from_token(token)
        groups: dict[str, list[dict[str, Any]]] = {}
        for m in recent:
            if not ((m.get("author") or {}).get("bot") or m.get("webhook_id")):
                continue
            blob = message_search_text(m)
            tag_m = re.search(r"\[id:([a-z0-9_]+:[^\]]+)\]", blob)
            g_key = tag_m.group(1) if tag_m else self._infer_group_key(blob)
            if g_key:
                groups.setdefault(g_key, []).append(m)
        kept, deleted = 0, 0
        state = self.state_store.load()
        cat_msgs = state.setdefault("category_messages", {})
        for g_key, items in groups.items():
            bot_owned = [
                m for m in items if (not bot_uid or str(((m.get("author") or {}).get("id")) or "") == bot_uid) and not m.get("webhook_id")
            ]
            keeper = bot_owned[0] if bot_owned else items[0]
            kid = str(keeper.get("id") or "")
            if kid:
                cat_msgs[g_key] = kid
                kept += 1
            for m in items:
                mid = str(m.get("id") or "")
                if mid and mid != kid:
                    try:
                        self.client.request("DELETE", f"/channels/{cid}/messages/{mid}", None, token)
                        deleted += 1
                    except (NetError, OSError):
                        pass
        self.state_store.save(state)
        return True, f"Đã chuẩn hóa kênh `{cid}`: giữ gọn **{kept}** tin nhắn chuẩn, dọn **{deleted}** tin trùng lặp."

    @staticmethod
    def _infer_group_key(blob: str) -> str:
        um = re.search(r"`([a-z0-9._@-]{2,40})`", blob)
        if not um:
            return ""
        if any(k in blob for k in ("đăng nhập vào tool", "đăng xuất khỏi tool")):
            return "dangnhap:auth:" + um.group(1)
        if "tài khoản mới đăng ký" in blob:
            return "dangky:reg:" + um.group(1)
        if any(k in blob for k in ("key đã kích hoạt", "yêu cầu cấp khóa", "key của bạn đã bị xóa")):
            return "key:lic:" + um.group(1)
        return ""


def format_rolling_10_logs(logs: list[Any] | None) -> str:
    tail = list(logs or [])[-10:]
    if not tail:
        return "```Chưa có log hoạt động nào.```"
    lines = []
    for entry in tail:
        if isinstance(entry, dict):
            t, m = entry.get("time", ""), entry.get("message", "")
            line = f"[{t}] {m}" if t else str(m)
        else:
            line = str(entry)
        lines.append(line[:92])
    text = "\n".join(lines)
    while len(text) > 980 and len(lines) > 1:
        lines.pop(0)
        text = "\n".join(lines)
    return f"```text\n{text[:990]}\n```"


def build_account_embed_payload(
    snap: dict[str, Any],
    event: str = "",
    detail: str = "",
    base_url: str = "http://127.0.0.1:8765",
    include_components: bool = True,
    content_ping: str = "",
) -> dict[str, Any]:
    account_id = int(snap.get("id") or 1)
    display_name = clean(str(snap.get("display_name") or "")) or f"Tài khoản {account_id}"
    gmail = clean(str(snap.get("username") or "")) or "Chưa nhập Gmail/tài khoản"
    completed = int(snap.get("completed_questions") or 0)
    total = int(snap.get("total_questions") or 0)
    pct = float(snap.get("progress_percent") or 0)
    progress_text = f"{completed}/{total} câu ({pct:.0f}%)" if total else "Đang cập nhật"
    cur_q = clean(str(snap.get("current_question") or ""))
    cur_sec = clean(str(snap.get("current_section") or ""))
    where_text = (f"Câu {cur_q}" if cur_q else "Chờ câu hỏi") + (f" · Mục: {cur_sec}" if cur_sec else "")
    state_val = event or snap.get("state") or "stopped"
    meta = {
        "starting": ("🚀 Đang khởi động", 0x3B82F6, "Đang khởi động"),
        "running": ("🟢 Đang hoạt động", 0x2563EB, "Đang làm bài"),
        "ready_to_end": ("🔔 Đã làm xong · Chờ KẾT THÚC", 0xF59E0B, "Đã xong câu hỏi (Chờ KẾT THÚC)"),
        "ready_to_submit": ("📬 Hộp xác nhận đã mở · Chờ nộp bài", 0xF59E0B, "Chờ nộp bài"),
        "submitted": ("✅ Đã nộp bài thành công", 0x16A34A, "Đã nộp bài"),
        "finished": ("🏁 Đã hoàn tất bài", 0x16A34A, "Hoàn tất"),
        "needs_attention": ("⚠️ Cần kiểm tra thủ công", 0xDC2626, "Cần kiểm tra"),
        "submission_unconfirmed": ("⚠️ Chưa xác nhận nộp bài", 0xDC2626, "Chưa xác nhận"),
        "stopped": ("⏹️ Đã dừng", 0x64748B, "Đã dừng"),
        "test": ("🧪 Thông báo thử nghiệm (Live Message)", 0x3158C8, "Kiểm tra kết nối"),
    }
    title_prefix, color, status_label = meta.get(state_val, ("ℹ️ Cập nhật tài khoản", 0x3158C8, str(state_val)))
    confirmed = bool(snap.get("discord_confirmed"))
    conf_text = (
        f"✅ Đã xác nhận ({snap.get('discord_confirmed_by') or '@rukya_ria'} lúc {snap.get('discord_confirmed_at') or ''})"
        if confirmed
        else "⏳ Chưa xác nhận"
    )
    score = snap.get("score") or {}
    if score.get("score_10") is not None:
        score_value = f"**{score['score_10']:.2f} / 10** ({score.get('earned_points') or 0.0:.2f}/{score.get('max_points') or 0.0:.2f}đ)\n{score.get('breakdown_text') or ''}"
    else:
        score_value = "Chưa có câu được chấm"
    fields = [
        {"name": "👤 Tên tài khoản", "value": f"{display_name[:180]} (#{account_id})", "inline": True},
        {"name": "📧 Gmail / Tài khoản", "value": f"`{gmail[:220]}`", "inline": True},
        {"name": "📌 Trạng thái", "value": status_label, "inline": True},
        {"name": "📍 Câu & Mục hiện tại", "value": where_text[:250], "inline": True},
        {"name": "📊 Tiến độ", "value": progress_text, "inline": True},
        {"name": "🎯 Điểm tạm tính (2025)", "value": score_value[:250], "inline": True},
        {"name": "🕒 Bắt đầu / Hoàn tất", "value": snap.get("completed_at") or snap.get("started_at_str") or "Chưa bắt đầu", "inline": True},
        {"name": "🛡️ Trạng thái xác nhận", "value": conf_text[:250], "inline": True},
    ]
    if snap.get("discord_pinged_by"):
        fields.append(
            {"name": "📣 Ping nộp bài bởi", "value": f"{snap['discord_pinged_by']} (lúc {snap.get('discord_pinged_at') or ''})"[:250], "inline": True}
        )
    if detail:
        fields.append({"name": "📝 Ghi chú", "value": str(detail)[:500], "inline": False})
    fields.append({"name": "📜 Log mới nhất (10 dòng thay đổi liên tục)", "value": format_rolling_10_logs(snap.get("logs")), "inline": False})
    payload: dict[str, Any] = {
        "embeds": [
            {
                "title": f"{title_prefix} — {display_name}",
                "description": f"Tài khoản **{display_name}** (`{gmail}`) · Cập nhật trực tiếp trên 1 tin nhắn",
                "color": color,
                "fields": fields,
                "footer": {"text": f"OnLuyen Dashboard · TK #{account_id} · Cập nhật lúc {time.strftime('%H:%M:%S')}"},
            }
        ]
    }
    if content_ping:
        payload["content"] = content_ping[:1800]
    elif confirmed:
        payload["content"] = f"✅ **{display_name}** (`{gmail}`) — Đã xác nhận bởi **{snap.get('discord_confirmed_by') or '@rukya_ria'}**"
    if include_components:
        account_row = [
            {"type": 2, "style": 2, "label": "Hỏi & Đáp", "custom_id": f"qa:{account_id}", "emoji": {"name": "📋"}},
            {"type": 2, "style": 2, "label": "Thống kê", "custom_id": f"acc_stats:{account_id}", "emoji": {"name": "📊"}},
            {"type": 2, "style": 3, "label": "Mở để nộp bài", "custom_id": f"ping_submit:{account_id}", "emoji": {"name": "🚀"}},
            {
                "type": 2,
                "style": 1,
                "label": "Đã xác nhận" if confirmed else "Xác nhận",
                "custom_id": f"confirm_rukya:{account_id}",
                "disabled": confirmed,
                "emoji": {"name": "✅"},
            },
        ]
        control_row = [
            {"type": 2, "style": 3, "label": "Bắt đầu", "custom_id": f"acc_start:{account_id}", "emoji": {"name": "▶️"}},
            {"type": 2, "style": 4, "label": "Dừng", "custom_id": f"acc_stop:{account_id}", "emoji": {"name": "⏹️"}},
            {"type": 2, "style": 2, "label": "Khởi động lại", "custom_id": f"acc_restart:{account_id}", "emoji": {"name": "🔄"}},
            {"type": 2, "style": 1, "label": "Nộp bài", "custom_id": f"acc_submit:{account_id}", "emoji": {"name": "📤"}},
        ]
        payload["components"] = [{"type": 1, "components": account_row}, {"type": 1, "components": control_row}]
    return payload


class DiscordSyncWorker:
    """Debounced background loop pushing dirty AccountSession snapshots to `#thông-báo-bot-làm-bài`."""

    def __init__(self, registry: Any, messenger: ChannelMessenger, config: ConfigStore | None = None) -> None:
        self.registry = registry
        self.messenger = messenger
        self.config = config or get_config()
        self._lock = threading.Lock()
        self._dirty: set[int] = set()
        self._immediate: set[int] = set()
        self._last_push: dict[int, float] = {}
        self._event = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def schedule(self, account: Any, immediate: bool = False) -> None:
        if account is None or not self.config.get("discord_notify_enabled"):
            return
        with self._lock:
            self._dirty.add(int(account.number))
            if immediate:
                self._immediate.add(int(account.number))
        self._event.set()

    def push_account(self, account: Any, event: str = "", detail: str = "", content_ping: str = "") -> tuple[bool, str]:
        snap = account.snapshot()
        payload = build_account_embed_payload(snap, event=event, detail=detail, include_components=True, content_ping=content_ping)
        ok, mode, _ = self.messenger.upsert_category_message(
            "tiendo",
            f"acc_{int(account.number)}",
            payload,
            match_terms=(f"#{int(account.number)}", f"Tài khoản {int(account.number)}"),
            category_markers=("câu ", "tiến độ", "hỏi & đáp", "nộp bài", "đang chạy", "đã dừng", "hoàn tất"),
            dedupe=False,
        )
        with self._lock:
            self._last_push[int(account.number)] = time.time()
        return ok, mode

    def notify(self, account: Any, event: str = "", detail: str = "", async_send: bool = True, content_ping: str = "") -> tuple[bool, str]:
        if not self.config.get("discord_notify_enabled") or not self.messenger.client.token():
            return False, "discord_disabled"
        if not resolve_discord_channel("tiendo", self.config):
            return False, "discord_channel_missing"
        if async_send:
            threading.Thread(
                target=self.push_account,
                args=(account,),
                kwargs={"event": event, "detail": detail, "content_ping": content_ping},
                name=f"discord-notify-{account.number}",
                daemon=True,
            ).start()
            return True, "queued"
        return self.push_account(account, event=event, detail=detail, content_ping=content_ping)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="discord-sync-loop", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        self._stop.set()
        self._event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    def _run(self) -> None:
        while not self._stop.is_set():
            self._event.wait(timeout=1.0)
            self._event.clear()
            if self._stop.is_set() or not self.config.get("discord_notify_enabled"):
                continue
            now = time.time()
            to_flush: list[int] = []
            with self._lock:
                for aid in list(self._dirty):
                    imm = aid in self._immediate
                    if imm or (now - self._last_push.get(aid, 0.0)) >= 2.5:
                        self._dirty.discard(aid)
                        self._immediate.discard(aid)
                        to_flush.append(aid)
            for aid in to_flush:
                acc = self.registry.get(aid)
                if acc is None:
                    continue
                try:
                    self.push_account(acc)
                except Exception:
                    pass
