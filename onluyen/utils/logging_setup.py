"""Rotating file + console logging setup with automatic secret redaction and legacy event formatting.

Public interface:
- ``setup_logging(paths=None, level='INFO', console=True) -> logging.Logger``
- ``log_event(category, message, worker='server', error=None) -> str``
"""

from __future__ import annotations

import logging
import os
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .paths import AppPaths, get_paths
from .redact import RedactFilter, redact_message

_LOG_LOCK = threading.RLock()
_CONFIGURED = False

KNOWN_LOG_CATEGORIES = frozenset(
    (
        "LOGIN",
        "REGISTER",
        "LICENSE",
        "WEBHOOK",
        "DATABASE",
        "BROWSER",
        "CDP",
        "AI",
        "SUBMIT",
        "WORKER",
        "ERROR",
        "DISCORD",
        "SUPPORT",
        "SYSTEM",
    )
)


def _resolve_level(level: str | int | None) -> int:
    if isinstance(level, int):
        return level
    raw = str(level or os.environ.get("ONLUYEN_LOG_LEVEL") or "INFO").strip().upper()
    return getattr(logging, raw, logging.INFO)


def setup_logging(
    paths: AppPaths | None = None,
    level: str | int | None = None,
    console: bool = True,
    force: bool = False,
) -> logging.Logger:
    """Configure rotating file logs (``logs/app.log`` & ``logs/rukya_system.log``) with redaction."""
    global _CONFIGURED
    p = paths or get_paths()
    with _LOG_LOCK:
        root_logger = logging.getLogger("onluyen")
        if _CONFIGURED and not force:
            root_logger.setLevel(_resolve_level(level))
            return root_logger

        p.logs_dir.mkdir(parents=True, exist_ok=True)
        for existing in list(root_logger.handlers):
            try:
                existing.close()
            except Exception:
                pass
            root_logger.removeHandler(existing)

        root_logger.setLevel(_resolve_level(level))
        root_logger.propagate = False
        redact_filter = RedactFilter()
        fmt = logging.Formatter("[%(asctime)s] [%(levelname)s] [%(name)s] %(message)s", "%Y-%m-%d %H:%M:%S")

        app_handler = RotatingFileHandler(
            str(p.app_log_file),
            maxBytes=3 * 1024 * 1024,
            backupCount=4,
            encoding="utf-8",
        )
        app_handler.setFormatter(fmt)
        app_handler.addFilter(redact_filter)
        root_logger.addHandler(app_handler)

        if console:
            stream_handler = logging.StreamHandler()
            stream_handler.setFormatter(fmt)
            stream_handler.addFilter(redact_filter)
            root_logger.addHandler(stream_handler)

        _CONFIGURED = True
        return root_logger


def log_event(
    category: str,
    message: str,
    worker: str = "server",
    error: BaseException | str | None = None,
    paths: AppPaths | None = None,
) -> str:
    """Write a redacted legacy-compatible structured event line to ``rukya_system.log`` and logger."""
    cat = str(category or "ERROR").strip().upper() or "ERROR"
    if cat not in KNOWN_LOG_CATEGORIES and cat not in ("UPDATE", "BOOTSTRAP", "AUTH", "SECURITY"):
        cat = "ERROR"
    clean_msg = redact_message(message)
    if error is not None:
        if isinstance(error, BaseException):
            err_txt = redact_message(f"{type(error).__name__}: {error}")
        else:
            err_txt = redact_message(str(error))
        clean_msg = f"{clean_msg} | err={err_txt}"

    import time

    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{stamp}] [{cat}] [worker={worker}] {clean_msg}"

    p = paths or get_paths()
    with _LOG_LOCK:
        try:
            p.logs_dir.mkdir(parents=True, exist_ok=True)
            log_file = p.system_log_file
            if log_file.exists() and log_file.stat().st_size > 2 * 1024 * 1024:
                backup = Path(str(log_file) + ".1")
                try:
                    os.replace(str(log_file), str(backup))
                except OSError:
                    pass
            with open(log_file, "a", encoding="utf-8", errors="replace") as fh:
                fh.write(line + "\n")
        except OSError:
            pass

    logger = logging.getLogger(f"onluyen.{cat.lower()}")
    if cat in ("ERROR", "SECURITY") or error is not None:
        logger.warning("%s", clean_msg)
    else:
        logger.info("%s", clean_msg)
    return line


def reset_logging_for_tests() -> None:
    """Close and detach handlers (for clean test teardown on Windows)."""
    global _CONFIGURED
    with _LOG_LOCK:
        root_logger = logging.getLogger("onluyen")
        for h in list(root_logger.handlers):
            try:
                h.close()
            except Exception:
                pass
            root_logger.removeHandler(h)
        _CONFIGURED = False
