"""Listening comprehension audio extraction, transcript caching, and transcription providers."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import time
import urllib.parse
from typing import Any

from onluyen.ai.filters import clean
from onluyen.ai.whisper_local import is_local_whisper_supported, transcribe_with_local_whisper
from onluyen.config import ConfigStore, get_config
from onluyen.core.cdp import CDP
from onluyen.core.selectors import JS_LISTENING_AUDIO, JS_LISTENING_FETCH
from onluyen.utils.atomic import atomic_write_json
from onluyen.utils.net import NetError, http_get_json, http_request
from onluyen.utils.paths import AppPaths, get_paths

LISTENING_MAX_AUDIO_BYTES = 20 * 1024 * 1024
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
OPENAI_AUDIO_URL = "https://api.openai.com/v1/audio/transcriptions"
GROQ_AUDIO_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
GROQ_WHISPER_MODEL = "whisper-large-v3-turbo"

LISTENING_PROMPT = (
    "Bạn là công cụ chép lời (transcript) bài nghe. Hãy nghe toàn bộ audio và chép lại "
    "chính xác lời thoại, giữ nguyên ngôn ngữ gốc (tiếng Anh, tiếng Việt...), không thêm "
    'nhận xét, không dịch, không tóm tắt. Nếu có nhiều người nói, có thể ghi "Speaker 1: ...". '
    "Chỉ trả về nội dung transcript."
)

_MIME_EXT_MAP = {
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/mp4": "m4a",
    "audio/aac": "aac",
}


def load_listening_cache(paths: AppPaths | None = None) -> dict[str, Any]:
    """Load persisted listening transcript cache safely."""
    target = (paths or get_paths()).listening_cache_file
    if not target.exists():
        return {}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_listening_cache(data: dict[str, Any], paths: AppPaths | None = None) -> None:
    """Persist up to the 200 most recent listening transcript entries atomically."""
    target = (paths or get_paths()).listening_cache_file
    items = list((data or {}).items())[-200:]
    atomic_write_json(target, dict(items))


def data_url_parts(value: str) -> tuple[str, str]:
    """Split a ``data:<mime>;base64,<payload>`` URL into ``(mime, b64)``."""
    match = re.match(r"^data:([^;,]*)(;base64)?,(.*)$", str(value or ""), re.S)
    if not match:
        return "", ""
    return (match.group(1) or "audio/mpeg"), (match.group(3) or "")


def gemini_transcript_from_payload(payload: dict[str, Any]) -> str:
    """Extract concatenated text parts from a Gemini audio transcription response."""
    candidates = payload.get("candidates") or [{}]
    if not isinstance(candidates, list) or not candidates:
        return ""
    first = candidates[0] if isinstance(candidates[0], dict) else {}
    parts = (first.get("content") or {}).get("parts") or []
    return clean("\n".join(str(p.get("text") or "") for p in parts if isinstance(p, dict)))


def transcribe_with_gemini(audio_b64: str, mime: str, api_key: str, model: str = "gemini-2.0-flash") -> tuple[bool, str]:
    """Transcribe base64 audio bytes using Gemini multimodal ``generateContent``."""
    if not api_key:
        return False, "missing_gemini_key"
    body = {
        "contents": [
            {
                "parts": [
                    {"text": LISTENING_PROMPT},
                    {"inline_data": {"mime_type": mime or "audio/mpeg", "data": audio_b64}},
                ]
            }
        ]
    }
    url = GEMINI_API_BASE.format(model=model or "gemini-2.0-flash") + "?key=" + urllib.parse.quote(api_key)
    try:
        resp = http_request(
            url,
            method="POST",
            headers={"Content-Type": "application/json"},
            data=json.dumps(body).encode("utf-8"),
            timeout=180.0,
            retries=1,
        )
        payload = resp.json()
    except (NetError, OSError, ValueError) as exc:
        return False, f"{type(exc).__name__}: {str(exc)[:160]}"
    text = gemini_transcript_from_payload(payload)
    return (True, text) if text else (False, "empty_transcript")


def transcribe_with_whisper_api(
    audio_b64: str,
    mime: str,
    api_key: str,
    endpoint: str,
    model: str,
    label: str,
) -> tuple[bool, str]:
    """Transcribe audio via an OpenAI-compatible ``/audio/transcriptions`` multipart endpoint."""
    if not api_key:
        return False, f"missing_{label}_key"
    try:
        audio_bytes = base64.b64decode(audio_b64, validate=False)
    except (ValueError, TypeError):
        return False, "bad_audio_base64"
    base_mime = (mime or "audio/mpeg").split(";")[0].lower()
    extension = _MIME_EXT_MAP.get(base_mime, "mp3")
    boundary = "----OnLuyenAudio" + secrets.token_hex(8)
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="model"\r\n\r\n{model}\r\n'.encode("utf-8"),
        f'--{boundary}\r\nContent-Disposition: form-data; name="response_format"\r\n\r\njson\r\n'.encode("utf-8"),
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="audio.{extension}"\r\n'
            f"Content-Type: {base_mime}\r\n\r\n"
        ).encode("utf-8"),
        audio_bytes,
        f"\r\n--{boundary}--\r\n".encode("utf-8"),
    ]
    try:
        resp = http_request(
            endpoint,
            method="POST",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": f"multipart/form-data; boundary={boundary}",
            },
            data=b"".join(parts),
            timeout=180.0,
            retries=1,
        )
        payload = resp.json()
    except (NetError, OSError, ValueError) as exc:
        return False, f"{type(exc).__name__}: {str(exc)[:160]}"
    text = clean(str(payload.get("text") or "")) if isinstance(payload, dict) else ""
    return (True, text) if text else (False, "empty_transcript")


def transcribe_audio(
    audio_data_url: str,
    provider_pref: str = "auto",
    gemini_key: str = "",
    gemini_model: str = "",
    openai_key: str = "",
    groq_key: str = "",
) -> tuple[bool, str, str]:
    """Try configured speech-to-text providers in priority order."""
    mime, audio_b64 = data_url_parts(audio_data_url)
    if not audio_b64:
        return False, "bad_audio_data", ""
    preference = str(provider_pref or "auto").lower()
    order = [preference] if preference in ("gemini", "openai", "groq", "local") else ["gemini", "groq", "openai", "local"]
    last_error = "no_provider"
    for provider in order:
        if provider == "gemini" and gemini_key:
            ok, text = transcribe_with_gemini(audio_b64, mime, gemini_key, gemini_model)
        elif provider == "groq" and groq_key:
            ok, text = transcribe_with_whisper_api(audio_b64, mime, groq_key, GROQ_AUDIO_URL, GROQ_WHISPER_MODEL, "groq")
        elif provider == "openai" and openai_key:
            ok, text = transcribe_with_whisper_api(audio_b64, mime, openai_key, OPENAI_AUDIO_URL, "whisper-1", "openai")
        elif provider == "local":
            ok, text = transcribe_with_local_whisper(audio_b64, mime)
        else:
            continue
        if ok:
            return True, text, provider
        last_error = text
    return False, last_error, ""


def listening_audio_state(cdp: CDP) -> dict[str, Any]:
    """Inspect active audio/video elements and network media resources."""
    try:
        state = cdp.evaluate(JS_LISTENING_AUDIO) or {}
        return state if isinstance(state, dict) else {}
    except Exception:
        return {}


def fetch_listening_audio(cdp: CDP, url: str) -> dict[str, Any]:
    """Fetch audio bytes in the browser context as a base64 data URL."""
    script = JS_LISTENING_FETCH.replace("__URL_JSON__", json.dumps(str(url), ensure_ascii=False)).replace(
        "__MAX__", str(LISTENING_MAX_AUDIO_BYTES)
    )
    try:
        return cdp.evaluate(script, await_promise=True, timeout=120.0) or {}
    except Exception as exc:
        return {"ok": False, "reason": f"{type(exc).__name__}: {str(exc)[:160]}"}


def media_tab_candidates(cdp: CDP) -> list[dict[str, str]]:
    """Find companion browser tabs playing raw audio files directly."""
    port = getattr(cdp, "port", None)
    if not port:
        return []
    try:
        tabs = http_get_json(f"http://127.0.0.1:{int(port)}/json/list", timeout=2.0) or []
    except Exception:
        return []
    out: list[dict[str, str]] = []
    for tab in tabs:
        if not isinstance(tab, dict) or tab.get("type") != "page":
            continue
        url = str(tab.get("url") or "")
        ws = str(tab.get("webSocketDebuggerUrl") or "")
        if not ws:
            continue
        if url.startswith("blob:") or url.startswith("data:audio") or re.search(
            r"\.(mp3|m4a|aac|ogg|wav|webm|opus)(\?|#|$)", url, re.I
        ):
            out.append({"url": url, "kind": "tab", "ws": ws})
    return out[:6]


def transcribe_current_listening(
    cdp: CDP,
    provider_pref: str,
    gemini_key: str,
    gemini_model: str,
    openai_key: str,
    groq_key: str = "",
    paths: AppPaths | None = None,
) -> tuple[bool, str, str, str]:
    """Fetch and transcribe the active question's audio track (with hash caching)."""
    state = listening_audio_state(cdp)
    candidates = list(state.get("candidates") or [])
    seen_urls = {str((item or {}).get("url") or "") for item in candidates}
    for extra in media_tab_candidates(cdp):
        if extra.get("url") and extra["url"] not in seen_urls:
            candidates.append(extra)
            seen_urls.add(extra["url"])
    if not candidates:
        return False, "no_audio", "", ""
    cache = load_listening_cache(paths=paths)
    last_error = "fetch_failed"
    for candidate in candidates:
        url = str((candidate or {}).get("url") or "")
        if not url:
            continue
        cache_key = hashlib.sha1(url.encode("utf-8")).hexdigest()
        cached = cache.get(cache_key)
        if isinstance(cached, dict) and cached.get("transcript"):
            return True, str(cached["transcript"]), url, "cache"
        ws = str((candidate or {}).get("ws") or "")
        if ws:
            extra_cdp: CDP | None = None
            try:
                extra_cdp = CDP(ws)
                extra_cdp.connect()
                fetched = fetch_listening_audio(extra_cdp, url)
            except Exception as exc:
                fetched = {"ok": False, "reason": f"{type(exc).__name__}: {str(exc)[:120]}"}
            finally:
                if extra_cdp is not None:
                    extra_cdp.close()
        else:
            fetched = fetch_listening_audio(cdp, url)
        if not fetched.get("ok"):
            last_error = str(fetched.get("reason") or "fetch_failed")
            continue
        ok, text, used = transcribe_audio(
            fetched.get("data") or "", provider_pref, gemini_key, gemini_model, openai_key, groq_key
        )
        if ok:
            cache[cache_key] = {
                "url": url[:500],
                "transcript": text[:12000],
                "provider": used,
                "at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            save_listening_cache(cache, paths=paths)
            return True, text, url, used
        last_error = text
    return False, last_error, "", ""


def augment_question_with_listening(
    cdp: CDP,
    qtext: str,
    config: ConfigStore | None = None,
    paths: AppPaths | None = None,
) -> tuple[str, str]:
    """Prepend audio transcript context to a question prompt when enabled and media is present."""
    cfg = config or get_config()
    if not cfg.get("listening_transcribe_enabled"):
        return qtext, ""
    if not listening_audio_state(cdp).get("candidates"):
        return qtext, ""
    gemini_key = cfg.read_api_key_file("gemini")
    openai_key = cfg.read_api_key_file("openai")
    groq_key = cfg.read_api_key_file("groq")
    local_ok, _local_reason = is_local_whisper_supported()
    if not (gemini_key or openai_key or groq_key or local_ok):
        print("[LISTENING] Audio detected but no Gemini/Groq/OpenAI key or local faster-whisper is configured.")
        return qtext, ""
    provider_pref = str(cfg.get("listening_transcribe_provider") or "auto")
    model = str(cfg.get("gemini_model") or "gemini-2.0-flash")
    ok, text, _url, used = transcribe_current_listening(
        cdp, provider_pref, gemini_key, model, openai_key, groq_key, paths=paths
    )
    if not ok:
        print(f"[LISTENING] Failed to transcribe listening audio ({text}).")
        return qtext, ""
    print(f"[LISTENING] Transcript ready via {used} ({len(text)} chars).")
    return f"[NỘI DUNG BÀI NGHE - transcript]\n{text}\n\n[CÂU HỎI]\n{qtext}", text
