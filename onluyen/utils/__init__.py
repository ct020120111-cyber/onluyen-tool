"""Utility primitives for paths, secret redaction, atomic I/O, logging, HTTP, and QR codes."""

from .paths import AppPaths, detect_platform, get_paths, migrate_storage_layout, set_paths_override
from .redact import RedactFilter, redact_message, register_secret

__all__ = [
    "AppPaths",
    "RedactFilter",
    "detect_platform",
    "get_paths",
    "migrate_storage_layout",
    "redact_message",
    "register_secret",
    "set_paths_override",
]
