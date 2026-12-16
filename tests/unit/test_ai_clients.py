"""Unit tests for AI HTTP clients, fallback chain, secret redaction, and listening transcription."""

from __future__ import annotations

import base64
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

from onluyen.ai import clients as ai_clients
from onluyen.ai.clients import (
    AIClientError,
    ask_ai_via_api,
    ask_gemini_api,
    ask_openai_api,
    build_ai_prompt,
    instruction_for,
)
from onluyen.ai.whisper_local import is_local_whisper_supported
from onluyen.config import ConfigStore
from onluyen.core.listening import (
    data_url_parts,
    load_listening_cache,
    save_listening_cache,
    transcribe_audio,
    transcribe_current_listening,
)
from onluyen.utils.paths import build_paths


class _FakeAIHandler(BaseHTTPRequestHandler):
    mode = "ok"
    captured_paths: list[str] = []

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or "0")
        raw = self.rfile.read(length) if length else b"{}"
        _FakeAIHandler.captured_paths.append(self.path)
        if _FakeAIHandler.mode == "quota" and "generateContent" in self.path:
            self.send_response(429)
            self.end_headers()
            self.wfile.write(b'{"error":{"message":"Quota exceeded"}}')
            return
        if _FakeAIHandler.mode == "bad_key":
            self.send_response(403)
            self.end_headers()
            self.wfile.write(b'{"error":{"message":"API key invalid"}}')
            return
        if "generateContent" in self.path:
            body = {"candidates": [{"content": {"parts": [{"text": "Đáp án: B"}]}}]}
        elif "/audio/transcriptions" in self.path:
            body = {"text": "Speaker 1: Hello students."}
        else:
            req = json.loads(raw.decode("utf-8"))
            txt = "It was not until yesterday that I realized." if "rewrite" in str(req).lower() else "Đáp án: C"
            body = {"output_text": txt}
        raw_out = json.dumps(body).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw_out)))
        self.end_headers()
        self.wfile.write(raw_out)

    def log_message(self, format: str, *args: object) -> None:
        return


class TestAIClients(unittest.TestCase):
    def setUp(self) -> None:
        _FakeAIHandler.mode = "ok"
        _FakeAIHandler.captured_paths = []
        self.server = HTTPServer(("127.0.0.1", 0), _FakeAIHandler)
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def test_instruction_and_prompt_formats(self) -> None:
        inst, tok = instruction_for("mcq", "Câu 1: Thủ đô Việt Nam?")
        self.assertIn("Đáp án: X", inst)
        self.assertEqual(tok, 32)
        en_inst, _ = instruction_for("essay", "[Response language: English]\nExplain OOP.")
        self.assertIn("IN ENGLISH", en_inst)
        cue_inst, _ = instruction_for("rewrite", "Rewrite the sentence.\n-> Not until ________")
        self.assertIn("Not until", cue_inst)
        prompt = build_ai_prompt(inst, "Câu 1")
        self.assertTrue(prompt.endswith("Câu 1"))

    def test_gemini_and_openai_http_success_and_errors(self) -> None:
        gem_url = f"http://127.0.0.1:{self.port}/v1beta/models/{{model}}:generateContent"
        oa_url = f"http://127.0.0.1:{self.port}/v1/responses"
        with patch.object(ai_clients, "API_BASE", gem_url), patch.object(
            ai_clients, "OPENAI_API_URL", oa_url
        ), patch("onluyen.utils.net.time.sleep", return_value=None):
            res_g = ask_gemini_api("AIzaFakeTestKeySecret12345", "gemini-2.0-flash", "Câu 1", "mcq")
            self.assertEqual(res_g.text, "Đáp án: B")
            self.assertEqual(res_g.provider, "gemini")

            res_o = ask_openai_api("sk-test-fakekey-12345", "Câu 2", "mcq")
            self.assertEqual(res_o.text, "Đáp án: C")

            _FakeAIHandler.mode = "bad_key"
            with self.assertRaises(AIClientError) as ctx:
                ask_gemini_api("AIzaFakeTestKeySecret12345", "gemini-2.0-flash", "Câu 1", "mcq")
            self.assertEqual(ctx.exception.kind, "invalid_key")
            self.assertNotIn("AIzaFakeTestKeySecret12345", str(ctx.exception))

    def test_fallback_chain_quota_to_openai(self) -> None:
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            paths = build_paths(Path(tmp))
            cfg = ConfigStore(paths=paths)
            cfg.save_api_key_file("gemini", "AIzaFakeQuotaKey99999")
            cfg.save_api_key_file("openai", "sk-fallback-fake-99999")
            _FakeAIHandler.mode = "quota"
            gem_url = f"http://127.0.0.1:{self.port}/v1beta/models/{{model}}:generateContent"
            oa_url = f"http://127.0.0.1:{self.port}/v1/responses"
            with patch.object(ai_clients, "API_BASE", gem_url), patch.object(
                ai_clients, "OPENAI_API_URL", oa_url
            ), patch("onluyen.utils.net.time.sleep", return_value=None):
                res = ask_ai_via_api("Câu 1", "mcq", provider="gemini", fallback=True, config=cfg)
            self.assertEqual(res.provider, "openai")
            self.assertEqual(res.text, "Đáp án: C")

    def test_listening_data_url_and_transcription_cache(self) -> None:
        import tempfile
        from pathlib import Path

        raw_b64 = base64.b64encode(b"FAKE_MP3_BYTES").decode("ascii")
        data_url = f"data:audio/mpeg;base64,{raw_b64}"
        mime, b64 = data_url_parts(data_url)
        self.assertEqual(mime, "audio/mpeg")
        self.assertEqual(b64, raw_b64)

        with tempfile.TemporaryDirectory() as tmp:
            paths = build_paths(Path(tmp))
            save_listening_cache({"abc": {"url": "https://ex/a.mp3", "transcript": "cached line"}}, paths=paths)
            loaded = load_listening_cache(paths=paths)
            self.assertEqual(loaded["abc"]["transcript"], "cached line")

            groq_url = f"http://127.0.0.1:{self.port}/v1/audio/transcriptions"
            with patch("onluyen.core.listening.GROQ_AUDIO_URL", groq_url):
                ok, text, used = transcribe_audio(data_url, provider_pref="groq", groq_key="gsk_fake_key_123456")
            self.assertTrue(ok)
            self.assertEqual(used, "groq")
            self.assertIn("Hello students", text)

            class _FakeAudioCDP:
                port = None

                def evaluate(self, expr: str, await_promise: bool = False, timeout: float = 20.0):
                    if "performance.getEntriesByType" in expr:
                        return {"ok": True, "candidates": [{"url": "https://cdn.example/track1.mp3", "kind": "element"}]}
                    return {"ok": True, "data": data_url}

            with patch("onluyen.core.listening.GROQ_AUDIO_URL", groq_url):
                ok1, tr1, _u, used1 = transcribe_current_listening(
                    _FakeAudioCDP(), "groq", "", "", "", groq_key="gsk_fake_key_123456", paths=paths
                )
                ok2, tr2, _u2, used2 = transcribe_current_listening(
                    _FakeAudioCDP(), "groq", "", "", "", groq_key="gsk_fake_key_123456", paths=paths
                )
            self.assertTrue(ok1 and ok2)
            self.assertEqual(tr1, tr2)
            self.assertEqual(used2, "cache")

    def test_whisper_local_probe_returns_tuple(self) -> None:
        ok, reason = is_local_whisper_supported()
        self.assertIsInstance(ok, bool)
        self.assertIsInstance(reason, str)


if __name__ == "__main__":
    unittest.main()
