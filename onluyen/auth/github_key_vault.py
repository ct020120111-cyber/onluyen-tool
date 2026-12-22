"""Private GitHub Key Vault + MultiKeyVault fan-out (Discord #kho-key + private GitHub repo).

Security invariant: NEVER hardcode or commit a GitHub token in source code or APKs.
The token is read at runtime only from ``ONLUYEN_KEY_VAULT_GITHUB_TOKEN`` or ``secrets.json``
(``github_key_vault_token``), scoped ideally as a fine-grained PAT with Contents read/write
strictly on ``ct020120111-cyber/onluyen-key-vault``.
"""

from __future__ import annotations

import base64
import json
import os
import threading
import time
from typing import Any

from onluyen.discord.key_vault import (
    _build_vault_record,
    _license_snapshot_timestamp,
    apply_vault_record_to_auth_dict,
    vault_record_matches_user,
)
from onluyen.utils.logging_setup import log_event
from onluyen.utils.net import NetError, http_request

DEFAULT_GITHUB_VAULT_REPO = "ct020120111-cyber/onluyen-key-vault"
DEFAULT_GITHUB_VAULT_PATH = "vault/keys.json"
DEFAULT_GITHUB_BOT_CONFIG_PATH = "vault/bot_config.json"
DEFAULT_GITHUB_KEY_REQUESTS_PATH = "vault/key_requests.json"
DEFAULT_GITHUB_VAULT_PROXY_URL = "https://onluyen-key-vault-proxy.onluyen-vault.workers.dev"
_GITHUB_API_BASE = "https://api.github.com"


def _vault_proxy_url(config: Any) -> str:
    env_url = str(os.environ.get("ONLUYEN_KEY_VAULT_PROXY_URL") or "").strip().rstrip("/")
    if env_url:
        return env_url
    if config is not None and hasattr(config, "get"):
        cfg_url = str(config.get("github_key_vault_proxy_url") or "").strip().rstrip("/")
        if cfg_url:
            return cfg_url
    # Zero-secret fallback: public Cloudflare Worker proxy keeps the GitHub PAT server-side.
    if _vault_token(config):
        return ""
    return DEFAULT_GITHUB_VAULT_PROXY_URL


def _vault_admin_secret(config: Any) -> str:
    env_sec = str(os.environ.get("ONLUYEN_KEY_VAULT_ADMIN_SECRET") or "").strip()
    if env_sec:
        return env_sec
    if config is not None and hasattr(config, "get_secret"):
        return str(config.get_secret("github_key_vault_admin_secret") or "").strip()
    return ""


def _clean_repo(raw: str) -> str:
    val = str(raw or "").strip().strip("/")
    if "/" not in val or len(val) > 120:
        return DEFAULT_GITHUB_VAULT_REPO
    return val


def _vault_token(config: Any) -> str:
    env_tok = str(os.environ.get("ONLUYEN_KEY_VAULT_GITHUB_TOKEN") or "").strip()
    if env_tok:
        return env_tok
    if config is not None and hasattr(config, "get_secret"):
        return str(config.get_secret("github_key_vault_token") or "").strip()
    return ""


def _vault_repo(config: Any) -> str:
    env_repo = str(os.environ.get("ONLUYEN_KEY_VAULT_REPO") or "").strip()
    if env_repo:
        return _clean_repo(env_repo)
    if config is not None and hasattr(config, "get"):
        return _clean_repo(str(config.get("github_key_vault_repo") or DEFAULT_GITHUB_VAULT_REPO))
    return DEFAULT_GITHUB_VAULT_REPO


