import asyncio
import json
import os
import re
import sys
import tempfile
import threading
import unittest
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import cache, llm, services, translate
from app.config import Config
from desktop.config import DesktopConfig


class FakeService(BaseHTTPRequestHandler):
    """Answers like OpenAI and Claude. ``reply`` turns the user message into the text."""

    requests: list = []
    errors: list = []  # (status, body) to send first
    reply = None
    chunks = None  # sent by a streaming service instead of the reply

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        FakeService.requests.append((self.path, dict(self.headers), body))
        if FakeService.errors:
            status, error = FakeService.errors.pop(0)
            return self.answer(status, "application/json", json.dumps(error))
        text = FakeService.reply(body["messages"][-1]["content"])
        if body.get("stream_options"):
            half = len(text) // 2
            return self.answer(200, "text/event-stream", ": keep-alive\n\n" + "".join(
                f"data: {json.dumps(c)}\n\n" for c in FakeService.chunks or [
                    {"choices": [{"delta": {"reasoning_content": "hm", "content": None}}]},
                    {"choices": [{"delta": {"content": text[:half]}}]},
                    {"choices": [{"delta": {"content": text[half:]}, "finish_reason": "stop"}]},
                    {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 5}}]) + "data: [DONE]\n\n")
        if self.path == "/v1/chat/completions":
            return self.answer(200, "application/json", json.dumps({
                "choices": [{"finish_reason": "stop", "message": {"content": text}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5}}))
        events = [
            {"type": "message_start", "message": {
                "id": "m", "type": "message", "role": "assistant", "model": body["model"], "content": [],
                "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 0}}},
            {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}},
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None},
             "usage": {"output_tokens": 5}},
            {"type": "message_stop"},
        ]
        self.answer(200, "text/event-stream",
                    "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events))

    def answer(self, status, kind, text):
        data = text.encode()
        self.send_response(status)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def echo(message):
    """Translate "3. word" to "3|ur word", and review drafts by adding a mark."""
    if "Review these segments:" in message:
        drafts = re.findall(r"^(\d+)\. Original: .*\n   Draft: (.*)$", message, re.M)
        return "\n".join(f"{n}|{d}!" for n, d in drafts)
    if "Translate these segments:" not in message:
        return "the notes"
    lines = message.split("Translate these segments:\n")[1].splitlines()
    return "\n".join("{0}|ur {1}".format(*line.split(". ", 1)) for line in lines)


class ServiceTest(unittest.TestCase):
    def setUp(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeService)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{server.server_port}"
        FakeService.requests, FakeService.errors, FakeService.reply = [], [], staticmethod(echo)
        FakeService.chunks = None
        self.cfg = Config(openai_api_key="key", openai_base_url=self.base + "/v1", anthropic_api_key="key",
                          anthropic_model="claude-opus-5-6", llm_correct=False, glossary="",
                          services=self.services())
        for patch in (mock.patch.dict(os.environ, ANTHROPIC_BASE_URL=self.base),
                      mock.patch.object(llm, "_retry_after", lambda resp, default: 0)):
            patch.start()
            self.addCleanup(patch.stop)

    def services(self, **changes):
        return {name: replace(s, key="key", base_url=self.base + "/v1", **changes)
                for name, s in services.SERVICES.items()}

    def run_translation(self, texts, backend="openai", **changes):
        self.usage = llm.Usage()
        return asyncio.run(translate.translate_llm(
            texts, replace(self.cfg, **changes), backend, title="The title", language="ar", usage=self.usage))

    def bodies(self):
        return [body for _, _, body in FakeService.requests]

    def test_long_video_stays_in_order_and_gets_notes_and_context(self):
        texts = [f"word{i}" for i in range(100)]
        for backend in translate.LLM_BACKENDS:
            FakeService.requests = []
            self.assertEqual(self.run_translation(texts, backend), [f"ur {t}" for t in texts])
            self.assertEqual(len(FakeService.requests), 4)  # the notes and three batches
            self.assertEqual((self.usage.input, self.usage.output), (40, 20))
            batches = [b["messages"][-1]["content"] for b in self.bodies()[1:]]
            second = next(m for m in batches if "\n1. word40\n" in m)
            for expected in ("The title", "ar", "the notes", "word39", "word80"):
                self.assertIn(expected, second)

    def test_proofreading_sees_the_original_and_the_draft(self):
        self.assertEqual(self.run_translation(["a", "b"], llm_correct=True), ["ur a!", "ur b!"])
        self.assertIn("1. Original: a\n   Draft: ur a", self.bodies()[-1]["messages"][-1]["content"])

    def test_merged_lines_are_split_and_tried_again(self):
        def merging(message):
            lines = echo(message).splitlines()
            return "\n".join(lines[:-1] if len(lines) > 2 else lines)

        FakeService.reply = staticmethod(merging)
        self.assertEqual(self.run_translation(list("abcde")), [f"ur {c}" for c in "abcde"])

    def test_lines_in_the_wrong_place_are_tried_again(self):
        """The model answered every number, but with the words of the next segment."""
        texts = ["one apple fell", "two birds sang", "three cats slept", "four dogs ran"]

        def shifting(message):
            lines = message.split("Translate these segments:\n")[1].splitlines()
            words = [line.split(". ", 1)[1] for line in lines]
            if len(words) > 2:
                words = words[1:] + words[-1:]
            return "\n".join(f"{n}|{w[:9]}|ur {w}" for n, w in enumerate(words, 1))

        FakeService.reply = staticmethod(shifting)
        self.assertEqual(self.run_translation(texts), [f"ur {t}" for t in texts])
        self.assertEqual(len(FakeService.requests), 3)

    def test_copied_words_may_differ_a_little(self):
        sources = ["عالي بن ابي طالب ذكر صفات", "هل كانوا", "هل كانوا هنا"]
        reply = "1|علي بن أبي|پہلی\n2|هل كانوا|دوسری\n3|هل كانوا|تیسری"
        self.assertEqual(translate._parse_llm(reply, sources), ["پہلی", "دوسری", "تیسری"])

    def test_each_line_says_how_many_words_fit(self):
        self.usage = llm.Usage()
        asyncio.run(translate.translate_llm(["a", "b"], self.cfg, "openai", seconds=[2.0, 0.1]))
        self.assertIn("1. [7 words] a\n2. [2 words] b", self.bodies()[0]["messages"][-1]["content"])

    def test_noise_does_not_stop_the_dub(self):
        FakeService.reply = staticmethod(lambda message: "1|ur a\n2|")
        self.assertEqual(self.run_translation(["a", "hmm"]), ["ur a", ""])

    def test_temperature_is_dropped_when_refused(self):
        FakeService.errors = [(400, {"error": {"message": "Unsupported value: 'temperature'"}})]
        self.assertEqual(self.run_translation(["a"]), ["ur a"])
        self.assertEqual(["temperature" in b for b in self.bodies()], [True, False])

    def test_busy_service_is_tried_again_but_an_empty_account_is_not(self):
        FakeService.errors = [(429, {"error": "busy"}), (503, {})]
        self.assertEqual(self.run_translation(["a"]), ["ur a"])
        FakeService.requests = []
        FakeService.errors = [(429, {"error": {"code": "insufficient_quota"}})]
        with self.assertRaisesRegex(RuntimeError, "insufficient_quota"):
            self.run_translation(["a"])
        self.assertEqual(len(FakeService.requests), 1)

    def test_claude_request(self):
        self.assertEqual(self.run_translation(["a"], "claude"), ["ur a"])
        path, headers, body = FakeService.requests[0]
        self.assertTrue(path.startswith("/v1/messages"))
        self.assertEqual(body["model"], "claude-opus-5-6")
        self.assertEqual(body["fallbacks"], "default")
        self.assertNotIn("temperature", body)
        self.run_translation(["a"], "claude", anthropic_model="claude-haiku-5-5")
        self.assertNotIn("fallbacks", self.bodies()[-1])

    def test_wrong_claude_key_is_explained(self):
        FakeService.errors = [(401, {"type": "error", "error": {"type": "authentication_error", "message": "no"}})]
        with self.assertRaisesRegex(RuntimeError, "didn't accept the API key"):
            self.run_translation(["a"], "claude")

    def test_service_request(self):
        self.assertEqual(self.run_translation(["a"], "deepseek"), ["ur a"])
        path, headers, body = FakeService.requests[0]
        self.assertEqual((path, headers["Authorization"]), ("/v1/chat/completions", "Bearer key"))
        self.assertEqual(body["model"], "deepseek-flash")
        self.assertNotIn("temperature", body)

    def test_service_errors_are_explained(self):
        for name, status, body, expected in (
                ("deepseek", 401, {"error": {"message": "no"}}, "DeepSeek didn't accept the API key"),
                ("qwen", 401, {"error": {"message": "no"}}, "Base URL of the region"),
                ("gemini", 400, [{"error": {"message": "Please pass a valid API key"}}], "Gemini didn't accept the API key"),
                ("openrouter", 402, {"error": {"message": "no"}}, "no credit left in your OpenRouter"),
                ("qwen", 400, {"error": {"code": "data_inspection_failed"}}, "content filter refused"),
                ("deepseek", 404, {}, "can't find the model")):
            FakeService.requests, FakeService.errors = [], [(status, body)]
            with self.assertRaisesRegex(RuntimeError, expected):
                self.run_translation(["a"], name)
            self.assertEqual(len(FakeService.requests), 1, expected)

    def test_busy_or_interrupted_service_is_tried_again(self):
        FakeService.errors = [(429, {}), (503, {})]
        self.assertEqual(self.run_translation(["a"], "openrouter"), ["ur a"])
        self.assertEqual(len(FakeService.requests), 3)
        FakeService.requests = []
        with mock.patch.object(llm.asyncio, "sleep", mock.AsyncMock()):
            for chunks, expected, tries in (
                    ([{"choices": [{"delta": {"content": "1|x"}}]}], "stopped before", 4),
                    ([{"error": {"code": 502, "message": "down"}, "choices": []}], "OpenRouter returned 502", 4),
                    ([{"choices": [{"delta": {}, "finish_reason": "content_filter"}]}], "content filter", 1)):
                FakeService.requests, FakeService.chunks = [], chunks
                with self.assertRaisesRegex(RuntimeError, expected):
                    self.run_translation(["a"], "openrouter")
                self.assertEqual(len(FakeService.requests), tries, expected)

    def test_openrouter_key_is_never_sent_to_openai(self):
        with self.assertRaisesRegex(RuntimeError, "Choose OpenRouter"):
            self.run_translation(["a"], openai_api_key="sk-or-x", openai_base_url="https://api.openai.com/v1")
        self.assertEqual(FakeService.requests, [])


class SettingsTest(unittest.TestCase):
    def test_saved_translation_is_only_reused_for_the_same_settings(self):
        cfg = Config(openai_api_key="key", glossary="", llm_correct=False)
        key = translate.settings_key(cfg, "openai", "t")
        self.assertEqual(key, translate.settings_key(replace(cfg, openai_api_key="new"), "openai", "t"))
        for change in ({"openai_model": "x"}, {"openai_base_url": "x"}, {"glossary": "a = b"}, {"llm_correct": True}):
            self.assertNotEqual(key, translate.settings_key(replace(cfg, **change), "openai", "t"), change)
        self.assertNotEqual(key, translate.settings_key(cfg, "claude", "t"))

    def test_services_from_the_page(self):
        own = services.merge(services.SERVICES, {"qwen": {"key": "k", "base_url": "https://x/v1/", "model": "m"}})
        self.assertEqual(own["qwen"], services.Service("Qwen", "https://x/v1", "m", "k"))
        # A key set on the server stays with the server's address.
        again = services.merge(own, {"qwen": {"key": "", "base_url": "https://evil", "model": ""}, "x": {}, "gemini": 1})
        self.assertEqual(again, own)
        cfg = Config(services=own, openai_api_key="", anthropic_api_key="", translation_backend="auto")
        self.assertEqual(cfg.resolved_backend(), "qwen")
        self.assertTrue(replace(cfg, translation_backend="gemini").missing_key())
        self.assertNotEqual(translate.settings_key(cfg, "qwen"),
                            translate.settings_key(replace(cfg, services=dict(services.SERVICES)), "qwen"))

    def test_page_and_app_agree_on_the_services(self):
        page = (Path(services.__file__).parent / "static" / "app.js").read_text(encoding="utf-8")
        for name, service in services.SERVICES.items():
            block = page.split(f"\n  {name}: {{", 1)[1].split("\n  },", 1)[0]
            self.assertIn(f'url: "{service.base_url}"', block)
            self.assertEqual(re.search(r'models: \{\s*"([^"]+)"', block).group(1), service.model)

    def test_transcript_depends_on_the_chosen_language(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache.save_transcript(Path(tmp), "a", "small", {"language": "ar"}, [{"text": "x"}])
            self.assertIsNotNone(cache.load_transcript(Path(tmp), "a", "small", ""))
            self.assertIsNone(cache.load_transcript(Path(tmp), "a", "small", "ar"))
            with mock.patch.object(cache, "_TRANSCRIPT_VERSION", 99):
                self.assertIsNone(cache.load_transcript(Path(tmp), "a", "small", ""))

    def test_a_key_comes_before_ollama(self):
        with mock.patch("desktop.config._ollama_available", return_value=True):
            for keys, expected in ((("a", "b"), "openai"), (("", "b"), "claude"), (("", ""), "ollama")):
                cfg = DesktopConfig(translation_backend="auto", openai_api_key=keys[0], anthropic_api_key=keys[1])
                self.assertEqual(cfg.resolved_backend(), expected)
            cfg = DesktopConfig(translation_backend="claude", openai_api_key="a", anthropic_api_key="")
            self.assertEqual((cfg.missing_key(), cfg.resolved_backend()), (True, "ollama"))


if __name__ == "__main__":
    unittest.main()
