"""Atomic file writes, JSON persistence, restricted-mode secrets, and inter-process locking.

Public interface:
- ``atomic_write_bytes(path, data, mode=None)``
- ``atomic_write_text(path, text, encoding='utf-8', mode=None)``
- ``atomic_write_json(path, obj, indent=2, mode=None)``
- ``FileLock(lock_path, timeout=0.0)``: cross-platform Windows/POSIX exclusive lock.
"""

from __future__ import annotations

import json
import os
import secrets
import sys
import time
from pathlib import Path
from typing import Any


def _apply_restrictive_mode(path: Path, mode: int | None) -> None:
    if mode is None or os.name == "nt":
        return
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def atomic_write_bytes(path: Path | str, data: bytes, mode: int | None = None) -> None:
    """Write ``data`` to a sibling temp file, fsync, and atomically replace ``path``."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_name = f"{target.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    tmp_path = target.with_name(tmp_name)
    try:
        with open(tmp_path, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        _apply_restrictive_mode(tmp_path, mode)
        os.replace(str(tmp_path), str(target))
        _apply_restrictive_mode(target, mode)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def atomic_write_text(
    path: Path | str,
    text: str,
    encoding: str = "utf-8",
    mode: int | None = None,
) -> None:
    """Atomically write UTF-8 text to ``path`` using temp + fsync + replace."""
    atomic_write_bytes(path, text.encode(encoding), mode=mode)


def atomic_write_json(
    path: Path | str,
    obj: Any,
    indent: int | None = 2,
    mode: int | None = None,
) -> None:
    """Serialize ``obj`` as formatted UTF-8 JSON and write atomically."""
    payload = json.dumps(obj, ensure_ascii=False, indent=indent)
    atomic_write_text(path, payload, encoding="utf-8", mode=mode)


class FileLockError(RuntimeError):
    """Raised when an exclusive inter-process file lock cannot be acquired."""


class FileLock:
    """Cross-platform non-blocking or timed exclusive file lock for ``run.lock`` and shared state."""

    def __init__(self, lock_path: Path | str, timeout: float = 0.0) -> None:
        self.lock_path = Path(lock_path)
        self.timeout = max(0.0, float(timeout))
        self._fh: Any = None
        self._acquired = False

    def acquire(self) -> bool:
        """Attempt to acquire an exclusive lock. Raises ``FileLockError`` on contention timeout."""
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                fh = open(self.lock_path, "a+", encoding="utf-8")
                if sys.platform == "win32":
                    import msvcrt

                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                fh.seek(0)
                fh.truncate()
                fh.write(f"pid={os.getpid()}\n")
                fh.flush()
                self._fh = fh
                self._acquired = True
                return True
            except OSError as exc:
                try:
                    fh.close()  # type: ignore[possibly-undefined]
                except Exception:
                    pass
                if time.monotonic() >= deadline:
                    raise FileLockError(f"Lock already held: {self.lock_path}") from exc
                time.sleep(0.05)

    def release(self) -> None:
        """Release the held OS lock and close the underlying handle safely."""
        if not self._fh:
            return
        try:
            if sys.platform == "win32":
                import msvcrt

                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            try:
                self._fh.close()
            except OSError:
                pass
            self._fh = None
            self._acquired = False

    def __enter__(self) -> FileLock:
        self.acquire()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.release()