class GitHubKeyVault:
    """Private GitHub repository key-vault backend using GitHub Contents REST API."""

    def __init__(self, config: Any, file_path: str = DEFAULT_GITHUB_VAULT_PATH) -> None:
        self.config = config
        self.file_path = file_path.strip("/")
        self._lock = threading.RLock()
        self._last_pull_at: float = 0.0
        self._last_pull_by_user: dict[str, float] = {}

    def is_configured(self) -> bool:
        return bool(_vault_proxy_url(self.config) or _vault_token(self.config))

    def pull_quizpeek_users(self, timeout: float = 8.0) -> dict[str, dict[str, Any]]:
        """Pull sanitized QuizPeek tool cloud users from private vault/users.json for shared Excel export."""
        proxy_url = _vault_proxy_url(self.config)
        has_admin = bool(_vault_admin_secret(self.config))
        if proxy_url and has_admin:
            try:
                resp = http_request(
                    f"{proxy_url}/vault/users/pull",
                    method="POST",
                    headers=self._proxy_headers(include_admin=True),
                    json_body={},
                    timeout=timeout,
                    retries=1,
                )
                if 200 <= int(resp.status) < 300:
                    data = resp.json() or {}
                    users = data.get("users")
                    if isinstance(users, dict):
                        return users
            except (NetError, OSError, ValueError, RuntimeError):
                return {}
        tok = _vault_token(self.config)
        if tok:
            try:
                repo = _vault_repo(self.config)
                resp = http_request(
                    f"{GITHUB_API_BASE}/repos/{repo}/contents/vault/users.json",
                    method="GET",
                    headers=self._headers(tok),
                    timeout=timeout,
                    retries=1,
                )
                if 200 <= int(resp.status) < 300:
                    meta = resp.json() or {}
                    import base64
                    raw = json.loads(base64.b64decode(str(meta.get("content") or "")).decode("utf-8"))
                    users = raw.get("users") if isinstance(raw, dict) else None
                    if isinstance(users, dict):
                        return {
                            str(k): {
                                "username": str(u.get("username") or k),
                                "username_key": str(u.get("username_key") or k),
                                "email": str(u.get("email") or ""),
                                "role": str(u.get("role") or "user"),
                                "provider": str(u.get("provider") or "password"),
                                "status": str(u.get("status") or "active"),
                                "created_at_str": str(u.get("created_at_str") or ""),
                                "last_login_at_str": str(u.get("last_login_at_str") or ""),
                            }
                            for k, u in users.items()
                            if isinstance(u, dict)
                        }
            except (NetError, OSError, ValueError, RuntimeError):
                return {}
        return {}

    def using_proxy(self) -> bool:
        return bool(_vault_proxy_url(self.config))

    def _proxy_headers(self, include_admin: bool = False) -> dict[str, str]:
        hdrs = {
            "Accept": "application/json",
            "User-Agent": "OnLuyenStudio-KeyVault/3.0",
        }
        if include_admin:
            sec = _vault_admin_secret(self.config)
            if sec:
                hdrs["X-Admin-Secret"] = sec
        return hdrs

    def _headers(self, token: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "OnLuyenStudio-KeyVault/3.0",
        }

    def _fetch_file(self, timeout: float = 8.0) -> tuple[dict[str, Any], str]:
        tok = _vault_token(self.config)
        if not tok:
            return {"v": 1, "updated_at": 0, "records": {}}, ""
        repo = _vault_repo(self.config)
        url = f"{_GITHUB_API_BASE}/repos/{repo}/contents/{self.file_path}"
        resp = http_request(url, method="GET", headers=self._headers(tok), timeout=timeout, retries=1)
        if int(resp.status) == 404:
            return {"v": 1, "updated_at": 0, "records": {}}, ""
        if not 200 <= int(resp.status) < 300:
            raise RuntimeError(f"GitHub Vault HTTP {resp.status}")
        meta = json.loads(resp.body.decode("utf-8"))
        sha = str(meta.get("sha") or "")
        raw_b64 = str(meta.get("content") or "").replace("\n", "")
        if not raw_b64:
            return {"v": 1, "updated_at": 0, "records": {}}, sha
        decoded = json.loads(base64.b64decode(raw_b64).decode("utf-8"))
        if not isinstance(decoded, dict):
            return {"v": 1, "updated_at": 0, "records": {}}, sha
        decoded.setdefault("v", 1)
        decoded.setdefault("records", {})
        return decoded, sha

    def _put_file(self, payload: dict[str, Any], sha: str, message: str, timeout: float = 10.0) -> bool:
        tok = _vault_token(self.config)
        if not tok:
            return False
        repo = _vault_repo(self.config)
        url = f"{_GITHUB_API_BASE}/repos/{repo}/contents/{self.file_path}"
        blob = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        body: dict[str, Any] = {
            "message": message[:120],
            "content": base64.b64encode(blob).decode("ascii"),
        }
        if sha:
            body["sha"] = sha
        resp = http_request(url, method="PUT", headers=self._headers(tok), json_body=body, timeout=timeout, retries=1)
        return 200 <= int(resp.status) < 300

    def push_user_license(self, user: dict[str, Any], uname_key: str) -> tuple[bool, str]:
        if not self.is_configured():
            return False, "github_vault_unconfigured"
        uk = str(uname_key or user.get("username") or "").strip().casefold()
        if not uk or uk == "admin" or user.get("role") == "admin":
            return False, "skip_admin"
        rec = _build_vault_record(user, uk)
        lic = rec["license"]
        if not (lic.get("key") or lic.get("deleted_key") or lic.get("deleted_by_admin")):
            return False, "no_key"
        proxy_url = _vault_proxy_url(self.config)
        if proxy_url:
            has_admin = bool(_vault_admin_secret(self.config))
            # If the client has VAULT_ADMIN_SECRET, use admin /vault/push (supports revoke/delete/grant).
            # Otherwise (ordinary APK/PC clients activating VIP/dynamic/issued keys), use /vault/push-user.
            if has_admin:
                endpoint = f"{proxy_url}/vault/push"
                body_obj: dict[str, Any] = {"records": {uk: rec}}
            elif lic.get("deleted_by_admin") or lic.get("revoked"):
                return False, "proxy_admin_secret_missing"
            else:
                endpoint = f"{proxy_url}/vault/push-user"
                body_obj = {"record": rec}
            try:
                resp = http_request(
                    endpoint,
                    method="POST",
                    headers=self._proxy_headers(include_admin=has_admin),
                    json_body=body_obj,
                    timeout=10.0,
                    retries=2,
                )
                if 200 <= int(resp.status) < 300:
                    return True, "proxy_pushed" if has_admin else "proxy_user_pushed"
                return False, f"proxy_push_http_{resp.status}"
            except (NetError, OSError, ValueError, RuntimeError) as exc:
                log_event("KEY_VAULT", f"Proxy vault push error: {exc}", paths=self.config.paths)
                return False, "proxy_push_failed"
        with self._lock:
            for _attempt in range(2):
                try:
                    data, sha = self._fetch_file()
                    recs = data.setdefault("records", {})
                    prev = recs.get(uk) if isinstance(recs.get(uk), dict) else {}
                    if _license_snapshot_timestamp(rec["license"]) >= _license_snapshot_timestamp(prev.get("license")):
                        recs[uk] = rec
                        data["updated_at"] = time.time()
                        ok = self._put_file(data, sha, f"sync: update key for {uk}")
                        if ok:
                            return True, "github_pushed"
                except (NetError, OSError, ValueError, RuntimeError) as exc:
                    log_event("KEY_VAULT", f"GitHub vault push retry error: {exc}", paths=self.config.paths)
        return False, "github_push_failed"

    def push_user_license_async(self, user: dict[str, Any], uname_key: str) -> None:
        if not self.is_configured():
            return
        user_copy = json.loads(json.dumps(user, ensure_ascii=False))
        threading.Thread(
            target=lambda: self.push_user_license(user_copy, uname_key),
            name=f"gh-vault-push-{uname_key[:16]}",
            daemon=True,
        ).start()

    def sync_into_auth_service(
        self,
        auth_service: Any,
        target_username_key: str = "",
        push_all_local: bool = False,
        min_interval_sec: float = 0.0,
        target_email: str = "",
    ) -> tuple[bool, int, str]:
        if not self.is_configured():
            return False, 0, "Chưa cấu hình token kho key GitHub riêng tư."
        now = time.time()
        target_uk = str(target_username_key or "").strip().casefold()
        t_email_arg = str(target_email or "").strip().lower()
        if not t_email_arg and "@" in target_uk:
            t_email_arg = target_uk
        throttle_key = target_uk or t_email_arg or "__all__"
        with self._lock:
            last_at = self._last_pull_by_user.get(throttle_key, 0.0) if throttle_key != "__all__" else self._last_pull_at
            if min_interval_sec > 0 and (now - last_at) < min_interval_sec:
                return True, 0, "Vừa đồng bộ GitHub gần đây."
            if throttle_key == "__all__":
                self._last_pull_at = now
            else:
                self._last_pull_by_user[throttle_key] = now
        proxy_url = _vault_proxy_url(self.config)
        if proxy_url:
            try:
                if (target_uk or t_email_arg) and not push_all_local:
                    t_email = t_email_arg
                    if not t_email and target_uk:
                        with auth_service._lock:
                            tu = (auth_service.load_auth().get("users") or {}).get(target_uk) or {}
                            t_email = str(tu.get("email") or "").strip().lower()
                    resp = http_request(
                        f"{proxy_url}/vault/pull-user",
                        method="POST",
                        headers=self._proxy_headers(include_admin=False),
                        json_body={"username_key": target_uk, "email": t_email},
                        timeout=8.0,
                        retries=1,
                    )
                    if not 200 <= int(resp.status) < 300:
                        return False, 0, f"Lỗi đọc Proxy kho key (HTTP {resp.status})."
                    payload = json.loads(resp.body.decode("utf-8"))
                    rec = payload.get("record")
                    records = [rec] if isinstance(rec, dict) else []
                    remote_by_u = {rec["u"]: rec} if isinstance(rec, dict) and rec.get("u") else {}
                else:
                    if not _vault_admin_secret(self.config):
                        return False, 0, "Chưa cấu hình VAULT_ADMIN_SECRET để đồng bộ toàn bộ qua Proxy."
                    resp = http_request(
                        f"{proxy_url}/vault/pull-all",
                        method="POST",
                        headers=self._proxy_headers(include_admin=True),
                        json_body={},
                        timeout=10.0,
                        retries=1,
                    )
                    if not 200 <= int(resp.status) < 300:
                        return False, 0, f"Lỗi đọc toàn bộ Proxy kho key (HTTP {resp.status})."
                    payload = json.loads(resp.body.decode("utf-8"))
                    remote_by_u = payload.get("records") if isinstance(payload.get("records"), dict) else {}
                    records = [r for r in remote_by_u.values() if isinstance(r, dict)]
            except (NetError, OSError, ValueError, RuntimeError) as exc:
                return False, 0, f"Lỗi kết nối Proxy kho key: {type(exc).__name__}"
            remote_data = {"v": 1, "records": remote_by_u}
            sha = ""
        else:
            try:
                remote_data, sha = self._fetch_file()
            except (NetError, OSError, ValueError, RuntimeError) as exc:
                return False, 0, f"Lỗi đọc kho key GitHub: {type(exc).__name__}"
            records = [r for r in (remote_data.get("records") or {}).values() if isinstance(r, dict)]

        applied = 0
        notes: list[str] = []
        to_push: dict[str, dict[str, Any]] = {}
        with auth_service._lock:
            data = auth_service.load_auth()
            t_email = t_email_arg
            if not t_email and target_uk:
                tu = data.get("users", {}).get(target_uk) or {}
                t_email = str(tu.get("email") or "").strip().lower()
            for rec in records:
                if (target_uk or t_email) and not vault_record_matches_user(rec, target_uk, t_email):
                    continue
                ch, note = apply_vault_record_to_auth_dict(data, rec)
                if ch:
                    applied += 1
                    notes.append(note)
            if applied:
                auth_service.save_auth(data)
                log_event("DATABASE", f"Synced {applied} license(s) from private GitHub vault: {', '.join(notes[:8])}", paths=auth_service.paths)

            if push_all_local:
                remote_by_u = remote_data.get("records") or {}
                for uk, u in (data.get("users") or {}).items():
                    if uk == "admin" or u.get("role") == "admin":
                        continue
                    lic = u.get("license") or {}
                    if not (lic.get("key") or lic.get("deleted_key") or lic.get("deleted_by_admin")):
                        continue
                    rem = remote_by_u.get(uk) if isinstance(remote_by_u.get(uk), dict) else {}
                    if not rem or _license_snapshot_timestamp(lic) > _license_snapshot_timestamp(rem.get("license")):
                        to_push[uk] = _build_vault_record(u, uk)

        pushed = 0
        if to_push:
            if proxy_url and _vault_admin_secret(self.config):
                try:
                    resp = http_request(
                        f"{proxy_url}/vault/push",
                        method="POST",
                        headers=self._proxy_headers(include_admin=True),
                        json_body={"records": to_push},
                        timeout=12.0,
                        retries=1,
                    )
                    if 200 <= int(resp.status) < 300:
                        pushed = len(to_push)
                except (NetError, OSError, ValueError, RuntimeError):
                    pass
                return True, applied, f"Đã đồng bộ kho key qua Proxy (cập nhật {applied}, đẩy lên {pushed})."
            if not proxy_url:
                with self._lock:
                    try:
                        merged_recs = dict(remote_data.get("records") or {})
                        merged_recs.update(to_push)
                        remote_data["records"] = merged_recs
                        remote_data["updated_at"] = time.time()
                        if self._put_file(remote_data, sha, f"sync: upsert {len(to_push)} license record(s)"):
                            pushed = len(to_push)
                    except (NetError, OSError, ValueError, RuntimeError):
                        pass
        lbl = "Proxy" if proxy_url else "GitHub riêng tư"
        return True, applied, f"Đã đồng bộ kho key {lbl} (cập nhật {applied}, đẩy lên {pushed})."

    def can_sync_bot_config(self) -> bool:
        return bool(_vault_token(self.config) or (_vault_proxy_url(self.config) and _vault_admin_secret(self.config)))

    def _fetch_bot_config_direct(self, timeout: float = 8.0) -> tuple[dict[str, Any] | None, str]:
        tok = _vault_token(self.config)
        if not tok:
            return None, ""
        repo = _vault_repo(self.config)
        url = f"{_GITHUB_API_BASE}/repos/{repo}/contents/{DEFAULT_GITHUB_BOT_CONFIG_PATH}"
        resp = http_request(url, method="GET", headers=self._headers(tok), timeout=timeout, retries=1)
        if int(resp.status) == 404:
            return None, ""
        if not 200 <= int(resp.status) < 300:
            raise RuntimeError(f"GitHub bot_config HTTP {resp.status}")
        meta = json.loads(resp.body.decode("utf-8"))
        sha = str(meta.get("sha") or "")
        raw_b64 = str(meta.get("content") or "").replace("\n", "")
        if not raw_b64:
            return None, sha
        decoded = json.loads(base64.b64decode(raw_b64).decode("utf-8"))
        return (decoded if isinstance(decoded, dict) else None), sha

    def push_bot_config(self, bot_cfg: dict[str, Any]) -> tuple[bool, str]:
        """Push Discord Bot Token & channel config into the private GitHub vault repo."""
        proxy_url = _vault_proxy_url(self.config)
        if not self.can_sync_bot_config():
            return (
                False,
                "Chưa cấu hình Admin Secret của Proxy Kho Key (hoặc Fine-grained GitHub Token). "
                "Vào Cài đặt → Admin Secret của Proxy Kho Key rồi bấm Lưu trước khi đồng bộ.",
            )
        payload = {
            "v": 1,
            "updated_at": float(bot_cfg.get("updated_at") or time.time()),
            "updated_by": str(bot_cfg.get("updated_by") or "admin")[:64],
            "bot_token": str(bot_cfg.get("bot_token") or "").strip(),
            "channel_id": str(bot_cfg.get("channel_id") or "").strip(),
            "channels": dict(bot_cfg.get("channels") or {}),
            "admin_mention": str(bot_cfg.get("admin_mention") or "@rukya_ria").strip()[:80],
            "notify_enabled": bool(bot_cfg.get("notify_enabled", True)),
        }
        if proxy_url and _vault_admin_secret(self.config):
            try:
                resp = http_request(
                    f"{proxy_url}/vault/bot-config/push",
                    method="POST",
                    headers=self._proxy_headers(include_admin=True),
                    json_body={"config": payload},
                    timeout=10.0,
                    retries=2,
                )
                if 200 <= int(resp.status) < 300:
                    return True, "Đã đồng bộ Bot Discord lên kho GitHub riêng tư (các máy khác sẽ tự cập nhật)."
                if int(resp.status) == 401:
                    return False, "Admin Secret của Proxy Kho Key không khớp trên Cloudflare Worker (HTTP 401)."
                return False, f"Lỗi đẩy cấu hình Bot qua Proxy (HTTP {resp.status})."
            except (NetError, OSError, ValueError, RuntimeError) as exc:
                return False, f"Lỗi kết nối Proxy khi đồng bộ Bot: {type(exc).__name__}"
        tok = _vault_token(self.config)
        if not tok:
            return False, "Thiếu token kho key GitHub riêng tư."
        with self._lock:
            for _ in range(2):
                try:
                    prev, sha = self._fetch_bot_config_direct()
                    if not payload["bot_token"] and isinstance(prev, dict) and prev.get("bot_token"):
                        payload["bot_token"] = str(prev["bot_token"])
                    repo = _vault_repo(self.config)
                    url = f"{_GITHUB_API_BASE}/repos/{repo}/contents/{DEFAULT_GITHUB_BOT_CONFIG_PATH}"
                    blob = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                    body: dict[str, Any] = {
                        "message": "sync: update discord bot config",
                        "content": base64.b64encode(blob).decode("ascii"),
                    }
                    if sha:
                        body["sha"] = sha
                    resp = http_request(url, method="PUT", headers=self._headers(tok), json_body=body, timeout=10.0, retries=1)
                    if 200 <= int(resp.status) < 300:
                        return True, "Đã đồng bộ Bot Discord trực tiếp lên kho GitHub riêng tư."
                except (NetError, OSError, ValueError, RuntimeError):
                    continue
        return False, "Không đẩy được cấu hình Bot lên GitHub riêng tư."

    def pull_bot_config(self) -> tuple[bool, dict[str, Any] | None, str]:
        """Pull Discord Bot Token & channel config from the private GitHub vault repo."""
        if not self.can_sync_bot_config():
            return False, None, "Chưa cấu hình Admin Secret của Proxy (hoặc GitHub Token) trên máy này."
        proxy_url = _vault_proxy_url(self.config)
        if proxy_url and _vault_admin_secret(self.config):
            try:
                resp = http_request(
                    f"{proxy_url}/vault/bot-config/pull",
                    method="POST",
                    headers=self._proxy_headers(include_admin=True),
                    json_body={},
                    timeout=8.0,
                    retries=1,
                )
                if int(resp.status) == 401:
                    return False, None, "Admin Secret của Proxy Kho Key không khớp (HTTP 401)."
                if not 200 <= int(resp.status) < 300:
                    return False, None, f"Lỗi đọc cấu hình Bot từ Proxy (HTTP {resp.status})."
                data = json.loads(resp.body.decode("utf-8"))
                cfg_obj = data.get("config")
                return True, (cfg_obj if isinstance(cfg_obj, dict) else None), "ok"
            except (NetError, OSError, ValueError, RuntimeError) as exc:
                return False, None, f"Lỗi kết nối Proxy: {type(exc).__name__}"
        try:
            cfg_obj, _ = self._fetch_bot_config_direct()
            return True, cfg_obj, "ok"
        except (NetError, OSError, ValueError, RuntimeError) as exc:
            return False, None, f"Lỗi đọc GitHub bot_config: {type(exc).__name__}"

    def submit_key_request(self, entry: dict[str, Any], is_admin_update: bool = False) -> tuple[bool, str]:
        """Push a key request to the private GitHub vault via Worker proxy (or direct PAT)."""
        if not isinstance(entry, dict) or not entry.get("id") or not entry.get("username"):
            return False, "invalid_request"
        proxy_url = _vault_proxy_url(self.config)
        if proxy_url:
            use_admin = bool(is_admin_update and _vault_admin_secret(self.config))
            ep = f"{proxy_url}/vault/key-requests/update" if use_admin else f"{proxy_url}/vault/key-requests/submit"
            try:
                resp = http_request(
                    ep,
                    method="POST",
                    headers=self._proxy_headers(include_admin=use_admin),
                    json_body={"request": entry},
                    timeout=10.0,
                    retries=2,
                )
                return (200 <= int(resp.status) < 300), f"proxy_kr_http_{resp.status}"
            except (NetError, OSError, ValueError, RuntimeError) as exc:
                log_event("KEY_VAULT", f"Key request proxy submit failed: {exc}", paths=self.config.paths)
                return False, "proxy_kr_failed"
        return False, "proxy_unconfigured"

    def pull_key_requests(self) -> tuple[bool, list[dict[str, Any]], str]:
        """Pull all synced key requests (admin-only via X-Admin-Secret)."""
        if not self.can_sync_bot_config():
            return False, [], "unconfigured"
        proxy_url = _vault_proxy_url(self.config)
        if proxy_url and _vault_admin_secret(self.config):
            try:
                resp = http_request(
                    f"{proxy_url}/vault/key-requests/pull",
                    method="POST",
                    headers=self._proxy_headers(include_admin=True),
                    json_body={},
                    timeout=8.0,
                    retries=1,
                )
                if not 200 <= int(resp.status) < 300:
                    return False, [], f"http_{resp.status}"
                payload = json.loads(resp.body.decode("utf-8"))
                reqs = payload.get("requests")
                return True, ([r for r in reqs if isinstance(r, dict)] if isinstance(reqs, list) else []), "ok"
            except (NetError, OSError, ValueError, RuntimeError):
                return False, [], "pull_failed"
        return False, [], "unconfigured"

    def pull_user_key_request(self, username_key: str, email: str = "") -> tuple[bool, dict[str, Any] | None]:
        """Public per-user lookup for an Admin-issued key request (no admin secret needed)."""
        uk = str(username_key or "").strip().casefold()
        em = str(email or "").strip().lower()
        if not uk and not em:
            return False, None
        proxy_url = _vault_proxy_url(self.config)
        if not proxy_url:
            return False, None
        try:
            resp = http_request(
                f"{proxy_url}/vault/key-requests/pull-user",
                method="POST",
                headers=self._proxy_headers(include_admin=False),
                json_body={"username_key": uk, "email": em},
                timeout=8.0,
                retries=1,
            )
            if not 200 <= int(resp.status) < 300:
                return False, None
            payload = json.loads(resp.body.decode("utf-8"))
            req_obj = payload.get("request")
            return True, (req_obj if isinstance(req_obj, dict) else None)
        except (NetError, OSError, ValueError, RuntimeError):
            return False, None


