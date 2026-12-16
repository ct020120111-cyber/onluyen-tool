"""Prefix `!` command parser, account short-name resolution, and durable disk command queue."""

from __future__ import annotations

import json
import re
import secrets
import threading
import time
from typing import Any, Callable

from onluyen.ai.filters import clean
from onluyen.config import ConfigStore, get_config
from onluyen.discord.channels import DiscordRestClient, strip_accents
from onluyen.utils.atomic import atomic_write_json
from onluyen.utils.logging_setup import log_event
from onluyen.utils.net import NetError
from onluyen.utils.paths import AppPaths, get_paths


def match_accounts_by_short_name(query: str, registry: Any, config: ConfigStore | None = None) -> list[Any]:
    raw = clean(str(query or "").lstrip("+").strip())
    if not raw:
        return []
    q_fold = raw.casefold()
    q_ascii = strip_accents(raw).casefold()
    cfg = config or get_config()
    creds = cfg.get("account_credentials") or {}
    names = cfg.get("account_names") or {}
    exact_matches: list[Any] = []
    partial_matches: list[Any] = []
    for account in registry.list_accounts():
        with account.lock:
            dname = clean(account.display_name or "")
            uname = clean(account.username or "")
            num_str = str(account.number)
        if not dname and not uname:
            dname = clean(names.get(num_str, "") or "")
            uname = clean((creds.get(num_str) or {}).get("username", "") or "")
        local_mail = uname.split("@", 1)[0] if "@" in uname else uname
        tokens: list[str] = []
        for src in (dname, local_mail):
            if src:
                tokens.extend(re.split(r"[\s._-]+", src))
        toks = [t for t in tokens if t]
        tok_fold = [t.casefold() for t in toks]
        tok_ascii = [strip_accents(t).casefold() for t in toks]
        if q_fold in tok_fold or q_ascii in tok_ascii or q_fold == dname.casefold() or q_ascii == strip_accents(dname).casefold() or q_fold == num_str:
            exact_matches.append(account)
        elif (
            q_fold in dname.casefold()
            or q_ascii in strip_accents(dname).casefold()
            or q_fold in local_mail.casefold()
            or q_ascii in strip_accents(local_mail).casefold()
        ):
            partial_matches.append(account)
    return exact_matches or partial_matches


def resolve_account_by_login(token: str, registry: Any, config: ConfigStore | None = None) -> Any:
    query = clean(str(token or "")).casefold()
    if not query:
        return None
    cfg = config or get_config()
    creds = cfg.get("account_credentials") or {}
    names = cfg.get("account_names") or {}
    display_hits: list[Any] = []
    for account in registry.list_accounts():
        with account.lock:
            r_login = clean(str(account.username or ""))
            r_name = clean(str(account.display_name or ""))
        login = r_login or clean(str((creds.get(str(account.number)) or {}).get("username") or ""))
        display = r_name or clean(str(names.get(str(account.number), "") or ""))
        if login and query == login.casefold():
            return account
        if display and query == display.casefold():
            display_hits.append(account)
    return display_hits[0] if len(display_hits) == 1 else None


def resolve_discord_account(token: str, registry: Any, config: ConfigStore | None = None) -> Any:
    clean_tok = clean(str(token or ""))
    if not clean_tok:
        return None
    acc = resolve_account_by_login(clean_tok, registry, config=config)
    if acc is not None:
        return acc
    if clean_tok.isdigit():
        return registry.get(int(clean_tok))
    matches = match_accounts_by_short_name(clean_tok, registry, config=config)
    return matches[0] if matches else None


_PREFIX_STATIC: dict[str, str] = {
    "status": "status", "trangthai": "status", "state": "status",
    "backup": "backup", "snapshot": "backup", "saoluu": "backup", "xuatexcel": "backup", "excel": "backup",
    "xemkenh": "list_channels", "danhsachkenh": "list_channels", "channels": "list_channels",
    "tudongkenh": "auto_map_channels", "autokenh": "auto_map_channels", "automap": "auto_map_channels", "ghepkenh": "auto_map_channels",
    "kiemtrabot": "ping", "ping": "ping",
    "thuthongbao": "discord_test", "discordtest": "discord_test",
    "batdautatca": "start_all", "startall": "start_all",
    "dungtatca": "stop_all", "stopall": "stop_all",
    "noptatca": "submit_all", "submitall": "submit_all",
    "ketthuctatca": "end_all", "endall": "end_all",
}

