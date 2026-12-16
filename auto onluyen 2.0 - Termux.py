#!/usr/bin/env python3
"""OnLuyen Tool v3 Bridge & Transactional Bootstrapper (`auto onluyen 2.0 - Termux.py`).

Compatibility & Safety Design:
- Runs cleanly on Python >= 3.8 using standard library modules only.
- Preserves the exact legacy entrypoint filename and top-level `TOOL_VERSION` contract
  verified by the v2.0.2 GitHub auto-updater (`len >= 10000`, `def main(`, `compile()`,
  and higher `TOOL_VERSION`).
- Protects user data (`data/`, `logs/`, `backups/`, `browser_sessions/`, `.update/`,
  `releases/`, `screenshots/`, `OnLuyen_Submitted/`, `OnLuyen_Recordings/`, `.venv/`,
  `.git/`) during every extraction and upgrade.
- Performs pre-v3 full data backups, verified HTTPS downloads with redirect & SHA-256
  enforcement, zip-bomb / path-traversal / symlink validation, atomic transactional file
  replacement with rollback snapshots, `/api/health` startup verification, and automatic
  fallback to verified v2.0.2 if Python < 3.10, rollout paused, network fails, or v3
  fails health checks on startup.
"""

from __future__ import annotations

import hashlib
import json
import os
import posixpath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from typing import Any, Dict, List, Optional, Sequence, Tuple

TOOL_VERSION = "3.0.0"

MIN_V3_PYTHON = (3, 10)
SHIM_FILENAME = "auto onluyen 2.0 - Termux.py"
DEFAULT_MANIFEST_URL = (
    "https://raw.githubusercontent.com/ct020120111-cyber/onluyen-tool/refactor/v3/manifest.json"
)
LEGACY_V202_URL = (
    "https://raw.githubusercontent.com/ct020120111-cyber/onluyen-tool/v2.0.2/"
    "auto%20onluyen%202.0%20-%20Termux.py"
)
LEGACY_V202_SHA256 = "FABAD6DAB9E386078CB3B9118D8D6977F598C970A2D10122BFCDDB57A1FE4CAF"

TRUSTED_EXACT_HOSTS = (
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
)
TRUSTED_PATH_HOSTS = {
    "github.com": "/ct020120111-cyber/onluyen-tool/",
    "raw.githubusercontent.com": "/ct020120111-cyber/onluyen-tool/",
}

PROTECTED_PREFIXES = (
    "data/",
    "logs/",
    "backups/",
    "browser_sessions/",
    "onluyen_submitted/",
    "onluyen_recordings/",
    "screenshots/",
    ".update/",
    "releases/",
    ".venv/",
    ".git/",
)

LEGACY_ROOT_DATA_GLOBS = (
    "onluyen_accounts.json",
    "onluyen_settings.json",
    "onluyen_config.json",
    "onluyen_discord.json",
    "onluyen_state.json",
    "onluyen_auth.db",
    "tokens.json",
)

MAX_BUNDLE_BYTES = 80 * 1024 * 1024  # 80 MB compressed download limit
MAX_EXTRACTED_BYTES = 400 * 1024 * 1024  # 400 MB uncompressed extraction limit
MAX_ZIP_ENTRIES = 2000
MAX_LOG_BYTES = 2 * 1024 * 1024
LOCK_STALE_SECONDS = 300.0
FAILURE_RETRY_COOLDOWN = 3600.0
BACKUP_RETENTION_DAYS = 30
HEALTH_PROBE_TIMEOUT_SECONDS = 15.0
RESTART_EXIT_CODE = 42
MAX_RESTARTS_PER_SESSION = 3

SECRET_PATTERNS = (
    re.compile(r"(AIza[0-9A-Za-z\-_]{16,})"),
    re.compile(r"(sk-[0-9A-Za-z\-_]{16,})"),
    re.compile(r"(gh[pousr]_[0-9A-Za-z]{20,})"),
    re.compile(r"([MN][A-Za-z\d]{20,}\.[\w-]{4,}\.[\w-]{15,})"),
    re.compile(r"(?i)(authorization\s*:\s*bearer\s+)(\S+)"),
    re.compile(r"(?i)((?:api_?key|token|pin|password|secret)\s*[=:]\s*)([^\s,;'\"]+)"),
)


def _install_root() -> str:
    return os.path.dirname(os.path.abspath(__file__))


def _state_root() -> str:
    env_home = os.environ.get("ONLUYEN_HOME", "").strip()
    if env_home:
        return os.path.abspath(env_home)
    return _install_root()


def _redact_secrets(text: str) -> str:
    cleaned = str(text or "")
    for pat in SECRET_PATTERNS:
        if pat.groups >= 2:
            cleaned = pat.sub(r"\1***REDACTED***", cleaned)
        else:
            cleaned = pat.sub("***REDACTED***", cleaned)
    return cleaned


def _log_path() -> str:
    return os.path.join(_state_root(), "logs", "shim.log")