def apply_bot_config_to_local(
    config: Any,
    remote_cfg: dict[str, Any] | None,
    discord_client: Any = None,
    discord_gateway: Any = None,
    force: bool = False,
) -> bool:
    """Apply a newer synced Discord Bot config locally and reconnect Gateway if token changed."""
    if not isinstance(remote_cfg, dict):
        return False
    remote_ts = float(remote_cfg.get("updated_at") or 0.0)
    local_ts = float(config.get("discord_bot_config_updated_at") or 0.0)
    remote_tok = str(remote_cfg.get("bot_token") or "").strip()
    local_tok = str(config.get_secret("discord_bot_token") or "").strip()
    token_diff = bool(remote_tok and remote_tok.count(".") == 2 and remote_tok != local_tok)
    if not force and remote_ts <= local_ts and not token_diff:
        return False

    changes: dict[str, Any] = {}
    if remote_tok and remote_tok.count(".") == 2:
        changes["discord_bot_token"] = remote_tok
    if remote_cfg.get("channel_id"):
        changes["discord_channel_id"] = str(remote_cfg["channel_id"]).strip()
    if isinstance(remote_cfg.get("channels"), dict) and remote_cfg["channels"]:
        cur_dc = dict(config.get("discord_channels") or {})
        for k, v in remote_cfg["channels"].items():
            if str(v or "").strip():
                cur_dc[str(k)] = str(v).strip()
        changes["discord_channels"] = cur_dc
    if remote_cfg.get("admin_mention"):
        changes["discord_admin_mention"] = str(remote_cfg["admin_mention"]).strip()[:80]
    if "notify_enabled" in remote_cfg:
        changes["discord_notify_enabled"] = bool(remote_cfg["notify_enabled"])
    changes["discord_bot_config_updated_at"] = max(remote_ts, local_ts)
    config.update(changes)
    if token_diff:
        if discord_client is not None and hasattr(discord_client, "clear_token_cache"):
            discord_client.clear_token_cache()
        if discord_gateway is not None and hasattr(discord_gateway, "request_reconnect"):
            discord_gateway.request_reconnect()
        log_event("DISCORD", "Synced updated Discord Bot Token from private GitHub vault; reconnecting", paths=config.paths)
    return True


