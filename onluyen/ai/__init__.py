"""AI clients (Gemini, OpenAI, Groq, local Whisper), Web AI adapter, and quality filters."""

from .clients import AIClientError, AIResponse, ask_ai_via_api, ask_gemini_api, ask_openai_api
from .filters import (
    clean,
    clean_ai_answer,
    clean_rewrite_answer,
    extract_mcq_letter,
    extract_rewrite_cue,
    flip_truefalse,
    is_partial_ai_response,
    is_refusal_response,
    is_transient_ai_message,
    is_valid_final_response,
    looks_incomplete_ai_text,
    looks_like_ai_error,
    normalize_ai_text,
    parse_tf,
)
from .web_ai import ask_web_ai
from .whisper_local import is_local_whisper_supported, transcribe_with_local_whisper

__all__ = [
    "AIClientError",
    "AIResponse",
    "ask_ai_via_api",
    "ask_gemini_api",
    "ask_openai_api",
    "ask_web_ai",
    "clean",
    "clean_ai_answer",
    "clean_rewrite_answer",
    "extract_mcq_letter",
    "extract_rewrite_cue",
    "flip_truefalse",
    "is_local_whisper_supported",
    "is_partial_ai_response",
    "is_refusal_response",
    "is_transient_ai_message",
    "is_valid_final_response",
    "looks_incomplete_ai_text",
    "looks_like_ai_error",
    "normalize_ai_text",
    "parse_tf",
    "transcribe_with_local_whisper",
]