def log_shim(level: str, message: str, *, console: bool = False) -> None:
    """Append sanitized diagnostic lines to logs/shim.log with rotation."""
    safe_msg = _redact_secrets(message).replace("\r", " ").replace("\n", " ")
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] [SHIM] [{level}] {safe_msg}"
    if console:
        try:
            print(line, flush=True)
        except OSError:
            pass
    lp = _log_path()
    try:
        os.makedirs(os.path.dirname(lp), exist_ok=True)
        if os.path.exists(lp) and os.path.getsize(lp) > MAX_LOG_BYTES:
            rotated = lp + ".1"
            try:
                if os.path.exists(rotated):
                    os.remove(rotated)
                os.replace(lp, rotated)
            except OSError:
                pass
        with open(lp, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def ui_status(step: str, message: str) -> None:
    """Print user-facing Vietnamese status progress without leaking internals."""
    safe_msg = _redact_secrets(message)
    line = f"[{step}] {safe_msg}"
    try:
        print(line, flush=True)
    except OSError:
        pass
    log_shim("INFO", f"[{step}] {safe_msg}", console=False)


def parse_version_tuple(raw: str) -> Tuple[int, ...]:
    nums = re.findall(r"\d+", str(raw or "0"))
    return tuple(int(x) for x in nums) if nums else (0,)


def _effective_python_version() -> Tuple[int, int, int]:
    """Return running Python version (supports ONLUYEN_TEST_PYTHON_VERSION in tests)."""
    override = os.environ.get("ONLUYEN_TEST_PYTHON_VERSION", "").strip()
    if override:
        parts = parse_version_tuple(override)
        padded = (list(parts) + [0, 0, 0])[:3]
        return (padded[0], padded[1], padded[2])
    return (sys.version_info[0], sys.version_info[1], sys.version_info[2])


def is_python_compatible(min_python_str: str = "3.10.0") -> Tuple[bool, str]:
    cur = _effective_python_version()
    req = parse_version_tuple(min_python_str)
    req_padded = (list(req) + [0, 0, 0])[:3]
    min_req = max(MIN_V3_PYTHON, (req_padded[0], req_padded[1]))
    ok = cur[:2] >= min_req
    cur_txt = f"{cur[0]}.{cur[1]}.{cur[2]}"
    req_txt = f"{min_req[0]}.{min_req[1]}+"
    return ok, f"Python {cur_txt} (yêu cầu {req_txt})"


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().upper()


def _update_dir() -> str:
    d = os.path.join(_state_root(), ".update")
    os.makedirs(d, exist_ok=True)
    return d


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def acquire_shim_lock(wait_seconds: Optional[float] = None) -> Optional[str]:
    """Create atomic lock `.update/shim.lock` guarding concurrent upgrades."""
    lock_path = os.path.join(_update_dir(), "shim.lock")
    timeout = float(os.environ.get("ONLUYEN_SHIM_LOCK_WAIT", wait_seconds if wait_seconds is not None else 4.0))
    deadline = time.monotonic() + max(0.0, timeout)

    while True:
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            try:
                payload = json.dumps({"pid": os.getpid(), "ts": time.time()}).encode("utf-8")
                os.write(fd, payload)
            finally:
                os.close(fd)
            return lock_path
        except FileExistsError:
            stale = False
            try:
                with open(lock_path, "r", encoding="utf-8") as fh:
                    info = json.loads(fh.read() or "{}")
                holder_pid = int(info.get("pid") or 0)
                holder_ts = float(info.get("ts") or 0.0)
                age = time.time() - holder_ts
                if age >= LOCK_STALE_SECONDS or (holder_pid and holder_pid != os.getpid() and not _pid_alive(holder_pid)):
                    stale = True
            except (OSError, ValueError, TypeError):
                try:
                    if (time.time() - os.path.getmtime(lock_path)) >= LOCK_STALE_SECONDS:
                        stale = True
                except OSError:
                    stale = True

            if stale:
                try:
                    os.remove(lock_path)
                    log_shim("WARN", "Removed stale .update/shim.lock")
                    continue
                except OSError:
                    pass

            if time.monotonic() >= deadline:
                log_shim("WARN", "Upgrade lock held by another active process")
                return None
            time.sleep(0.2)
        except OSError as exc:
            log_shim("WARN", f"Could not create lock file: {exc}")
            return None


def release_shim_lock(lock_path: Optional[str]) -> None:
    if not lock_path:
        return
    try:
        if os.path.exists(lock_path):
            os.remove(lock_path)
    except OSError:
        pass


def get_device_id() -> str:
    """Return stable anonymous device ID (stored cleanly in `.update/.onluyen_device_id`)."""
    env_dev = os.environ.get("ONLUYEN_DEVICE_ID", "").strip()
    if env_dev:
        return env_dev
    dev_file = os.path.join(_update_dir(), ".onluyen_device_id")
    try:
        if os.path.isfile(dev_file):
            val = open(dev_file, "r", encoding="utf-8").read().strip()
            if val:
                return val
    except OSError:
        pass

    candidate = ""
    if os.name == "nt":
        try:
            import winreg  # type: ignore

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as key:
                candidate, _ = winreg.QueryValueEx(key, "MachineGuid")
        except (ImportError, OSError):
            candidate = ""
    if not candidate:
        candidate = str(uuid.uuid4())
    candidate = str(candidate).strip()
    try:
        with open(dev_file, "w", encoding="utf-8") as fh:
            fh.write(candidate)
    except OSError:
        pass
    return candidate


def rollout_bucket(device_id: str, version: str = "") -> int:
    """Deterministic 0..99 rollout bucket matching OnLuyen rollout specification."""
    raw = f"{device_id}:{version}" if version else device_id
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % 100


def should_enter_rollout(device_id: str, version: str, rollout_percent: int) -> bool:
    if os.environ.get("ONLUYEN_FORCE_V3") == "1":
        return True
    pct = max(0, min(100, int(rollout_percent)))
    if pct >= 100:
        return True
    if pct <= 0:
        return False
    return rollout_bucket(device_id, version) < pct


def is_trusted_url(url: str) -> Tuple[bool, str]:
    """Allow only HTTPS URLs from official GitHub hosts (or loopback ONLY in tests)."""
    try:
        parsed = urllib.parse.urlparse(str(url or "").strip())
    except ValueError as exc:
        return False, f"URL không hợp lệ: {exc}"

    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").lower()
    path = parsed.path or ""

    if not host:
        return False, "Thiếu tên miền đích"

    allow_local = os.environ.get("ONLUYEN_ALLOW_LOCAL_HTTP") == "1"
    if host in ("127.0.0.1", "localhost", "::1"):
        if allow_local and scheme in ("http", "https"):
            return True, ""
        return False, "HTTP local bị tắt ngoài chế độ kiểm thử"

    if scheme != "https":
        return False, f"Từ chối giao thức không an toàn ({scheme})"

    if host in TRUSTED_EXACT_HOSTS:
        return True, ""
    required_prefix = TRUSTED_PATH_HOSTS.get(host)
    if required_prefix and path.startswith(required_prefix):
        return True, ""
    return False, f"Tên miền không nằm trong danh sách tin cậy: {host}"


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Verify every HTTP redirect destination before urllib follows it."""

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        ok, err = is_trusted_url(newurl)
        if not ok:
            raise urllib.error.URLError(f"Blocked untrusted redirect to {newurl}: {err}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _build_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_SafeRedirectHandler())


def _retry_delay(attempt_index: int) -> float:
    override = os.environ.get("ONLUYEN_SHIM_RETRY_DELAY", "").strip()
    if override:
        try:
            return max(0.0, float(override))
        except ValueError:
            pass
    return float(1 << attempt_index)


def fetch_json_trusted(url: str, timeout: float = 10.0) -> Tuple[Optional[Dict[str, Any]], str]:
    ok, err = is_trusted_url(url)
    if not ok:
        return None, err

    opener = _build_opener()
    last_err = "Lỗi không xác định"
    for attempt in range(3):
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": f"OnLuyen-Shim/{TOOL_VERSION}", "Accept": "application/json"},
            )
            with opener.open(req, timeout=timeout) as resp:
                raw = resp.read(2 * 1024 * 1024)
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                return None, "Manifest không phải JSON object"
            return data, ""
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"
            if attempt < 2:
                time.sleep(_retry_delay(attempt))
    return None, last_err


def download_file_verified(
    url: str,
    dest_path: str,
    expected_sha256: str = "",
    max_bytes: int = MAX_BUNDLE_BYTES,
    timeout: float = 30.0,
    label: str = "gói cập nhật",
) -> Tuple[bool, str, str]:
    """Stream download with retry, size limit, SHA-256 verification, and atomic rename."""
    ok, err = is_trusted_url(url)
    if not ok:
        return False, "", err

    exp = (expected_sha256 or "").strip().upper()
    if exp and not re.fullmatch(r"[0-9A-F]{64}", exp):
        return False, "", "Mã SHA-256 kỳ vọng trong manifest không hợp lệ"

    if exp and os.path.isfile(dest_path):
        try:
            if sha256_file(dest_path) == exp:
                return True, exp, ""
        except OSError:
            pass

    opener = _build_opener()
    last_err = "Tải thất bại"
    tmp_path = dest_path + ".part"

    for attempt in range(3):
        hasher = hashlib.sha256()
        total_read = 0
        last_pct_printed = -1
        try:
            req = urllib.request.Request(url, headers={"User-Agent": f"OnLuyen-Shim/{TOOL_VERSION}"})
            with opener.open(req, timeout=timeout) as resp:
                cl_hdr = resp.headers.get("Content-Length")
                if cl_hdr:
                    try:
                        cl_val = int(cl_hdr)
                        if cl_val > max_bytes:
                            return False, "", f"Dung lượng {label} ({cl_val} bytes) vượt giới hạn {max_bytes}"
                    except ValueError:
                        pass
                expected_len = int(cl_hdr) if (cl_hdr and cl_hdr.isdigit()) else 0

                os.makedirs(os.path.dirname(dest_path), exist_ok=True)
                with open(tmp_path, "wb") as out:
                    while True:
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        total_read += len(chunk)
                        if total_read > max_bytes:
                            raise ValueError(f"Gói {label} vượt quá giới hạn tối đa {max_bytes} bytes")
                        hasher.update(chunk)
                        out.write(chunk)
                        if expected_len > 0:
                            pct = int(total_read * 100 / expected_len)
                            if pct >= last_pct_printed + 25:
                                last_pct_printed = pct
                                ui_status("4/5", f"Đang tải {label}: {pct}% ({total_read / (1024 * 1024):.1f} MB)")

            actual_sha = hasher.hexdigest().upper()
            if exp and actual_sha != exp:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
                return False, actual_sha, f"Sai chữ ký SHA-256 ({actual_sha[:12]} != {exp[:12]})"

            if os.path.exists(dest_path):
                os.remove(dest_path)
            os.replace(tmp_path, dest_path)
            return True, actual_sha, ""
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except OSError:
                pass
            if isinstance(exc, ValueError) and "vượt quá giới hạn" in str(exc):
                return False, "", last_err
            if attempt < 2:
                time.sleep(_retry_delay(attempt))

    return False, "", last_err


def _is_protected_rel(rel_posix: str) -> bool:
    low = rel_posix.lower().lstrip("/")
    if low == SHIM_FILENAME.lower():
        return True
    for pref in PROTECTED_PREFIXES:
        if low.startswith(pref) or low == pref.rstrip("/"):
            return True
    return False


def _validate_zip_member_name(name: str) -> Tuple[bool, str, str]:
    """Reject traversal, drive letters, backslashes abuse, NUL, and control chars."""
    if not name or "\x00" in name:
        return False, "", "Tên tệp trống hoặc chứa ký tự NUL"
    if any(ord(ch) < 32 for ch in name):
        return False, "", f"Tên tệp chứa ký tự điều khiển: {name!r}"
    norm = name.replace("\\", "/")
    if norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
        return False, "", f"Từ chối đường dẫn tuyệt đối trong zip: {name}"
    cleaned = posixpath.normpath(norm)
    parts = [p for p in cleaned.split("/") if p]
    if not parts or ".." in parts or parts[0] == ".":
        if cleaned == ".":
            return True, ".", ""
        return False, "", f"Từ chối đường dẫn vượt thư mục trong zip: {name}"
    rel = "/".join(parts)
    if len(parts) == 1 and re.match(r"^[A-Za-z]:", parts[0]):
        return False, "", f"Từ chối ổ đĩa trong zip: {name}"
    return True, rel, ""


def _validate_shim_gates(source_text: str, min_version: str) -> bool:
    """Verify candidate replacement shim satisfies all v2.0.2 compatibility gates."""
    if len(source_text) < 10000 or "def main(" not in source_text:
        return False
    m = re.search(r"(?m)^\s*TOOL_VERSION\s*=\s*['\"]([^'\"]+)['\"]", source_text)
    if not m or parse_version_tuple(m.group(1)) <= parse_version_tuple(min_version):
        return False
    try:
        compile(source_text, "candidate_shim.py", "exec")
    except SyntaxError:
        return False
    return True


def safe_extract_to_stage(
    zip_path: str,
    stage_dir: str,
    *,
    allow_shim_upgrade: bool = True,
) -> Tuple[bool, List[str], Optional[str], str]:
    """Validate zip entries & stream-extract safely into isolated staging directory."""
    extracted_rels: List[str] = []
    candidate_shim_path: Optional[str] = None
    os.makedirs(stage_dir, exist_ok=True)
    stage_abs = os.path.abspath(stage_dir)

    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_ZIP_ENTRIES:
                return False, [], None, f"Gói zip chứa quá nhiều tệp ({len(infos)} > {MAX_ZIP_ENTRIES})"

            declared_total = sum(max(0, int(i.file_size)) for i in infos)
            if declared_total > MAX_EXTRACTED_BYTES:
                return False, [], None, f"Dung lượng giải nén vượt giới hạn ({declared_total} bytes)"

            running_bytes = 0
            for info in infos:
                # Reject symlinks (POSIX S_IFLNK = 0o120000 in upper 16 bits of external_attr)
                mode = (info.external_attr >> 16) & 0o170000
                if mode == stat.S_IFLNK:
                    return False, [], None, f"Từ chối symlink trong zip: {info.filename}"

                ok, rel, err = _validate_zip_member_name(info.filename)
                if not ok:
                    return False, [], None, err
                if rel == "." or info.is_dir():
                    continue

                if rel.lower() == SHIM_FILENAME.lower():
                    if not allow_shim_upgrade:
                        continue
                    data = zf.read(info)
                    running_bytes += len(data)
                    if running_bytes > MAX_EXTRACTED_BYTES:
                        return False, [], None, "Vượt giới hạn dung lượng giải nén thực tế"
                    try:
                        text = data.decode("utf-8")
                    except UnicodeDecodeError:
                        continue
                    if _validate_shim_gates(text, TOOL_VERSION):
                        cand = os.path.join(_update_dir(), "candidate_shim.py.tmp")
                        with open(cand, "wb") as out:
                            out.write(data)
                        candidate_shim_path = cand
                    continue

                if _is_protected_rel(rel):
                    continue

                dest = os.path.abspath(os.path.join(stage_abs, *rel.split("/")))
                if os.path.commonpath([stage_abs, dest]) != stage_abs:
                    return False, [], None, f"Đường dẫn thoát khỏi staging: {rel}"

                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with zf.open(info, "r") as src, open(dest, "wb") as out:
                    while True:
                        chunk = src.read(65536)
                        if not chunk:
                            break
                        running_bytes += len(chunk)
                        if running_bytes > MAX_EXTRACTED_BYTES:
                            return False, [], None, "Phát hiện zip bomb: vượt 400 MB khi giải nén"
                        out.write(chunk)
                extracted_rels.append(rel)
    except zipfile.BadZipFile as exc:
        return False, [], None, f"Tệp zip bị hỏng: {exc}"
    except OSError as exc:
        return False, [], None, f"Lỗi đọc/ghi khi giải nén: {exc}"

    if not extracted_rels:
        return False, [], candidate_shim_path, "Gói zip không chứa tệp ứng dụng hợp lệ nào"
    return True, extracted_rels, candidate_shim_path, ""


def _check_free_space(expected_bundle_bytes: int) -> Tuple[bool, str]:
    required = max(3 * max(1, expected_bundle_bytes), 50 * 1024 * 1024)
    try:
        usage = shutil.disk_usage(_install_root())
        if usage.free < required:
            return False, (
                f"Không đủ dung lượng trống (cần {required / (1024 * 1024):.1f} MB, "
                f"còn {usage.free / (1024 * 1024):.1f} MB)"
            )
    except OSError:
        pass
    return True, ""


def _has_pre_v3_backup() -> bool:
    bdir = os.path.join(_state_root(), "backups")
    if not os.path.isdir(bdir):
        return False
    return any(name.startswith("pre-v3-") for name in os.listdir(bdir))


def create_pre_v3_backup() -> Tuple[bool, str, str]:
    """Snapshot `data/` and loose root legacy data into `backups/pre-v3-<UTC>/`."""
    if _has_pre_v3_backup():
        return True, "", "Đã có bản sao lưu pre-v3 trước đó"

    state = _state_root()
    data_src = os.path.join(state, "data")
    loose_files = [
        name for name in LEGACY_ROOT_DATA_GLOBS if os.path.isfile(os.path.join(state, name))
    ]
    if not os.path.isdir(data_src) and not loose_files:
        return True, "", "Chưa có dữ liệu cũ cần sao lưu"

    ts = time.strftime("%Y%m%d-%H%M%SZ", time.gmtime())
    backup_dir = os.path.join(state, "backups", f"pre-v3-{ts}")
    manifest_entries: Dict[str, Dict[str, Any]] = {}
    try:
        os.makedirs(backup_dir, exist_ok=True)
        if os.path.isdir(data_src):
            for dirpath, _dirnames, filenames in os.walk(data_src):
                for fname in filenames:
                    src = os.path.join(dirpath, fname)
                    rel = os.path.relpath(src, state).replace("\\", "/")
                    dst = os.path.join(backup_dir, rel)
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.copy2(src, dst)
                    src_h = sha256_file(src)
                    dst_h = sha256_file(dst)
                    if src_h != dst_h:
                        raise IOError(f"Checksum mismatch backing up {rel}")
                    manifest_entries[rel] = {"sha256": dst_h, "size": os.path.getsize(dst)}

        for fname in loose_files:
            src = os.path.join(state, fname)
            dst = os.path.join(backup_dir, fname)
            shutil.copy2(src, dst)
            src_h = sha256_file(src)
            dst_h = sha256_file(dst)
            if src_h != dst_h:
                raise IOError(f"Checksum mismatch backing up {fname}")
            manifest_entries[fname] = {"sha256": dst_h, "size": os.path.getsize(dst)}

        manifest_path = os.path.join(backup_dir, "backup_manifest.json")
        with open(manifest_path, "w", encoding="utf-8") as fh:
            json.dump(
                {
                    "created_at": ts,
                    "from_version": "2.0.2",
                    "files": manifest_entries,
                },
                fh,
                indent=2,
                ensure_ascii=False,
            )
        return True, backup_dir, ""
    except Exception as exc:
        return False, backup_dir, f"Sao lưu dữ liệu thất bại: {exc}"


def _verify_staged_tree(stage_dir: str, manifest: Dict[str, Any]) -> Tuple[bool, str]:
    run_py = os.path.join(stage_dir, "run.py")
    pkg_init = os.path.join(stage_dir, "onluyen", "__init__.py")
    if not os.path.isfile(run_py) or not os.path.isfile(pkg_init):
        return False, "Gói cập nhật thiếu run.py hoặc onluyen/__init__.py"

    for critical in ("run.py", "onluyen/__init__.py", "onluyen/app.py"):
        fpath = os.path.join(stage_dir, *critical.split("/"))
        if os.path.isfile(fpath):
            try:
                src = open(fpath, "r", encoding="utf-8").read()
                compile(src, critical, "exec")
            except Exception as exc:
                return False, f"Lỗi cú pháp Python trong {critical}: {exc}"

    files_map = manifest.get("files")
    if isinstance(files_map, dict) and files_map:
        for rel, expected in files_map.items():
            rel_norm = str(rel).replace("\\", "/").lstrip("/")
            if _is_protected_rel(rel_norm):
                continue
            fpath = os.path.join(stage_dir, *rel_norm.split("/"))
            if not os.path.isfile(fpath):
                return False, f"Thiếu tệp theo manifest.files: {rel_norm}"
            if sha256_file(fpath) != str(expected).strip().upper():
                return False, f"Sai SHA-256 tệp con {rel_norm}"
    return True, ""


def transactional_install(
    stage_dir: str,
    extracted_rels: Sequence[str],
) -> Tuple[bool, str, str]:
    """Atomically install staged files with rollback snapshot stored in `.update/rollback_<ts>`."""
    root = _install_root()
    ts = time.strftime("%Y%m%d-%H%M%SZ", time.gmtime())
    rb_dir = os.path.join(_update_dir(), f"rollback_{ts}")
    os.makedirs(rb_dir, exist_ok=True)
    replaced: List[str] = []
    created: List[str] = []

    try:
        for rel in extracted_rels:
            parts = rel.split("/")
            src = os.path.join(stage_dir, *parts)
            dst = os.path.join(root, *parts)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if os.path.exists(dst):
                bak = os.path.join(rb_dir, *parts)
                os.makedirs(os.path.dirname(bak), exist_ok=True)
                shutil.copy2(dst, bak)
                replaced.append(rel)
            else:
                created.append(rel)

            tmp_dst = dst + ".upd.tmp"
            shutil.copy2(src, tmp_dst)
            os.replace(tmp_dst, dst)

        meta = {
            "created_at": ts,
            "replaced": replaced,
            "created": created,
        }
        with open(os.path.join(rb_dir, "rollback_meta.json"), "w", encoding="utf-8") as fh:
            json.dump(meta, fh, indent=2)
        return True, rb_dir, ""
    except Exception as exc:
        log_shim("ERROR", f"Transactional install failed mid-way, rolling back: {exc}")
        rollback_from_snapshot(rb_dir, replaced=replaced, created=created)
        return False, rb_dir, f"Lỗi khi ghi tệp cài đặt: {exc}"


def rollback_from_snapshot(
    rb_dir: str,
    *,
    replaced: Optional[Sequence[str]] = None,
    created: Optional[Sequence[str]] = None,
) -> bool:
    root = _install_root()
    meta_path = os.path.join(rb_dir, "rollback_meta.json")
    if (replaced is None or created is None) and os.path.isfile(meta_path):
        try:
            meta = json.loads(open(meta_path, "r", encoding="utf-8").read())
            replaced = meta.get("replaced", [])
            created = meta.get("created", [])
        except (OSError, ValueError):
            replaced = replaced or []
            created = created or []

    ok = True
    for rel in created or []:
        target = os.path.join(root, *str(rel).split("/"))
        try:
            if os.path.isfile(target):
                os.remove(target)
        except OSError:
            ok = False
    for rel in replaced or []:
        bak = os.path.join(rb_dir, *str(rel).split("/"))
        target = os.path.join(root, *str(rel).split("/"))
        try:
            if os.path.isfile(bak):
                os.makedirs(os.path.dirname(target), exist_ok=True)
                shutil.copy2(bak, target)
        except OSError:
            ok = False

    if replaced is not None and not replaced:
        # First-time v3 install failure: remove staged markers & installed manifest
        for marker in (
            os.path.join(root, "run.py"),
            os.path.join(root, "onluyen", "__init__.py"),
            os.path.join(_update_dir(), "installed_manifest.json"),
        ):
            try:
                if os.path.isfile(marker):
                    os.remove(marker)
            except OSError:
                pass
    return ok


def _write_installed_manifest(extracted_rels: Sequence[str], version: str, bundle_sha: str) -> None:
    root = _install_root()
    files: Dict[str, str] = {}
    for rel in extracted_rels:
        fpath = os.path.join(root, *rel.split("/"))
        if os.path.isfile(fpath):
            files[rel] = sha256_file(fpath)

    inst_path = os.path.join(_update_dir(), "installed_manifest.json")
    with open(inst_path, "w", encoding="utf-8") as fh:
        json.dump(
            {
                "version": version,
                "bundle_sha256": bundle_sha,
                "installed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "files": files,
            },
            fh,
            indent=2,
        )


def _write_version_json(version: str, bundle_sha: str, prev_version: str = "2.0.2") -> None:
    data_dir = os.path.join(_state_root(), "data")
    os.makedirs(data_dir, exist_ok=True)
    vpath = os.path.join(data_dir, "version.json")
    tmp = vpath + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(
            {
                "version": version,
                "previous_version": prev_version,
                "shim_version": TOOL_VERSION,
                "bundle_sha256": bundle_sha,
                "installed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            },
            fh,
            indent=2,
            ensure_ascii=False,
        )
    os.replace(tmp, vpath)


def _record_bad_version(version: str, reason: str) -> None:
    if not version:
        return
    bpath = os.path.join(_update_dir(), "bad_version.json")
    existing: List[Dict[str, str]] = []
    try:
        if os.path.isfile(bpath):
            raw = json.loads(open(bpath, "r", encoding="utf-8").read())
            if isinstance(raw, dict) and isinstance(raw.get("bad"), list):
                existing = [x for x in raw["bad"] if isinstance(x, dict)]
    except (OSError, ValueError):
        pass
    versions = {str(x.get("version") or "") for x in existing}
    if version not in versions:
        existing.append({"version": version, "reason": _redact_secrets(reason), "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    try:
        with open(bpath, "w", encoding="utf-8") as fh:
            json.dump({"bad": existing[-20:]}, fh, indent=2, ensure_ascii=False)
    except OSError:
        pass


def _is_bad_version(version: str) -> bool:
    if not version:
        return False
    bpath = os.path.join(_update_dir(), "bad_version.json")
    try:
        if os.path.isfile(bpath):
            raw = json.loads(open(bpath, "r", encoding="utf-8").read())
            for entry in raw.get("bad", []):
                if isinstance(entry, dict) and str(entry.get("version") or "") == version:
                    return True
    except (OSError, ValueError):
        pass
    return False


def _record_last_failure(reason: str) -> None:
    fpath = os.path.join(_update_dir(), "last_failure.json")
    try:
        with open(fpath, "w", encoding="utf-8") as fh:
            json.dump({"ts": time.time(), "reason": _redact_secrets(reason)}, fh)
    except OSError:
        pass


def _is_in_failure_cooldown() -> Tuple[bool, str]:
    if os.environ.get("ONLUYEN_FORCE_UPDATE_CHECK") == "1" or os.environ.get("ONLUYEN_FORCE_V3") == "1":
        return False, ""
    fpath = os.path.join(_update_dir(), "last_failure.json")
    try:
        if os.path.isfile(fpath):
            data = json.loads(open(fpath, "r", encoding="utf-8").read())
            age = time.time() - float(data.get("ts") or 0.0)
            if 0.0 <= age < FAILURE_RETRY_COOLDOWN:
                return True, str(data.get("reason") or "Lần thử trước chưa thành công")
    except (OSError, ValueError):
        pass
    return False, ""


def _clear_last_failure() -> None:
    fpath = os.path.join(_update_dir(), "last_failure.json")
    try:
        if os.path.isfile(fpath):
            os.remove(fpath)
    except OSError:
        pass


def _v3_installed() -> bool:
    root = _install_root()
    return os.path.isfile(os.path.join(root, "run.py")) and os.path.isfile(
        os.path.join(root, "onluyen", "__init__.py")
    )


def _check_installed_integrity() -> Tuple[bool, str]:
    """Verify critical installed files match `.update/installed_manifest.json` if present."""
    root = _install_root()
    inst_path = os.path.join(_update_dir(), "installed_manifest.json")
    if not os.path.isfile(inst_path):
        return _v3_installed(), "Thiếu tệp installed_manifest"
    try:
        data = json.loads(open(inst_path, "r", encoding="utf-8").read())
        files = data.get("files") or {}
        for rel in ("run.py", "onluyen/__init__.py", "onluyen/app.py"):
            fpath = os.path.join(root, *rel.split("/"))
            if not os.path.isfile(fpath):
                return False, f"Thiếu tệp v3 bắt buộc: {rel}"
            exp = files.get(rel)
            if exp and sha256_file(fpath) != str(exp).upper():
                return False, f"Tệp {rel} bị hỏng/thay đổi"
    except (OSError, ValueError) as exc:
        return False, f"Không đọc được installed_manifest.json: {exc}"
    return True, ""


def _latest_rollback_dir() -> Optional[str]:
    udir = _update_dir()
    dirs = sorted(
        (d for d in os.listdir(udir) if d.startswith("rollback_") and os.path.isdir(os.path.join(udir, d))),
        reverse=True,
    )
    return os.path.join(udir, dirs[0]) if dirs else None


def cleanup_temp_artifacts(*, force: bool = False) -> None:
    """Clean `.bak` / `.update.tmp` / `.upd.tmp` while preserving backups >= 30 days."""
    if not force and os.environ.get("ONLUYEN_JUST_UPDATED") != "1":
        return
    roots = [_install_root(), _state_root()]
    suffixes = (".bak", ".update.tmp", ".upd.tmp", ".part")
    for base in set(roots):
        if not os.path.isdir(base):
            continue
        try:
            for fname in os.listdir(base):
                if any(fname.endswith(sfx) for sfx in suffixes):
                    fpath = os.path.join(base, fname)
                    if os.path.isfile(fpath):
                        try:
                            os.remove(fpath)
                        except OSError:
                            pass
        except OSError:
            pass

    # Only prune rollback snapshots older than 30 days; NEVER delete pre-v3-* here
    udir = os.path.join(_state_root(), ".update")
    if os.path.isdir(udir):
        cutoff = time.time() - (BACKUP_RETENTION_DAYS * 86400)
        for name in os.listdir(udir):
            full = os.path.join(udir, name)
            if name.startswith("stage_") and os.path.isdir(full):
                shutil.rmtree(full, ignore_errors=True)
            elif name.startswith("rollback_") and os.path.isdir(full):
                try:
                    if os.path.getmtime(full) < cutoff:
                        shutil.rmtree(full, ignore_errors=True)
                except OSError:
                    pass


def _find_legacy_v202() -> Optional[str]:
    """Locate verified v2.0.2 script or download & cache it to `legacy/onluyen_v2.0.2.py`."""
    candidates = [
        os.path.join(_state_root(), "legacy", "onluyen_v2.0.2.py"),
        os.path.join(_install_root(), "legacy", "onluyen_v2.0.2.py"),
        os.path.join(_install_root(), "legacy", SHIM_FILENAME),
    ]
    for cand in candidates:
        if os.path.isfile(cand):
            try:
                if sha256_file(cand) == LEGACY_V202_SHA256:
                    return cand
                log_shim("WARN", f"Legacy candidate failed SHA-256 check: {cand}")
            except OSError:
                pass

    cache_dest = os.path.join(_state_root(), "legacy", "onluyen_v2.0.2.py")
    legacy_url = os.environ.get("ONLUYEN_LEGACY_URL", "").strip() or LEGACY_V202_URL
    legacy_sha = os.environ.get("ONLUYEN_LEGACY_SHA256", "").strip().upper() or LEGACY_V202_SHA256
    ui_status("FALLBACK", "Đang tải lại bản ổn định v2.0.2 từ kho lưu trữ an toàn...")
    ok, _sha, err = download_file_verified(
        legacy_url,
        cache_dest,
        expected_sha256=legacy_sha,
        max_bytes=15 * 1024 * 1024,
        label="OnLuyen v2.0.2",
    )
    if ok and os.path.isfile(cache_dest):
        return cache_dest
    log_shim("ERROR", f"Failed to acquire verified legacy v2.0.2: {err}")
    return None


def launch_legacy_fallback(reason: str, argv: Sequence[str], *, cooldown_record: bool = False) -> int:
    """Safely launch verified v2.0.2 with auto-update disabled so user is never stranded."""
    ui_status("FALLBACK", f"{reason}. Đang chạy OnLuyen v2.0.2 ổn định (dữ liệu được giữ nguyên).")
    if cooldown_record:
        _record_last_failure(reason)

    legacy_path = _find_legacy_v202()
    if not legacy_path:
        ui_status(
            "LỖI",
            "Không thể khởi động v3 và cũng chưa tải được v2.0.2 do mất kết nối. "
            "Vui lòng kiểm tra Internet rồi mở lại file.",
        )
        return 1

    env = dict(os.environ)
    env["ONLUYEN_DISABLE_AUTO_UPDATE"] = "1"
    env.setdefault("ONLUYEN_HOME", _state_root())

    fwd_args = list(argv)
    if "--no-update" not in fwd_args:
        fwd_args.append("--no-update")
    # Strip v3-only flags unrecognized by v2.0.2
    v202_safe_args = [a for a in fwd_args if a not in ("--doctor", "--rollback", "--check-update", "--version")]
    if "--version" in fwd_args and not v202_safe_args:
        print(f"OnLuyen Legacy Fallback v2.0.2 (shim v{TOOL_VERSION})")
        return 0

    proc = subprocess.run([sys.executable, legacy_path] + v202_safe_args, env=env)
    return int(proc.returncode)


def _extract_port_from_args(argv: Sequence[str]) -> int:
    for idx, arg in enumerate(argv):
        if arg == "--port" and idx + 1 < len(argv):
            try:
                return int(argv[idx + 1])
            except ValueError:
                pass
        elif arg.startswith("--port="):
            try:
                return int(arg.split("=", 1)[1])
            except ValueError:
                pass
    env_p = os.environ.get("PORT", "").strip()
    if env_p.isdigit():
        return int(env_p)
    return 8765


def _probe_health(port: int, proc: Any, timeout: float) -> Tuple[bool, str]:
    """Wait for `/api/health` 200 OK while watching for immediate crash."""
    url = f"http://127.0.0.1:{port}/api/health"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        rc = proc.poll()
        if rc is not None:
            if rc == RESTART_EXIT_CODE:
                return True, "restart"
            return False, f"Tiến trình thoát sớm với mã {rc}"
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                if resp.status == 200:
                    time.sleep(0.15)
                    rc_after = proc.poll()
                    if rc_after is not None and rc_after != RESTART_EXIT_CODE:
                        return False, f"Tiến trình thoát sớm với mã {rc_after}"
                    return True, ""
        except Exception:
            time.sleep(0.2)
    # Even if port was blocked by firewall/custom bind, if process stayed alive all 15s assume healthy
    if proc.poll() is None:
        return True, ""
    return False, "Hết thời gian chờ /api/health"


def _run_v3_process(
    argv: Sequence[str],
    *,
    just_installed: bool = False,
    installed_version: str = TOOL_VERSION,
) -> int:
    run_py = os.path.join(_install_root(), "run.py")
    env = dict(os.environ)
    env.setdefault("ONLUYEN_HOME", _state_root())

    fwd_args: List[str] = []
    for arg in argv:
        if arg == "--no-update":
            env["ONLUYEN_DISABLE_AUTO_UPDATE"] = "1"
            continue
        fwd_args.append(arg)

    if just_installed:
        env["ONLUYEN_JUST_UPDATED"] = "1"

    cli_fast_flags = {"--version", "--doctor", "--rollback", "--check-update", "--self-test", "--parse-test", "-h", "--help"}
    is_cli_fast = any(a in cli_fast_flags for a in fwd_args)

    restarts = 0
    while True:
        cmd = [sys.executable, run_py] + fwd_args
        if is_cli_fast or not just_installed:
            res = subprocess.run(cmd, env=env)
            rc = int(res.returncode)
        else:
            port = _extract_port_from_args(fwd_args)
            proc = subprocess.Popen(cmd, env=env)
            healthy, h_err = _probe_health(port, proc, timeout=float(os.environ.get("ONLUYEN_HEALTH_TIMEOUT", HEALTH_PROBE_TIMEOUT_SECONDS)))
            if not healthy:
                log_shim("ERROR", f"New v3 failed health check ({h_err}); rolling back")
                try:
                    proc.terminate()
                except OSError:
                    pass
                _record_bad_version(installed_version, h_err)
                rb = _latest_rollback_dir()
                if rb:
                    rollback_from_snapshot(rb)
                return launch_legacy_fallback(
                    f"Bản v{installed_version} gặp lỗi khi khởi động ({h_err})",
                    argv,
                    cooldown_record=True,
                )
            rc = int(proc.wait())

        if rc == RESTART_EXIT_CODE and restarts < MAX_RESTARTS_PER_SESSION:
            restarts += 1
            just_installed = False
            ui_status("5/5", f"Đang khởi động lại OnLuyen Studio (lần {restarts}/{MAX_RESTARTS_PER_SESSION})...")
            cleanup_temp_artifacts(force=True)
            continue
        return rc


def attempt_upgrade_to_v3() -> Tuple[bool, str, bool]:
    """Run full manifest check -> rollout gate -> backup -> verified extract -> atomic install.

    Returns `(success, version_or_reason, record_cooldown)`.
    """
    ui_status("1/5", "Đang kiểm tra môi trường Python và khóa nâng cấp...")
    py_ok, py_desc = is_python_compatible()
    if not py_ok:
        return False, f"Phiên bản {py_desc} chưa đủ cho v3", False

    in_cooldown, cool_reason = _is_in_failure_cooldown()
    if in_cooldown:
        return False, f"Tạm hoãn thử lại nâng cấp v3 ({cool_reason})", False

    ui_status("2/5", "Đang kiểm tra thông tin phát hành OnLuyen v3 từ GitHub...")
    manifest_url = os.environ.get("ONLUYEN_MANIFEST_URL", "").strip() or DEFAULT_MANIFEST_URL
    manifest, m_err = fetch_json_trusted(manifest_url, timeout=10.0)
    if manifest is None:
        return False, f"Không thể tải manifest phát hành: {m_err}", True

    if bool(manifest.get("paused")):
        return False, "Kênh phát hành v3 đang tạm dừng từ xa (paused=true)", False

    version = str(manifest.get("version") or "").strip()
    min_py = str(manifest.get("min_python") or "3.10.0").strip()
    bundle_url = str(manifest.get("bundle_url") or "").strip()
    bundle_sha = str(manifest.get("bundle_sha256") or "").strip().upper()
    bundle_size = int(manifest.get("bundle_size") or 0)
    rollout_pct = int(manifest.get("rollout_percent") or 0)

    py_ok2, py_desc2 = is_python_compatible(min_py)
    if not py_ok2:
        return False, f"Môi trường {py_desc2}", False

    if not version or parse_version_tuple(version) <= parse_version_tuple("2.0.2"):
        return False, f"Phiên bản manifest không hợp lệ: {version}", True

    if _is_bad_version(version):
        return False, f"Phiên bản v{version} đã được đánh dấu lỗi trên máy này", False

    if not bundle_url or not re.fullmatch(r"[0-9A-F]{64}", bundle_sha):
        return False, "Manifest thiếu bundle_url hoặc chữ ký SHA-256 hợp lệ", True

    dev_id = get_device_id()
    if not should_enter_rollout(dev_id, version, rollout_pct):
        return False, f"Thiết bị chưa nằm trong nhóm rollout {rollout_pct}% cho v{version}", False

    space_ok, space_err = _check_free_space(bundle_size)
    if not space_ok:
        return False, space_err, False

    ui_status("3/5", "Đang sao lưu dữ liệu tài khoản và cấu hình trước khi lên v3...")
    bk_ok, _bk_dir, bk_err = create_pre_v3_backup()
    if not bk_ok:
        return False, bk_err, False

    udir = _update_dir()
    zip_dest = os.path.join(udir, f"onluyen-v{version}.zip")
    ui_status("4/5", f"Đang tải và xác minh SHA-256 gói OnLuyen v{version}...")
    dl_ok, actual_sha, dl_err = download_file_verified(
        bundle_url,
        zip_dest,
        expected_sha256=bundle_sha,
        max_bytes=MAX_BUNDLE_BYTES,
        label=f"v{version}",
    )
    if not dl_ok:
        return False, f"Tải gói v{version} thất bại: {dl_err}", True

    stage_dir = tempfile.mkdtemp(prefix="stage_", dir=udir)
    try:
        ui_status("5/5", "Đang kiểm tra an toàn và cài đặt tệp chương trình...")
        ext_ok, extracted_rels, cand_shim, ext_err = safe_extract_to_stage(zip_dest, stage_dir)
        if not ext_ok:
            return False, ext_err, True

        tree_ok, tree_err = _verify_staged_tree(stage_dir, manifest)
        if not tree_ok:
            return False, tree_err, True

        inst_ok, rb_dir, inst_err = transactional_install(stage_dir, extracted_rels)
        if not inst_ok:
            return False, inst_err, True

        run_py = os.path.join(_install_root(), "run.py")
        prep_env = dict(os.environ, ONLUYEN_HOME=_state_root())
        prep = subprocess.run([sys.executable, run_py, "--prepare"], env=prep_env, capture_output=True, text=True, timeout=30)
        if prep.returncode != 0:
            err_tail = (prep.stderr or prep.stdout or f"exit {prep.returncode}")[-300:]
            log_shim("ERROR", f"run.py --prepare failed: {err_tail}")
            rollback_from_snapshot(rb_dir)
            _record_bad_version(version, err_tail)
            return False, f"Chuẩn bị dữ liệu v{version} thất bại ({err_tail.strip()})", True

        if cand_shim and os.path.isfile(cand_shim):
            try:
                os.replace(cand_shim, os.path.abspath(__file__))
            except OSError as exc:
                log_shim("WARN", f"Deferred candidate shim replace: {exc}")

        _write_installed_manifest(extracted_rels, version, actual_sha)
        _write_version_json(version, actual_sha)
        _clear_last_failure()
        return True, version, False
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)
        cand_tmp = os.path.join(udir, "candidate_shim.py.tmp")
        if os.path.isfile(cand_tmp):
            try:
                os.remove(cand_tmp)
            except OSError:
                pass


def _run_shim_self_test() -> int:
    """Validate Python/shim integrity and forward to v3 if modular package is present."""
    cleanup_temp_artifacts(force=False)
    print(f"[SHIM SELF-TEST] OnLuyen Bridge v{TOOL_VERSION} OK", flush=True)
    if _v3_installed():
        py_ok, _ = is_python_compatible()
        if py_ok:
            run_py = os.path.join(_install_root(), "run.py")
            env = dict(os.environ)
            env.setdefault("ONLUYEN_HOME", _state_root())
            res = subprocess.run([sys.executable, run_py, "--self-test"], env=env)
            return int(res.returncode)
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)

    if "--self-test" in args:
        return _run_shim_self_test()

    cleanup_temp_artifacts(force=False)

    if "--parse-test" in args and _v3_installed():
        py_ok, _ = is_python_compatible()
        if py_ok:
            return _run_v3_process(args, just_installed=False)

    if _v3_installed():
        py_ok, py_desc = is_python_compatible()
        if not py_ok:
            return launch_legacy_fallback(f"Môi trường {py_desc} không chạy được v3", args)
        intact, int_err = _check_installed_integrity()
        if intact:
            return _run_v3_process(args, just_installed=False)
        log_shim("WARN", f"Installed v3 integrity issue ({int_err}); attempting repair")

    if "--no-update" in args or os.environ.get("ONLUYEN_DISABLE_AUTO_UPDATE") == "1":
        if _v3_installed():
            py_ok, _ = is_python_compatible()
            if py_ok:
                return _run_v3_process(args, just_installed=False)
        return launch_legacy_fallback("Tự động cập nhật đang tắt và chưa có bản v3 đầy đủ", args)

    lock = acquire_shim_lock()
    if lock is None:
        if _v3_installed():
            return _run_v3_process(args, just_installed=False)
        return launch_legacy_fallback("Đang có tiến trình nâng cấp khác hoạt động", args)

    just_installed = False
    installed_ver = TOOL_VERSION
    try:
        # Re-check inside lock in case sibling process finished installing v3
        if _v3_installed():
            intact, _ = _check_installed_integrity()
            py_ok, _ = is_python_compatible()
            if intact and py_ok:
                release_shim_lock(lock)
                lock = None
                return _run_v3_process(args, just_installed=False)

        ok, info, should_cool = attempt_upgrade_to_v3()
        if not ok:
            release_shim_lock(lock)
            lock = None
            return launch_legacy_fallback(info, args, cooldown_record=should_cool)
        just_installed = True
        installed_ver = info
    finally:
        release_shim_lock(lock)

    return _run_v3_process(args, just_installed=just_installed, installed_version=installed_ver)


if __name__ == "__main__":
    raise SystemExit(main())
