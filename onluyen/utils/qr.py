"""QR code rendering (terminal ASCII & SVG/URI) for LAN dashboard onboarding.

Uses pure-Python ``segno`` when available and degrades gracefully if absent.
"""

from __future__ import annotations

import io
import os


def render_qr_terminal(url: str) -> str:
    """Return a compact ASCII/Unicode QR block for terminal output, or empty string if unavailable."""
    if os.environ.get("ONLUYEN_NO_QR") == "1" or not url:
        return ""
    try:
        import segno  # type: ignore[import-not-found]
    except ImportError:
        return ""
    buf = io.StringIO()
    qr = segno.make(url, error="l")
    qr.terminal(out=buf, compact=True, border=1)
    return buf.getvalue()


def render_qr_svg(url: str, scale: int = 4) -> str:
    """Return an inline SVG string for browser/dashboard QR display, or empty string if unavailable."""
    if not url:
        return ""
    try:
        import segno  # type: ignore[import-not-found]
    except ImportError:
        return ""
    buf = io.BytesIO()
    qr = segno.make(url, error="m")
    qr.save(buf, kind="svg", scale=max(2, int(scale)), border=2, xmldecl=False)
    return buf.getvalue().decode("utf-8", errors="replace")