class MultiKeyVault:
    """Fan-out coordinator pairing Discord `#kho-key` and the private GitHub Key Vault."""

    def __init__(self, discord_vault: Any = None, github_vault: GitHubKeyVault | None = None) -> None:
        self.discord_vault = discord_vault
        self.github_vault = github_vault
        self._pending_lock = threading.Lock()
        self._pending_pushes: dict[str, dict[str, Any]] = {}

    def ensure_channel(self, force_create: bool = False) -> str:
        if self.discord_vault is not None:
            return str(self.discord_vault.ensure_channel(force_create=force_create) or "")
        return ""

    def _enqueue_pending(self, user: dict[str, Any], uname_key: str) -> None:
        uk = str(uname_key or user.get("username") or "").strip().casefold()
        if not uk or uk == "admin" or user.get("role") == "admin":
            return
        try:
            u_copy = json.loads(json.dumps(user, ensure_ascii=False))
        except (TypeError, ValueError):
            return
        with self._pending_lock:
            self._pending_pushes[uk] = u_copy

    def flush_pending(self) -> int:
        """Retry any queued license pushes that failed while offline."""
        with self._pending_lock:
            items = list(self._pending_pushes.items())
        flushed = 0
        for uk, user_copy in items:
            ok_any, _ = self.push_user_license(user_copy, uk)
            if ok_any:
                flushed += 1
                with self._pending_lock:
                    if self._pending_pushes.get(uk) is user_copy:
                        self._pending_pushes.pop(uk, None)
        return flushed

    def push_user_license(self, user: dict[str, Any], uname_key: str) -> tuple[bool, str]:
        results: list[str] = []
        any_ok = False
        gh_ok = True
        if self.discord_vault is not None:
            ok_d, msg_d = self.discord_vault.push_user_license(user, uname_key)
            any_ok = any_ok or ok_d
            results.append(f"discord={msg_d}")
        if self.github_vault is not None and self.github_vault.is_configured():
            ok_g, msg_g = self.github_vault.push_user_license(user, uname_key)
            gh_ok = ok_g
            any_ok = any_ok or ok_g
            results.append(f"github={msg_g}")
        if not any_ok or (self.github_vault is not None and self.github_vault.is_configured() and not gh_ok):
            self._enqueue_pending(user, uname_key)
        return any_ok, ", ".join(results) or "no_vault"

    def push_user_license_async(self, user: dict[str, Any], uname_key: str) -> None:
        try:
            u_copy = json.loads(json.dumps(user, ensure_ascii=False))
        except (TypeError, ValueError):
            return
        uk = str(uname_key or u_copy.get("username") or "").strip().casefold()
        if not uk or uk == "admin" or u_copy.get("role") == "admin":
            return

        def _worker() -> None:
            self.push_user_license(u_copy, uk)

        threading.Thread(target=_worker, name=f"kv-push-{uk[:16]}", daemon=True).start()

    def submit_key_request_async(self, entry: dict[str, Any], is_admin_update: bool = False) -> None:
        if self.github_vault is None or not self.github_vault.is_configured():
            return
        try:
            e_copy = json.loads(json.dumps(entry, ensure_ascii=False))
        except (TypeError, ValueError):
            return
        threading.Thread(
            target=lambda: self.github_vault.submit_key_request(e_copy, is_admin_update=is_admin_update),
            name=f"kr-push-{str(e_copy.get('id') or '')[:8]}",
            daemon=True,
        ).start()

    def pull_key_requests_into_auth(
        self,
        auth_service: Any,
        notify_discord: Any = None,
    ) -> int:
        if self.github_vault is None or not self.github_vault.can_sync_bot_config():
            return 0
        ok, remote_reqs, _ = self.github_vault.pull_key_requests()
        if not ok or not remote_reqs:
            return 0
        newly_added: list[dict[str, Any]] = []
        changed = 0
        with auth_service._lock:
            data = auth_service.load_auth()
            local_list = data.setdefault("key_requests", [])
            by_id = {str(item.get("id") or "").upper(): item for item in local_list if isinstance(item, dict)}
            for r in remote_reqs:
                rid = str(r.get("id") or "").strip().upper()
                if not rid or not r.get("username"):
                    continue
                cur = by_id.get(rid)
                r_ts = float(r.get("updated_at") or r.get("created_at") or 0)
                if cur is None:
                    local_list.insert(0, r)
                    by_id[rid] = r
                    changed += 1
                    if str(r.get("status") or "pending") == "pending":
                        newly_added.append(r)
                elif r_ts > float(cur.get("updated_at") or cur.get("created_at") or 0):
                    cur.update(r)
                    changed += 1
            if changed:
                local_list.sort(key=lambda x: float(x.get("created_at") or 0), reverse=True)
                del local_list[100:]
                auth_service.save_auth(data)
        if notify_discord is not None:
            for item in newly_added:
                try:
                    notify_discord("key_request", {"entry": item})
                except Exception:
                    pass
        return changed

    def pull_user_issued_key_into_auth(
        self,
        auth_service: Any,
        uname_key: str,
        target_email: str = "",
    ) -> bool:
        """Pull a user's own Admin-created key request from the Worker and attach pending_activation."""
        if self.github_vault is None:
            return False
        ok, req_obj = self.github_vault.pull_user_key_request(uname_key, target_email)
        if not ok or not isinstance(req_obj, dict):
            return False
        issued_key = str(req_obj.get("issued_key") or "").strip()
        if req_obj.get("status") != "created" or not issued_key:
            return False
        now = time.time()
        hrs = req_obj.get("hours")
        permanent = hrs is not None and float(hrs) == 0.0
        dur_sec = 0 if permanent else max(60, int(round(float(hrs or 24) * 3600)))
        r_ts = float(req_obj.get("updated_at") or req_obj.get("created_at") or now)
        with auth_service._lock:
            data = auth_service.load_auth()
            user = data.get("users", {}).get(uname_key)
            if not user or user.get("role") == "admin":
                return False
            cur_lic = user.get("license") or {}
            # Skip if already active with same key or deleted more recently by Admin.
            if cur_lic.get("deleted_by_admin") and float(cur_lic.get("deleted_at") or 0) >= r_ts:
                return False
            if str(cur_lic.get("key") or "").upper() == issued_key.upper() and (
                cur_lic.get("bound_device_id") or cur_lic.get("pending_activation")
            ):
                return False
            data.setdefault("issued_keys", {}).setdefault(
                issued_key.upper(),
                {
                    "key": issued_key,
                    "key_type": "signed",
                    "target_user": str(req_obj.get("username") or user.get("username") or uname_key),
                    "hours": hrs,
                    "duration_seconds": dur_sec,
                    "permanent": permanent,
                    "created_at": float(req_obj.get("created_at") or now),
                    "status": "issued",
                    "bound_device_id": "",
                    "bound_device_summary": "",
                    "activated_at": 0,
                    "expires_at": 0,
                    "paused_remaining_seconds": 0,
                    "max_devices": 1,
                    "revoked": False,
                    "request_id": str(req_obj.get("id") or ""),
                    "updated_at": r_ts,
                },
            )
            user["license"] = {
                "key": issued_key,
                "key_type": "signed",
                "pending_activation": True,
                "permanent": permanent,
                "duration_seconds": dur_sec,
                "revoked": False,
                "updated_at": r_ts,
            }
            user["updated_at"] = max(float(user.get("updated_at") or 0), r_ts)
            # Also mirror into local key_requests list so latest_key_request updates cleanly.
            reqs = data.setdefault("key_requests", [])
            rid = str(req_obj.get("id") or "").upper()
            existing = next((r for r in reqs if str(r.get("id") or "").upper() == rid), None)
            if existing is not None:
                existing.update(req_obj)
            elif rid:
                reqs.insert(0, req_obj)
            auth_service.save_auth(data)
            return True

    def sync_into_auth_service(
        self,
        auth_service: Any,
        target_username_key: str = "",
        push_all_local: bool = False,
        min_interval_sec: float = 0.0,
        target_email: str = "",
    ) -> tuple[bool, int, str]:
        total_applied = 0
        any_ok = False
        msgs: list[str] = []
        if self.discord_vault is not None:
            ok_d, n_d, m_d = self.discord_vault.sync_into_auth_service(
                auth_service,
                target_username_key=target_username_key,
                push_all_local=push_all_local,
                min_interval_sec=min_interval_sec,
                target_email=target_email,
            )
            any_ok = any_ok or ok_d
            total_applied += n_d
            if m_d:
                msgs.append(m_d)
        if self.github_vault is not None and self.github_vault.is_configured():
            ok_g, n_g, m_g = self.github_vault.sync_into_auth_service(
                auth_service,
                target_username_key=target_username_key,
                push_all_local=push_all_local,
                min_interval_sec=min_interval_sec,
                target_email=target_email,
            )
            any_ok = any_ok or ok_g
            total_applied += n_g
            if m_g:
                msgs.append(m_g)
        return any_ok, total_applied, " | ".join(msgs) or "Chưa có kho key nào hoạt động."


