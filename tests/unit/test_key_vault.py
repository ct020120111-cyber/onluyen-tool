"""Unit tests for Discord Bot Key Vault (`#kho-key` / `luukey`) cross-device license sync."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from onluyen.auth.users import AuthService
from onluyen.config import ConfigStore
from onluyen.discord.channels import ChannelMessenger, DiscordRestClient, DiscordStateStore
from onluyen.discord.key_vault import (
    KEY_VAULT_CATEGORY,
    KEY_VAULT_DEFAULT_NAME,
    DiscordKeyVault,
    _build_vault_embed,
    _build_vault_record,
    _parse_vault_message,
    apply_vault_record_to_auth_dict,
)
from onluyen.utils.paths import build_paths


class _FakeDiscordClient(DiscordRestClient):
    def __init__(self, config: ConfigStore) -> None:
        super().__init__(config=config)
        self.channels: list[dict[str, Any]] = []
        self.messages: dict[str, list[dict[str, Any]]] = {}
        self.calls: list[tuple[str, str]] = []
        self._seq = 100

    def token(self) -> str:
        return "MTIzNDU2.fake.token"

    def guild_ids(self, token: str = "") -> list[str]:
        return ["999000111222333"]

    def request(
        self,
        method: str,
        path: str,
        payload: Any = None,
        bot_token: str = "",
        timeout: float = 12.0,
    ) -> Any:
        self.calls.append((method, path))
        if method == "GET" and path.endswith("/channels"):
            return list(self.channels)
        if method == "POST" and path.endswith("/channels"):
            self._seq += 1
            cid = f"55500000000000{self._seq}"
            ch = {"id": cid, "type": 0, "name": payload["name"], "topic": payload.get("topic", "")}
            self.channels.append(ch)
            self.messages[cid] = []
            return ch
        if "/messages" in path:
            parts = path.split("?")[0].split("/")
            cid = parts[2]
            msgs = self.messages.setdefault(cid, [])
            if method == "GET":
                return list(msgs)
            if method == "POST":
                self._seq += 1
                mid = f"77700000000000{self._seq}"
                m = {"id": mid, "author": {"id": "123456", "bot": True}, **(payload or {})}
                msgs.insert(0, m)
                return m
            if method == "PATCH":
                mid = parts[4]
                for m in msgs:
                    if m["id"] == mid:
                        m.update(payload or {})
                        return m
                return {}
            if method == "DELETE":
                mid = parts[4]
                self.messages[cid] = [m for m in msgs if m["id"] != mid]
                return {}
        return {}


def test_key_vault_auto_creates_channel_and_syncs_across_devices(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("ONLUYEN_DISABLE_DISCORD", raising=False)

    # Device A creates/activates a key -> pushes to Discord #kho-key
    paths_a = build_paths(root=tmp_path / "device_a")
    cfg_a = ConfigStore(paths=paths_a)
    auth_a = AuthService(config=cfg_a, paths=paths_a)
    client = _FakeDiscordClient(cfg_a)
    messenger_a = ChannelMessenger(client, DiscordStateStore(paths_a))
    vault_a = DiscordKeyVault(client, messenger_a)
    auth_a.set_key_vault(vault_a)

    ok_r, _, reg_a = auth_a.register_user("alice", "Secret!123", client_device_id="DEV-AAA")
    assert ok_r and reg_a
    vip_key = (cfg_a.get_secret("vip_keys") or ["VIP-RUKYA-2026"])[0]
    ok_k, _, lic_a = auth_a.activate_license_key(reg_a["token"], vip_key, client_device_id="DEV-AAA")
    assert ok_k and lic_a["active"]

    data_a = auth_a.load_auth()
    ok_p, _ = vault_a.push_user_license(data_a["users"]["alice"], "alice")
    assert ok_p is True
    assert any(ch["name"] == KEY_VAULT_DEFAULT_NAME for ch in client.channels)
    vault_cid = cfg_a.get("discord_channels")[KEY_VAULT_CATEGORY]
    assert vault_cid

    # Ensure password never appears inside the Discord embed
    raw_msg = json.dumps(client.messages[vault_cid], ensure_ascii=False)
    assert "Secret!123" not in raw_msg
    assert vip_key in raw_msg

    # Device B has a fresh SQLite DB where alice exists WITHOUT her key -> pulls from #kho-key
    paths_b = build_paths(root=tmp_path / "device_b")
    cfg_b = ConfigStore(paths=paths_b)
    client_b = _FakeDiscordClient(cfg_b)
    client_b.channels = client.channels
    client_b.messages = client.messages
    messenger_b = ChannelMessenger(client_b, DiscordStateStore(paths_b))
    vault_b = DiscordKeyVault(client_b, messenger_b)
    auth_b = AuthService(config=cfg_b, paths=paths_b)
    auth_b.set_key_vault(vault_b)

    ok_rb, _, reg_b = auth_b.register_user("alice", "Secret!123", client_device_id="DEV-BBB")
    assert ok_rb and reg_b
    # Key is restored immediately on registration (no key loss on new device/fresh DB).
    assert reg_b["license"]["key"] == vip_key
    ok_sync, _, _ = vault_b.sync_into_auth_service(auth_b, target_username_key="alice")
    assert ok_sync

    user_b = auth_b.load_auth()["users"]["alice"]
    assert user_b["license"]["key"] == vip_key
    assert user_b["license"]["bound_device_id"] == "DEV-AAA"


def test_key_vault_parse_and_admin_deletion_precedence():
    now = time.time()
    user = {
        "username": "bob",
        "email": "bob@example.com",
        "status": "active",
        "license": {
            "key": "KEY-123",
            "key_type": "issued",
            "permanent": False,
            "activated_at": now - 100,
            "expires_at": now + 3600,
            "bound_device_id": "DEV-1",
            "updated_at": now,
        },
    }
    rec = _build_vault_record(user, "bob")
    emb = _build_vault_embed(rec)
    parsed = _parse_vault_message({"embeds": emb["embeds"]})
    assert parsed is not None and parsed["u"] == "bob" and parsed["license"]["key"] == "KEY-123"

    # Local DB has active key, remote vault has newer Admin deletion -> deletion wins
    local = {"users": {"bob": dict(user)}, "used_keys": {}}
    del_rec = {
        "v": 1,
        "u": "bob",
        "username": "bob",
        "email": "bob@example.com",
        "license": {
            "key": "",
            "deleted_key": "KEY-123",
            "deleted_by_admin": True,
            "delete_reason": "Vi phạm",
            "revoked": True,
            "updated_at": now + 10,
        },
        "updated_at": now + 10,
    }
    changed, note = apply_vault_record_to_auth_dict(local, del_rec)
    assert changed is True and "vault_sync:bob" in note
    assert local["users"]["bob"]["license"]["deleted_by_admin"] is True


def test_resolve_user_key_matches_google_fields():
    from onluyen.auth.licenses import resolve_user_key

    data = {
        "users": {
            "ct02012011": {
                "username": "ct02012011",
                "email": "ct02012011@gmail.com",
                "google_sub": "10998877665544",
                "google_name": "Nguyen Van A",
            }
        }
    }
    assert resolve_user_key(data, "ct02012011") == "ct02012011"
    assert resolve_user_key(data, "ct02012011@gmail.com") == "ct02012011"
    assert resolve_user_key(data, "CT02012011@GMAIL.COM") == "ct02012011"
    assert resolve_user_key(data, "10998877665544") == "ct02012011"
    assert resolve_user_key(data, "Nguyen Van A") == "ct02012011"
    assert resolve_user_key(data, "nonexistent") == ""


def test_github_key_vault_and_multi_vault_round_trip(tmp_path: Path, monkeypatch):
    import base64
    from types import SimpleNamespace
    import onluyen.auth.github_key_vault as gkv_mod

    monkeypatch.setenv("ONLUYEN_KEY_VAULT_GITHUB_TOKEN", "ghp_test_token_only")
    store: dict[str, Any] = {"sha": "sha1", "data": {"v": 1, "updated_at": 0, "records": {}}}

    def fake_http(url: str, method: str = "GET", headers=None, json_body=None, timeout=8.0, retries=1):
        assert "ct020120111-cyber/onluyen-key-vault" in url
        if method == "GET":
            raw = base64.b64encode(json.dumps(store["data"]).encode("utf-8")).decode("ascii")
            body = json.dumps({"sha": store["sha"], "content": raw}).encode("utf-8")
            return SimpleNamespace(status=200, body=body)
        if method == "PUT":
            decoded = json.loads(base64.b64decode(json_body["content"]).decode("utf-8"))
            store["data"] = decoded
            store["sha"] = "sha2"
            return SimpleNamespace(status=200, body=b"{}")
        return SimpleNamespace(status=404, body=b"{}")

    monkeypatch.setattr(gkv_mod, "http_request", fake_http)

    paths = build_paths(root=tmp_path / "ghv")
    cfg = ConfigStore(paths=paths)
    auth = AuthService(config=cfg, paths=paths)
    gh_vault = gkv_mod.GitHubKeyVault(cfg)
    monkeypatch.setattr(gh_vault, "push_user_license_async", lambda u, k: gh_vault.push_user_license(u, k))
    multi = gkv_mod.MultiKeyVault(discord_vault=None, github_vault=gh_vault)
    auth.set_key_vault(multi)

    ok_r, _, reg = auth.register_user("guser", "Pass!1234", email="guser@gmail.com", client_device_id="DEV-1")
    assert ok_r
    ok_k, _, _ = auth.request_license_key(reg["token"], client_device_id="DEV-1")
    assert ok_k
    reqs = auth.load_auth()["key_requests"]
    req_id = reqs[0]["id"]
    ok_c, _, entry = auth.create_key_for_request(req_id, 24.0)
    assert ok_c and entry["issued_key"]
    assert "guser" in store["data"]["records"]
    assert store["data"]["records"]["guser"]["license"]["key"] == entry["issued_key"]

    # Pending key should auto-activate live on user session poll
    sess = auth.get_session_info(reg["token"], client_device_id="DEV-1")
    assert sess is not None
    assert sess["license"]["active"] is True
    assert sess["license"]["key"] == entry["issued_key"]


def test_delete_empty_accounts_allows_finished_empty_slots_and_updates_count(tmp_path: Path):
    from onluyen.core.account_worker import AccountRegistry

    paths = build_paths(root=tmp_path / "del_empty")
    cfg = ConfigStore(paths=paths)
    cfg.update({"account_count": 0})
    mgr = AccountRegistry(config=cfg)
    assert mgr.list_accounts() == []
    a1 = mgr.add_account()
    a2 = mgr.add_account()
    a1.state = "finished"
    a1.username = "  "
    a1.password = ""
    a1.display_name = ""
    a2.state = "stopped"
    a2.username = "real@edu.vn"
    a2.password = "pw"

    deleted = mgr.delete_accounts(empty_only=True)
    assert deleted == [a1.number]
    assert cfg.get("account_count") == 1
    assert [a.number for a in mgr.list_accounts()] == [a2.number]


def test_github_key_vault_proxy_mode(tmp_path: Path, monkeypatch):
    from types import SimpleNamespace
    import onluyen.auth.github_key_vault as gkv_mod

    monkeypatch.setenv("ONLUYEN_KEY_VAULT_PROXY_URL", "https://proxy.example.workers.dev")
    monkeypatch.setenv("ONLUYEN_KEY_VAULT_ADMIN_SECRET", "adm_secret_123")
    monkeypatch.delenv("ONLUYEN_KEY_VAULT_GITHUB_TOKEN", raising=False)
    calls: list[tuple[str, dict[str, str], dict[str, Any]]] = []
    remote_store: dict[str, Any] = {}

    def fake_http(url: str, method: str = "GET", headers=None, json_body=None, timeout=8.0, retries=1):
        calls.append((url, dict(headers or {}), dict(json_body or {})))
        if url.endswith("/vault/push"):
            assert (headers or {}).get("X-Admin-Secret") == "adm_secret_123"
            remote_store.update(json_body["records"])
            return SimpleNamespace(status=200, body=b'{"ok":true}')
        if url.endswith("/vault/pull-user"):
            assert "X-Admin-Secret" not in (headers or {})
            uk = json_body["username_key"]
            return SimpleNamespace(status=200, body=json.dumps({"ok": True, "record": remote_store.get(uk)}).encode("utf-8"))
        return SimpleNamespace(status=404, body=b"{}")

    monkeypatch.setattr(gkv_mod, "http_request", fake_http)
    paths = build_paths(root=tmp_path / "proxy")
    cfg = ConfigStore(paths=paths)
    auth = AuthService(config=cfg, paths=paths)
    gv = gkv_mod.GitHubKeyVault(cfg)
    assert gv.is_configured() and gv.using_proxy()

    ok_p, msg_p = gv.push_user_license(
        {"username": "pxuser", "email": "px@gmail.com", "license": {"key": "KEY-PX", "key_type": "issued", "expires_at": time.time() + 3600, "updated_at": time.time()}},
        "pxuser",
    )
    assert ok_p and msg_p == "proxy_pushed"

    auth.register_user("pxuser", "Secret!123", email="px@gmail.com", client_device_id="DEV-X")
    ok_s, applied, _ = gv.sync_into_auth_service(auth, target_username_key="pxuser")
    assert ok_s and applied == 1
    assert auth.load_auth()["users"]["pxuser"]["license"]["key"] == "KEY-PX"


def test_google_login_and_register_restore_email_keyed_vault_record(tmp_path: Path, monkeypatch):
    from types import SimpleNamespace
    import onluyen.auth.github_key_vault as gkv_mod
    from onluyen.auth.google_oauth import perform_google_login

    # Simulate client device (no VAULT_ADMIN_SECRET, only public Worker proxy URL)
    monkeypatch.setenv("ONLUYEN_KEY_VAULT_PROXY_URL", "https://proxy.example.workers.dev")
    monkeypatch.delenv("ONLUYEN_KEY_VAULT_ADMIN_SECRET", raising=False)
    monkeypatch.delenv("ONLUYEN_KEY_VAULT_GITHUB_TOKEN", raising=False)

    # Real production vault shape: record stored under full email with empty `email` field!
    vault_records = {
        "ct02012011@gmail.com": {
            "v": 1,
            "u": "ct02012011@gmail.com",
            "username": "ct02012011@gmail.com",
            "email": "",
            "status": "active",
            "license": {
                "key": "VIP-GOOGLE-SYNC",
                "key_type": "vip",
                "permanent": True,
                "activated_at": time.time() - 500,
                "activated_at_str": "10:00:00 22/12/2026",
                "expires_at": 0,
                "expires_at_str": "Vĩnh viễn [VIP]",
                "bound_device_id": "",
                "revoked": False,
                "deleted_by_admin": False,
                "updated_at": time.time() - 10,
            },
            "updated_at": time.time() - 10,
        }
    }

    def fake_http(url: str, method: str = "GET", headers=None, json_body=None, timeout=8.0, retries=1):
        if url.endswith("/vault/pull-user"):
            uk = (json_body.get("username_key") or "").lower()
            em = (json_body.get("email") or "").lower()
            hit = vault_records.get(uk) or vault_records.get(em)
            return SimpleNamespace(status=200, body=json.dumps({"ok": True, "record": hit}).encode("utf-8"))
        if url.endswith("/vault/push-user"):
            rec = (json_body or {}).get("record") or {}
            if rec.get("u"):
                vault_records[rec["u"]] = rec
            return SimpleNamespace(status=200, body=json.dumps({"ok": True, "pushed": 1}).encode("utf-8"))
        # Must NOT require pull-all on a client device!
        raise AssertionError(f"Unexpected proxy call: {url}")

    monkeypatch.setattr(gkv_mod, "http_request", fake_http)

    # 1. Brand-new Google OAuth login on a fresh DB (creates username `ct02012011` from email)
    paths_g = build_paths(root=tmp_path / "fresh_google")
    cfg_g = ConfigStore(paths=paths_g)
    auth_g = AuthService(config=cfg_g, paths=paths_g)
    gv_g = gkv_mod.GitHubKeyVault(cfg_g)
    auth_g.set_key_vault(gkv_mod.MultiKeyVault(discord_vault=None, github_vault=gv_g))

    ok_g, _, res_g = perform_google_login(
        auth_g,
        google_sub="sub-999",
        email="ct02012011@gmail.com",
        name="CT User",
        client_device_id="ANDROID-1",
    )
    assert ok_g and res_g
    assert res_g["license"]["key"] == "VIP-GOOGLE-SYNC"
    assert res_g["license"]["active"] is True

    # 2. Brand-new local registration with matching email on a fresh DB
    paths_r = build_paths(root=tmp_path / "fresh_reg")
    cfg_r = ConfigStore(paths=paths_r)
    auth_r = AuthService(config=cfg_r, paths=paths_r)
    gv_r = gkv_mod.GitHubKeyVault(cfg_r)
    auth_r.set_key_vault(gkv_mod.MultiKeyVault(discord_vault=None, github_vault=gv_r))

    ok_r, _, res_r = auth_r.register_user(
        "ct02012011",
        "Pass!1234",
        email="ct02012011@gmail.com",
        client_device_id="PC-1",
    )
    assert ok_r and res_r
    assert res_r["license"]["key"] == "VIP-GOOGLE-SYNC"
    assert res_r["license"]["active"] is True

    # 3. Existing local user whose username IS the email (with empty `email` field) must NOT duplicate on Google login
    paths_l = build_paths(root=tmp_path / "link_email_user")
    cfg_l = ConfigStore(paths=paths_l)
    auth_l = AuthService(config=cfg_l, paths=paths_l)
    auth_l.set_key_vault(gkv_mod.MultiKeyVault(discord_vault=None, github_vault=gkv_mod.GitHubKeyVault(cfg_l)))
    ok_seed, _, _ = auth_l.register_user("ct02012011@gmail.com", "Old!1234", email="", client_device_id="PC-2")
    assert ok_seed
    ok_link, _, res_link = perform_google_login(
        auth_l,
        google_sub="sub-888",
        email="ct02012011@gmail.com",
        client_device_id="PC-2",
    )
    assert ok_link and res_link
    assert res_link["username_key"] == "ct02012011@gmail.com"
    assert res_link["license"]["key"] == "VIP-GOOGLE-SYNC"
    assert len(auth_l.load_auth()["users"]) == 2  # admin + single linked user (no duplicate)


def test_per_user_cooldown_does_not_block_new_account_pull(tmp_path: Path, monkeypatch):
    from types import SimpleNamespace
    import onluyen.auth.github_key_vault as gkv_mod

    monkeypatch.setenv("ONLUYEN_KEY_VAULT_PROXY_URL", "https://proxy.example.workers.dev")
    monkeypatch.delenv("ONLUYEN_KEY_VAULT_ADMIN_SECRET", raising=False)
    monkeypatch.delenv("ONLUYEN_KEY_VAULT_GITHUB_TOKEN", raising=False)

    pulled = []

    def fake_http(url: str, method: str = "GET", headers=None, json_body=None, timeout=8.0, retries=1):
        pulled.append(json_body.get("username_key"))
        return SimpleNamespace(status=200, body=b'{"ok":true,"record":null}')

    monkeypatch.setattr(gkv_mod, "http_request", fake_http)
    paths = build_paths(root=tmp_path / "cooldown")
    cfg = ConfigStore(paths=paths)
    auth = AuthService(config=cfg, paths=paths)
    gv = gkv_mod.GitHubKeyVault(cfg)

    gv.sync_into_auth_service(auth, target_username_key="user_a", min_interval_sec=60.0)
    gv.sync_into_auth_service(auth, target_username_key="user_a", min_interval_sec=60.0)  # throttled
    gv.sync_into_auth_service(auth, target_username_key="user_b", min_interval_sec=60.0)  # NOT throttled
    assert pulled == ["user_a", "user_b"]