_PREFIX_ACCOUNT_ALIASES: dict[str, str] = {
    "start": "start", "batdau": "start", "bat": "start",
    "stop": "stop", "dung": "stop",
    "restart": "restart", "khoiphuc": "restart", "khoidonglai": "restart",
    "submit": "submit", "nop": "submit", "nopbai": "submit",
    "end": "end", "ketthuc": "end",
    "key": "verify_key", "verify": "verify_key", "xacminh": "verify_key", "kiemtrakey": "verify_key",
    "capkey": "grant_key", "grant": "grant_key", "cap": "grant_key",
    "revoke": "revoke_key", "vohieu": "revoke_key", "thuhoi": "revoke_key", "thuhoikey": "revoke_key",
    "treo": "hold", "hold": "hold",
    "botreo": "resume", "resume": "resume",
    "hoidap": "qa", "qa": "qa",
    "nhatky": "logs", "logs": "logs",
}


def parse_prefix_command(text: str, registry: Any, config: ConfigStore | None = None) -> dict[str, Any] | None:
    """Parse ``!command ...`` (Vietnamese and English aliases) into ``{'action', 'payload'}``."""
    raw = clean(str(text or ""))
    if not raw.startswith("!"):
        return None
    match = re.match(r"^(\S+)\s*(.*)$", raw[1:], re.S)
    if not match:
        return None
    word = strip_accents(match.group(1)).lower().replace("-", "").replace("_", "")
    rest = clean(match.group(2))
    if word in ("lambai", "lambai:"):
        return {"action": "lambai", "payload": {"query": rest}}
    if word in ("thongke", "stats", "tk", "diem"):
        if rest:
            acc = resolve_discord_account(rest.split()[0], registry, config=config)
            if acc is None:
                return {"action": "invalid", "payload": {"text": f"Không tìm thấy tài khoản trong lệnh `{raw}`."}}
            return {"action": "stats", "payload": {"account_id": acc.number}}
        return {"action": "stats", "payload": {}}
    if word in ("datkenh", "kenh", "setchannel"):
        parts = rest.split()
        if not parts:
            return {"action": "invalid", "payload": {"text": "Cách dùng: `!datkenh <mục> [channel_id]`"}}
        return {"action": "set_channel", "payload": {"category": parts[0], "target_channel": parts[1] if len(parts) > 1 else ""}}
    if word in ("chuanhoa", "quetkenh", "donkenh", "standardize"):
        return {"action": "standardize", "payload": {"category": rest}}
    if word in ("xoakey", "delkey", "deletekey"):
        parts = rest.split(None, 1)
        if not parts:
            return {"action": "invalid", "payload": {"text": "Cách dùng: `!xoakey <tên_tk> [lý do]`"}}
        return {"action": "user_delete_key", "payload": {"username": parts[0], "reason": parts[1] if len(parts) > 1 else ""}}
    if word in ("trogiup", "help", "huongdan", "lenh"):
        return {"action": "invalid", "payload": {"text": "Dùng `/tro_giup` để xem toàn bộ hướng dẫn lệnh Tiếng Việt."}}
    if word in _PREFIX_STATIC:
        return {"action": _PREFIX_STATIC[word], "payload": {}}
    action = _PREFIX_ACCOUNT_ALIASES.get(word)
    if not action:
        return None
    if action == "verify_key" and not rest:
        return {"action": "status", "payload": {}}
    parts = rest.split()
    acc = resolve_discord_account(parts[0], registry, config=config) if parts else None
    if acc is None:
        return {"action": "invalid", "payload": {"text": f"Không tìm thấy tài khoản trong lệnh `{raw}`."}}
    payload: dict[str, Any] = {"account_id": acc.number}
    if action == "grant_key":
        try:
            payload["hours"] = float(parts[1].replace("h", "").replace(",", ".")) if len(parts) > 1 else 24.0
        except ValueError:
            payload["hours"] = 24.0
    elif action == "hold":
        try:
            payload["seconds"] = int(parts[1]) if len(parts) > 1 else 60
        except ValueError:
            payload["seconds"] = 60
    return {"action": action, "payload": payload}