class KeyVaultSyncLoop:
    """Continuous background sync loop pushing/pulling license state across GitHub & Discord vaults."""

    def __init__(
        self,
        key_vault: MultiKeyVault,
        auth_service: Any,
        interval_seconds: float = 45.0,
        discord_client: Any = None,
        discord_gateway: Any = None,
    ) -> None:
        self.key_vault = key_vault
        self.auth_service = auth_service
        self.interval_seconds = max(15.0, float(interval_seconds))
        self.discord_client = discord_client
        self.discord_gateway = discord_gateway
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="key-vault-sync-loop", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    def _run(self) -> None:
        if self._stop.wait(4.0):
            return
        while not self._stop.is_set():
            try:
                self.key_vault.flush_pending()
                gh = self.key_vault.github_vault
                can_push_all = bool(
                    gh is not None
                    and (_vault_token(gh.config) or _vault_admin_secret(gh.config))
                )
                self.key_vault.sync_into_auth_service(
                    self.auth_service,
                    push_all_local=can_push_all,
                    min_interval_sec=0.0,
                )
                if gh is not None and gh.can_sync_bot_config():
                    ok_bc, rem_cfg, _ = gh.pull_bot_config()
                    if ok_bc and rem_cfg:
                        apply_bot_config_to_local(
                            gh.config,
                            rem_cfg,
                            discord_client=self.discord_client,
                            discord_gateway=self.discord_gateway,
                        )
                    self.key_vault.pull_key_requests_into_auth(
                        self.auth_service,
                        notify_discord=getattr(self.auth_service, "_notify_discord", None),
                    )
            except Exception as exc:
                try:
                    log_event("KEY_VAULT", f"Continuous sync loop warning: {exc}", paths=self.auth_service.paths)
                except Exception:
                    pass
            self._stop.wait(self.interval_seconds)
