"""Lazy wrapper for optional offline speech-to-text using ``faster-whisper``.

Never imports heavy libraries at startup; gracefully informs user on Termux or missing package.
"""

from __future__ import annotations

import base64
import importlib.util
import os
import tempfile
import threading
from typing import Any

from ..utils.paths import detect_platform
from .filters import clean

_MODEL_LOCK = threading.Lock()
_LOADED_MODELS: dict[str, Any] = {}


def is_local_whisper_supported() -> tuple[bool, str]:
    """Check whether local ``faster_whisper`` is both platform-supported and installed."""
    plat = detect_platform()
    if plat.is_termux:
        return False, "Local Whisper không khả thi trên Termux/Android; hãy dùng Gemini hoặc Groq API."
    try:
        installed = importlib.util.find_spec("faster_whisper") is not None
    except Exception:
        installed = False
    if not installed:
        return (
            False,
            "Chưa cài thư viện tùy chọn faster-whisper. Chạy: python run.py --install-optional whisper",
        )
    return True, "Sẵn sàng"


def transcribe_with_local_whisper(audio_b64: str, mime: str = "audio/mpeg") -> tuple[bool, str]:
    """Transcribe base64 audio locally using ``faster_whisper`` if installed and supported."""
    ok_env, reason = is_local_whisper_supported()
    if not ok_env:
        return False, reason

    try:
        from faster_whisper import WhisperModel  # type: ignore[import-not-found]
    except Exception:
        return False, "faster_whisper_not_installed"

    try:
        audio_bytes = base64.b64decode(audio_b64, validate=False)
    except Exception:
        return False, "bad_audio_base64"

    base_mime = (mime or "audio/mpeg").split(";")[0].lower()
    ext = {
        "audio/mpeg": "mp3",
        "audio/mp3": "mp3",
        "audio/wav": "wav",
        "audio/x-wav": "wav",
        "audio/webm": "webm",
        "audio/ogg": "ogg",
        "audio/mp4": "m4a",
        "audio/aac": "aac",
    }.get(base_mime, "mp3")

    model_name = os.getenv("ONLUYEN_WHISPER_MODEL", "small").strip() or "small"
    try:
        with _MODEL_LOCK:
            model = _LOADED_MODELS.get(model_name)
            if model is None:
                model = WhisperModel(model_name, device="cpu", compute_type="int8")
                _LOADED_MODELS[model_name] = model
    except Exception as exc:
        return False, f"local_model_error: {str(exc)[:140]}"

    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=f".{ext}")
    try:
        tmp.write(audio_bytes)
        tmp.close()
        segments, _info = model.transcribe(tmp.name, vad_filter=True)
        text = clean(" ".join(seg.text for seg in segments))
    except Exception as exc:
        return False, f"local_transcribe_error: {str(exc)[:140]}"
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass

    return (True, text) if text else (False, "empty_transcript")
