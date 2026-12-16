"""Bounded JPEG-to-MJPEG-AVI screen recorder for browser sessions with storage caps."""

from __future__ import annotations

import base64
import struct
import threading
import time
from pathlib import Path
from typing import Any

MAX_RECORDING_BYTES_DEFAULT = 250 * 1024 * 1024
MAX_RECORDING_SECONDS_DEFAULT = 30 * 60


def jpeg_dimensions(jpeg_bytes: bytes) -> tuple[int, int]:
    """Parse JPEG SOF header to extract ``(width, height)`` without external libs."""
    if len(jpeg_bytes) < 4 or jpeg_bytes[:2] != b"\xff\xd8":
        return 1280, 720
    i = 2
    n = len(jpeg_bytes)
    while i + 4 <= n:
        if jpeg_bytes[i] != 0xFF:
            break
        while i < n and jpeg_bytes[i] == 0xFF:
            i += 1
        if i >= n:
            break
        marker = jpeg_bytes[i]
        i += 1
        if marker in (0xD8, 0xD9) or (0xD0 <= marker <= 0xD7):
            continue
        if i + 2 > n:
            break
        seg_len = struct.unpack(">H", jpeg_bytes[i : i + 2])[0]
        if seg_len < 2 or i + seg_len > n:
            break
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            if i + 7 <= n:
                height, width = struct.unpack(">HH", jpeg_bytes[i + 3 : i + 7])
                return max(64, width), max(64, height)
        i += seg_len
    return 1280, 720


class MJPEGAVIWriter:
    """Streaming MJPEG-in-AVI writer enforcing size & duration limits."""

    def __init__(
        self,
        path: Path | str,
        fps: float = 2.0,
        max_bytes: int = MAX_RECORDING_BYTES_DEFAULT,
    ) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.temp_path = self.path.with_name(self.path.name + ".part")
        self.fps = max(1.0, float(fps))
        self.max_bytes = max(1024 * 1024, int(max_bytes))
        self.frames: list[tuple[int, int]] = []
        self.width = 0
        self.height = 0
        self.closed = False
        self.fh = self.temp_path.open("wb+")
        self.fh.write(b"\x00" * 4096)
        self._movi_start = 4096

    def _chunk(self, fourcc: bytes, payload: bytes) -> bytes:
        pad = b"\x00" if (len(payload) & 1) else b""
        return fourcc + struct.pack("<I", len(payload)) + payload + pad

    def _list_begin(self, list_type: bytes) -> int:
        pos = self.fh.tell()
        self.fh.write(b"LIST\x00\x00\x00\x00" + list_type)
        return pos

    def _list_end(self, pos: int) -> None:
        end = self.fh.tell()
        self.fh.seek(pos + 4)
        self.fh.write(struct.pack("<I", end - pos - 8))
        self.fh.seek(end)

    def write_frame(self, jpeg_bytes: bytes) -> bool:
        """Append one JPEG frame; returns False if ``max_bytes`` budget would be exceeded."""
        if self.closed or not jpeg_bytes:
            return False
        if self.fh.tell() + len(jpeg_bytes) > self.max_bytes:
            return False
        if not self.width or not self.height:
            self.width, self.height = jpeg_dimensions(jpeg_bytes)
        offset = self.fh.tell() - self._movi_start
        self.fh.write(b"00dc" + struct.pack("<I", len(jpeg_bytes)) + jpeg_bytes)
        if len(jpeg_bytes) & 1:
            self.fh.write(b"\x00")
        self.frames.append((offset, len(jpeg_bytes)))
        return True

    def close(self) -> Path | None:
        if self.closed:
            return self.path if self.path.exists() else None
        self.closed = True
        try:
            if not self.frames:
                self.fh.close()
                self.temp_path.unlink(missing_ok=True)
                return None
            movi_end = self.fh.tell()
            idx = b"".join(struct.pack("<4sIII", b"00dc", 0x10, off, sz) for off, sz in self.frames)
            self.fh.write(self._chunk(b"idx1", idx))
            file_end = self.fh.tell()

            self.fh.seek(0)
            self.fh.write(b"RIFF" + struct.pack("<I", file_end - 8) + b"AVI ")
            hdrl = self._list_begin(b"hdrl")
            avih = struct.pack(
                "<14I",
                int(1_000_000 / self.fps),
                self.width * self.height * 3,
                0,
                0x10,
                len(self.frames),
                0,
                1,
                1048576,
                self.width,
                self.height,
                0,
                0,
                0,
                0,
            )
            self.fh.write(self._chunk(b"avih", avih))
            strl = self._list_begin(b"strl")
            strh = struct.pack(
                "<4s4sIHH8I4h",
                b"vids",
                b"MJPG",
                0,
                0,
                0,
                0,
                100,
                int(self.fps * 100),
                0,
                len(self.frames),
                1048576,
                0,
                0,
                0,
                0,
                self.width,
                self.height,
            )
            self.fh.write(self._chunk(b"strh", strh))
            strf = struct.pack("<IIIHH4sIIIII", 40, self.width, self.height, 1, 24, b"MJPG", self.width * self.height * 3, 0, 0, 0, 0)
            self.fh.write(self._chunk(b"strf", strf))
            self._list_end(strl)
            self._list_end(hdrl)

            pad = self._movi_start - self.fh.tell() - 12
            if pad >= 0:
                self.fh.write(self._chunk(b"JUNK", b"\x00" * pad))
            self.fh.write(b"LIST" + struct.pack("<I", movi_end - self._movi_start) + b"movi")
            self.fh.close()
            self.temp_path.replace(self.path)
            return self.path
        except Exception:
            try:
                self.fh.close()
            except OSError:
                pass
            try:
                self.temp_path.unlink(missing_ok=True)
            except OSError:
                pass
            return None


def capture_browser_frame(cdp: Any) -> bytes | None:
    """Capture one JPEG frame via CDP ``Page.captureScreenshot``."""
    if cdp is None:
        return None
    try:
        res = cdp.call("Page.captureScreenshot", {"format": "jpeg", "quality": 70, "fromSurface": True}, timeout=6.0)
        b64 = res.get("data") or ""
        return base64.b64decode(b64) if b64 else None
    except Exception:
        return None


def record_loop(
    cdp: Any,
    output_path: Path,
    stop_event: threading.Event,
    fps: float = 2.0,
    max_seconds: int = MAX_RECORDING_SECONDS_DEFAULT,
    max_bytes: int = MAX_RECORDING_BYTES_DEFAULT,
) -> Path | None:
    """Continuously capture frames until stopped or duration/disk caps are reached."""
    writer = MJPEGAVIWriter(output_path, fps=fps, max_bytes=max_bytes)
    deadline = time.monotonic() + float(max_seconds)
    interval = 1.0 / max(1.0, float(fps))
    closed: Path | None = None
    try:
        while not stop_event.is_set() and time.monotonic() < deadline:
            frame = capture_browser_frame(cdp)
            if frame and not writer.write_frame(frame):
                break
            stop_event.wait(interval)
    finally:
        closed = writer.close()
    return closed
