"""Stable host device fingerprinting preserving exact v2.0.2 algorithm compatibility.

IMPORTANT: Changing ``stable_host_device_id`` algorithm invalidates existing bound user licenses.
The exact input assembly and SHA-256 truncation from v2.0.2 must remain unchanged.
"""

from __future__ import annotations

import hashlib
import os
import platform
import re
import secrets
import socket
import threading
from pathlib import Path
from typing import Any

from ..utils.net import local_ipv4_addresses
from ..utils.paths import AppPaths, get_paths

_CLIENT_IP_CTX = threading.local()


def set_client_ip(ip: str) -> None:
    """Store request client IP on thread-local context for device logging."""
    _CLIENT_IP_CTX.ip = str(ip or "")


def get_client_ip() -> str:
    return str(getattr(_CLIENT_IP_CTX, "ip", "") or "")


def is_mobile_request(user_agent: str = "", explicit_flag: bool = False) -> bool:
    """Detect mobile user agents or explicit client hints."""
    if explicit_flag:
        return True
    ua = str(user_agent or "").lower()
    return any(tok in ua for tok in ("android", "iphone", "ipad", "ipod", "mobile"))


def stable_host_device_id(paths: AppPaths | None = None) -> str:
    """Return persistent 16-char uppercase hex device ID identical to v2.0.2 ``_stable_host_device_id``."""
    p = paths or get_paths()
    try:
        if p.device_id_file.exists():
            saved = re.sub(r"[^A-Za-z0-9_-]", "", p.device_id_file.read_text(encoding="utf-8").strip())[:48].upper()
            if len(saved) >= 10:
                return saved
    except OSError:
        pass

    parts = [socket.gethostname() or "host", platform.machine() or "arch", platform.system() or "sys"]
    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as k:
                mguid, _ = winreg.QueryValueEx(k, "MachineGuid")
                if mguid:
                    parts.append(str(mguid))
        except OSError:
            pass
    else:
        android_id = re.sub(r"[^A-Za-z0-9_-]", "", str(os.environ.get("ONLUYEN_ANDROID_ID") or "")).strip()
        if len(android_id) >= 6 and android_id.lower() != "9774d56d682e549c":
            parts.append(f"android:{android_id}")
        else:
            for mp in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
                try:
                    val = Path(mp).read_text(encoding="utf-8").strip()
                    if val:
                        parts.append(val)
                        break
                except OSError:
                    pass
        parts.append(str(os.environ.get("PREFIX") or os.getenv("USER") or ""))

    if len(parts) <= 3:
        parts.append(secrets.token_hex(8))

    hw_id = hashlib.sha256("|".join(parts).encode("utf-8", errors="replace")).hexdigest()[:16].upper()
    try:
        p.device_id_file.parent.mkdir(parents=True, exist_ok=True)
        p.device_id_file.write_text(hw_id, encoding="utf-8")
    except OSError:
        pass
    return hw_id


def get_device_info(
    client_device_id: str = "",
    user_agent: str = "",
    client_mobile: bool = False,
    client_ip: str = "",
    paths: AppPaths | None = None,
) -> dict[str, Any]:
    """Assemble device metadata dictionary used for session and license binding."""
    hostname = socket.gethostname() or "unknown-pc"
    win_user = os.getenv("USERNAME") or os.getenv("USER") or "user"
    os_name = platform.platform()
    machine = platform.machine() or "unknown"
    hw_id = stable_host_device_id(paths=paths)
    clean_cid = re.sub(r"[^A-Za-z0-9_-]", "", str(client_device_id or ""))[:48].upper()
    device_id = clean_cid if len(clean_cid) >= 6 else hw_id
    ips = local_ipv4_addresses()
    ctx_ip = get_client_ip()
    raw_ip = re.sub(r"\s+", " ", str(client_ip or ctx_ip or "")).strip()
    clean_ip = raw_ip.split(",")[0].strip()[:64]
    local_ip = clean_ip or (ips[0] if ips else "127.0.0.1")
    is_mobile = is_mobile_request(user_agent, client_mobile)
    label_host = ("WebClient-" + device_id[:8]) if clean_cid else hostname
    return {
        "hostname": label_host,
        "win_user": win_user,
        "os": os_name,
        "machine": machine,
        "mac": hw_id[:12],
        "local_ip": local_ip,
        "device_id": device_id,
        "hw_device_id": hw_id,
        "is_mobile": is_mobile,
        "summary": f"{label_host} ({os_name[:50]}) · ID: {device_id}",
    }
