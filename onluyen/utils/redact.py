"""Sensitive credential/token redaction across logs, traces, and HTTP error output.

Public interface:
- ``register_secret(value, label='[REDACTED]')``: register dynamic runtime secrets for scrubbing.
- ``clear_registered_secrets()``: reset registered secrets (used in tests).
- ``redact_message(value, extra_secrets=())``: scrub tokens, API keys, webhooks, licenses, passwords.
- ``RedactFilter``: ``logging.Filter`` subclass scrubbing log records cleanly.
"""

from __future__ import annotations

import logging
import re
import threading
from typing import Iterable

_SECRET_LOCK = threading.RLock()
_REGISTERED_SECRETS: dict[str, str] = {}
_ACCOUNT_CTX = threading.local()

_WEBHOOK_RE = re.compile(
    r"(https://(?:(?:ptb|canary)\.)?discord(?:app)?\.com/api(?:/v\d+)?/webhooks/\d+/)[A-Za-z0-9._-]+",
    re.IGNORECASE,
)
_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-=]{12,}", re.IGNORECASE)
_BOT_AUTH_RE = re.compile(r"(Bot\s+)[A-Za-z0-9._\-]{16,}", re.IGNORECASE)
_DISCORD_TOKEN_RE = re.compile(r"\b[MN][A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{4,10}\.[A-Za-z0-9_\-]{20,}\b")
_GEMINI_KEY_RE = re.compile(r"\b(AIza[0-9A-Za-z_\-]{20,})\b")
_OPENAI_KEY_RE = re.compile(r"\b(sk-[A-Za-z0-9_\-]{20,})\b")
_GROQ_KEY_RE = re.compile(r"\b(gsk_[A-Za-z0-9_\-]{20,})\b")
_GITHUB_PAT_RE = re.compile(r"\b((?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")
_LICENSE_KEY_RE = re.compile(r"\b(ONL-[A-Z2-7]{12,}-[A-Z2-7]{6,})\b")
_KV_SECRET_RE = re.compile(
    r"""(["']?(?:password|mat_khau|pass|pin|lan_access_pin|token|bot_token|api_key|secret)["']?\s*[:=]\s*["'])([^"'\r\n]{2,})(["'])""",
    re.IGNORECASE,
)


def set_thread_account_secrets(secrets: Iterable[str]) -> None:
    """Bind per-worker credential values on the current thread for log scrubbing."""
    _ACCOUNT_CTX.secrets = tuple(str(s) for s in secrets if s and len(str(s)) >= 2)


def get_thread_account_secrets() -> tuple[str, ...]:
    """Return active thread-local secrets bound by the current account worker."""
    return tuple(getattr(_ACCOUNT_CTX, "secrets", ()) or ())


def register_secret(value: str, replacement: str = "[REDACTED]") -> None:
    """Register a runtime secret (minimum length 4) to strip from every redacted message."""
    s = str(value or "")
    if len(s) < 4:
        return
    with _SECRET_LOCK:
        _REGISTERED_SECRETS[s] = replacement


def clear_registered_secrets() -> None:
    """Clear registered runtime secrets (primarily for test isolation)."""
    with _SECRET_LOCK:
        _REGISTERED_SECRETS.clear()


def redact_message(value: object, extra_secrets: Iterable[str] = ()) -> str:
    """Scrub passwords, API keys, Discord tokens/webhooks, GitHub PATs, and signed licenses."""
    text = str(value)
    if not text:
        return ""

    for secret in get_thread_account_secrets():
        if secret and len(secret) >= 2:
            text = text.replace(secret, "[REDACTED]")

    for secret in extra_secrets:
        s = str(secret or "")
        if len(s) >= 2:
            text = text.replace(s, "[REDACTED]")

    with _SECRET_LOCK:
        snapshot = sorted(_REGISTERED_SECRETS.items(), key=lambda kv: len(kv[0]), reverse=True)
    for secret, repl in snapshot:
        if secret in text:
            text = text.replace(secret, repl)

    text = _WEBHOOK_RE.sub(r"\1[REDACTED_WEBHOOK]", text)
    text = _BEARER_RE.sub(r"\1[REDACTED_TOKEN]", text)
    text = _BOT_AUTH_RE.sub(r"\1[REDACTED_BOT_TOKEN]", text)
    text = _DISCORD_TOKEN_RE.sub("[REDACTED_BOT_TOKEN]", text)
    text = _GEMINI_KEY_RE.sub("[REDACTED_API_KEY]", text)
    text = _OPENAI_KEY_RE.sub("[REDACTED_API_KEY]", text)
    text = _GROQ_KEY_RE.sub("[REDACTED_API_KEY]", text)
    text = _GITHUB_PAT_RE.sub("[REDACTED_GITHUB_TOKEN]", text)
    text = _LICENSE_KEY_RE.sub("ONL-[REDACTED]", text)
    text = _KV_SECRET_RE.sub(r"\1[REDACTED]\3", text)
    return text


class RedactFilter(logging.Filter):
    """Logging filter that guarantees formatted log messages and args do not leak secrets."""

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        record.msg = redact_message(msg)
        record.args = None
        if record.exc_info:
            # Render & redact traceback text rather than leaking secret values in exception args
            fmt = logging.Formatter()
            exc_text = fmt.formatException(record.exc_info)
            record.exc_text = redact_message(exc_text)
            record.exc_info = None
        return True