class DiscordCommandQueue:
    """Durable deduplicated command journal in ``data/discord_commands.json``."""

    def __init__(self, paths: AppPaths | None = None) -> None:
        self.paths = paths or get_paths()
        self.lock = threading.RLock()

    def load(self) -> dict[str, Any]:
        with self.lock:
            target = self.paths.discord_commands_file
            try:
                data = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {}
                if not isinstance(data, dict):
                    data = {}
            except (OSError, ValueError):
                data = {}
            data.setdefault("commands", [])
            data.setdefault("last_message_id", "")
            data.setdefault("last_message_ids", {})
            return data

    def save(self, data: dict[str, Any]) -> None:
        with self.lock:
            atomic_write_json(self.paths.discord_commands_file, data)

    def enqueue(self, action: str, payload: dict[str, Any] | None = None, by: str = "", source: str = "discord", dedupe_key: str = "") -> tuple[dict[str, Any], bool]:
        entry = {
            "id": secrets.token_hex(6),
            "action": str(action or "")[:40],
            "payload": dict(payload or {}),
            "by": clean(str(by or "Discord"))[:80],
            "source": str(source or "discord")[:24],
            "dedupe_key": str(dedupe_key or "")[:140],
            "status": "pending",
            "created_at": time.time(),
            "created_at_str": time.strftime("%H:%M:%S %d/%m/%Y"),
            "applied_at": "",
            "result": "",
        }
        with self.lock:
            data = self.load()
            if entry["dedupe_key"]:
                for old in data["commands"][:120]:
                    if old.get("dedupe_key") == entry["dedupe_key"] and old.get("status") in ("pending", "done", "failed"):
                        return old, False
            data["commands"].insert(0, entry)
            del data["commands"][300:]
            self.save(data)
        log_event("DISCORD", f"Queued command {entry['action']} by {entry['by']}", paths=self.paths)
        return entry, True

    def mark(self, entry_id: str, ok: bool, result: str) -> None:
        with self.lock:
            data = self.load()
            for cmd in data["commands"]:
                if cmd.get("id") == entry_id:
                    cmd["status"] = "done" if ok else "failed"
                    cmd["result"] = clean(str(result or ""))[:600]
                    cmd["applied_at"] = time.strftime("%H:%M:%S %d/%m/%Y")
                    break
            self.save(data)

    def record_seen_message(self, channel_id: str, message_id: str) -> None:
        if not message_id:
            return
        with self.lock:
            data = self.load()
            c_ids = data.setdefault("last_message_ids", {})
            prev = str(c_ids.get(str(channel_id)) or "")
            if not prev or int(message_id) > int(prev):
                c_ids[str(channel_id)] = message_id
            if not data.get("last_message_id") or int(message_id) > int(data["last_message_id"] or 0):
                data["last_message_id"] = message_id
            self.save(data)

    def replay_pending(self, apply_fn: Callable[[dict[str, Any]], tuple[bool, str]]) -> int:
        data = self.load()
        pending = [cmd for cmd in (data.get("commands") or []) if cmd.get("status") == "pending"]
        for cmd in reversed(pending):
            apply_fn(cmd)
        return len(pending)

    def catchup_channel(
        self,
        channel_id: str,
        token: str,
        client: DiscordRestClient,
        registry: Any,
        apply_fn: Callable[[dict[str, Any]], tuple[bool, str]],
    ) -> int:
        if not channel_id or not token:
            return 0
        data = self.load()
        last_id = str((data.get("last_message_ids") or {}).get(str(channel_id)) or data.get("last_message_id") or "")
        path = f"/channels/{channel_id}/messages?limit=50" + (f"&after={last_id}" if last_id else "")
        try:
            messages = client.request("GET", path, None, token) or []
        except (NetError, OSError):
            return 0
        if not isinstance(messages, list):
            return 0
        newest = last_id
        applied = 0
        for msg in sorted(messages, key=lambda item: int(item.get("id") or 0)):
            mid = str(msg.get("id") or "")
            if mid and (not newest or int(mid) > int(newest or 0)):
                newest = mid
            author = msg.get("author") or {}
            if author.get("bot"):
                continue
            parsed = parse_prefix_command(msg.get("content") or "", registry, config=client.config)
            if not parsed or not last_id:
                continue
            who = author.get("global_name") or author.get("username") or "Discord User"
            entry, created = self.enqueue(parsed["action"], parsed.get("payload"), by=who, source="discord-catchup", dedupe_key=f"msg:{mid}")
            if created:
                apply_fn(entry)
                applied += 1
        if newest:
            self.record_seen_message(channel_id, newest)
        return applied
