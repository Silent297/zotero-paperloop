"""Unit tests for the narrow OpenAI-compatible translation backend."""
from __future__ import annotations

import io
import json
import time
from unittest.mock import patch

import unittest

from worker.paperloop_worker.codex_translator import TranslationError
from worker.paperloop_worker.http_translator import (OpenAIChatCaptionTranslator,
                                                     OpenAIChatTranslator,
                                                     TranslationCancelled)


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class HttpTranslatorTests(unittest.TestCase):
    def test_posts_one_chat_request_and_parses_content(self):
        body = json.dumps({"choices": [{"message": {"content": "中文一\n中文二\n"}}]}).encode("utf-8")
        with patch("worker.paperloop_worker.http_translator.urllib.request.urlopen",
                   return_value=_Response(body)) as opened:
            translator = OpenAIChatTranslator(base_url="http://local/v1", model="test-model")
            self.assertEqual(translator("### [1] A\n### [2] B\n", "sections/x.tex"),
                             ["中文一", "中文二"])
        request = opened.call_args.args[0]
        self.assertEqual(request.full_url, "http://local/v1/chat/completions")
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload["model"], "test-model")
        self.assertEqual(len(payload["messages"]), 1)

    def test_missing_environment_is_explicit(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(TranslationError) as caught:
                OpenAIChatTranslator.from_env()
        self.assertEqual(caught.exception.code, "ENV_DEPENDENCY_MISSING")

    def test_empty_dump_does_not_call_http(self):
        translator = OpenAIChatTranslator(base_url="http://local/v1", model="test-model")
        with patch("worker.paperloop_worker.http_translator.urllib.request.urlopen") as opened:
            self.assertEqual(translator("", "empty.tex"), [])
        opened.assert_not_called()

    def test_large_dump_is_translated_in_ordered_chunks(self):
        responses = [
            _Response(json.dumps({"choices": [{"message": {"content": "中一\n中二\n"}}]}).encode("utf-8")),
            _Response(json.dumps({"choices": [{"message": {"content": "中三\n"}}]}).encode("utf-8")),
        ]
        dump = "### [1] L1-1\nA\n\n### [2] L2-2\nB\n\n### [3] L3-3\nC\n"
        with patch("worker.paperloop_worker.http_translator.urllib.request.urlopen",
                   side_effect=responses) as opened:
            translator = OpenAIChatTranslator(base_url="http://local/v1", model="m", chunk_size=2)
            self.assertEqual(translator(dump, "sections/big.tex"), ["中一", "中二", "中三"])
        self.assertEqual(opened.call_count, 2)
        self.assertEqual(translator.usage()["calls"], 2)

    def test_chunk_with_lost_line_fails_instead_of_misaligning(self):
        body = json.dumps({"choices": [{"message": {"content": "只有一行\n"}}]}).encode("utf-8")
        dump = "### [1] L1-1\nA\n\n### [2] L2-2\nB\n\n"
        with patch("worker.paperloop_worker.http_translator.urllib.request.urlopen",
                   return_value=_Response(body)):
            with self.assertRaises(TranslationError) as caught:
                OpenAIChatTranslator(base_url="http://local/v1", model="m")(dump, "sections/x.tex")
        self.assertEqual(caught.exception.code, "TRANSLATION_COUNT_MISMATCH")

    def test_single_run_wrapped_by_the_gateway_is_joined_not_misaligned(self):
        nl = chr(10)
        body = json.dumps({"choices": [{"message": {"content":
                                                   "前半段，" + nl + "后半段。" + nl}}]}).encode("utf-8")
        dump = "### [1] L1-3" + nl + "A long paragraph." + nl
        with patch("worker.paperloop_worker.http_translator.urllib.request.urlopen",
                   return_value=_Response(body)):
            translator = OpenAIChatTranslator(base_url="http://local/v1", model="m",
                                              chunk_size=1)
            self.assertEqual(translator(dump, "sections/long.tex"), ["前半段，后半段。"])
        self.assertEqual(translator.usage()["joinedBlocks"], 1)

    def test_single_run_with_no_output_still_fails(self):
        nl = chr(10)
        body = json.dumps({"choices": [{"message": {"content": nl + nl}}]}).encode("utf-8")
        dump = "### [1] L1-3" + nl + "A long paragraph." + nl
        with patch("worker.paperloop_worker.http_translator.urllib.request.urlopen",
                   return_value=_Response(body)):
            with self.assertRaises(TranslationError) as caught:
                OpenAIChatTranslator(base_url="http://local/v1", model="m",
                                     chunk_size=1)(dump, "sections/long.tex")
        self.assertEqual(caught.exception.code, "TRANSLATION_COUNT_MISMATCH")

    def test_usage_totals_come_from_the_gateway(self):
        body = json.dumps({
            "choices": [{"message": {"content": "中文一\\n"}}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150},
        }).encode("utf-8")
        with patch("worker.paperloop_worker.http_translator.urllib.request.urlopen",
                   return_value=_Response(body)):
            translator = OpenAIChatTranslator(base_url="http://local/v1", model="test-model")
            translator("### [1] A\\n", "sections/x.tex")
        usage = translator.usage()
        self.assertEqual(usage["calls"], 1)
        self.assertEqual(usage["promptTokens"], 120)
        self.assertEqual(usage["completionTokens"], 30)
        self.assertEqual(usage["totalTokens"], 150)
        self.assertGreaterEqual(usage["seconds"], 0.0)

    def test_cancel_abandons_a_blocking_request(self):
        body = json.dumps({"choices": [{"message": {"content": "中文一\\n"}}]}).encode("utf-8")

        def slow_urlopen(*_args, **_kwargs):
            time.sleep(2.0)
            return _Response(body)

        translator = OpenAIChatTranslator(base_url="http://local/v1", model="m",
                                          timeout_seconds=10)
        started = time.monotonic()
        translator.cancel_check = lambda: time.monotonic() - started > 0.3
        with patch("worker.paperloop_worker.http_translator.urllib.request.urlopen",
                   side_effect=slow_urlopen):
            with self.assertRaises(TranslationCancelled):
                translator("### [1] A\\n", "sections/x.tex")
        self.assertLess(time.monotonic() - started, 1.5)

    def test_cancel_check_allows_normal_completion_and_usage(self):
        body = json.dumps({
            "choices": [{"message": {"content": "中文一"}}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8},
        }).encode("utf-8")
        translator = OpenAIChatTranslator(base_url="http://local/v1", model="m")
        translator.cancel_check = lambda: False
        with patch("worker.paperloop_worker.http_translator.urllib.request.urlopen",
                   return_value=_Response(body)):
            self.assertEqual(translator("### [1] A", "sections/x.tex"), ["中文一"])
        self.assertEqual(translator.usage()["totalTokens"], 8)

    def test_a_token_budget_of_zero_stops_before_any_http_call(self):
        translator = OpenAIChatTranslator(base_url="http://local/v1", model="m",
                                          max_total_tokens=0)
        with patch("worker.paperloop_worker.http_translator.urllib.request.urlopen") as opened:
            with self.assertRaises(TranslationError) as caught:
                translator("### [1] A", "sections/x.tex")
        self.assertEqual(caught.exception.code, "BUDGET_EXCEEDED")
        opened.assert_not_called()

    def test_a_response_that_crosses_the_token_budget_stops_the_build(self):
        body = json.dumps({
            "choices": [{"message": {"content": "中文一\n中文二\n"}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
        }).encode("utf-8")
        with patch("worker.paperloop_worker.http_translator.urllib.request.urlopen",
                   return_value=_Response(body)) as opened:
            translator = OpenAIChatTranslator(base_url="http://local/v1", model="m",
                                              chunk_size=2, max_total_tokens=20)
            with self.assertRaises(TranslationError) as caught:
                translator("### [1] A\n### [2] B\n", "sections/x.tex")
        self.assertEqual(caught.exception.code, "BUDGET_EXCEEDED")
        self.assertEqual(opened.call_count, 1)
        self.assertEqual(translator.usage()["totalTokens"], 30)

    def test_gateway_budget_422_maps_to_budget_exceeded_without_retry(self):
        import io
        import urllib.error

        detail = json.dumps({"error": {"code": "budget_exceeded",
                                       "message": "three-hour budget exhausted"}}).encode("utf-8")
        error = urllib.error.HTTPError(
            "http://local/v1/chat/completions", 422, "Unprocessable Entity",
            {"Content-Type": "application/json"}, io.BytesIO(detail))
        with patch("worker.paperloop_worker.http_translator.urllib.request.urlopen",
                   side_effect=error) as opened:
            translator = OpenAIChatTranslator(base_url="http://local/v1", model="m",
                                              attempts=2)
            with self.assertRaises(TranslationError) as caught:
                translator("### [1] A", "sections/x.tex")
        self.assertEqual(caught.exception.code, "BUDGET_EXCEEDED")
        self.assertIn("budget_exceeded", caught.exception.message)
        self.assertEqual(opened.call_count, 1)

    def test_environment_token_budget_is_read_by_from_env(self):
        with patch.dict("os.environ", {
            "PAPERLOOP_TRANSLATOR_URL": "http://local/v1",
            "PAPERLOOP_TRANSLATOR_MODEL": "m",
            "PAPERLOOP_TRANSLATOR_MAX_TOKENS": "1234",
        }, clear=True):
            translator = OpenAIChatTranslator.from_env()
        self.assertEqual(translator.max_total_tokens, 1234)


class GatewayFileTests(unittest.TestCase):
    def test_a_gateway_file_becomes_translator_environment_values(self):
        import tempfile
        from pathlib import Path

        from worker.paperloop_worker.contracts import PROJECT_ROOT
        from worker.paperloop_worker.http_translator import load_gateway_env, read_gateway_file

        with tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests") as temp:
            path = Path(temp) / "gateway.txt"
            path.write_text("http://127.0.0.1:3425\napi key：dummy\nmodel：group/paper-translation\n",
                            encoding="utf-8")
            values = read_gateway_file(path)
            self.assertEqual(values["url"], "http://127.0.0.1:3425/v1")
            self.assertEqual(values["model"], "group/paper-translation")
            self.assertEqual(values["key"], "dummy")
            env = load_gateway_env(path, model="ustc/qwen-flash", chunk=1)
            self.assertEqual(env["PAPERLOOP_TRANSLATOR_MODEL"], "ustc/qwen-flash")
            self.assertEqual(env["PAPERLOOP_TRANSLATOR_CHUNK"], "1")
            self.assertEqual(env["PAPERLOOP_TRANSLATOR_URL"], "http://127.0.0.1:3425/v1")

    def test_a_gateway_file_without_a_model_is_rejected(self):
        import tempfile
        from pathlib import Path

        from worker.paperloop_worker.contracts import PROJECT_ROOT
        from worker.paperloop_worker.http_translator import read_gateway_file

        with tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests") as temp:
            path = Path(temp) / "gateway.txt"
            path.write_text("http://127.0.0.1:3425\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                read_gateway_file(path)


    def test_captions_are_chunked_so_the_model_cannot_repeat_rows(self):
        def body(text):
            return json.dumps({"choices": [{"message": {"content": text}}]}).encode("utf-8")

        responses = [_Response(body("图一\n图二\n图三\n")), _Response(body("图四\n图五\n"))]
        with patch("worker.paperloop_worker.http_translator.urllib.request.urlopen",
                   side_effect=responses) as opened:
            translator = OpenAIChatCaptionTranslator(base_url="http://local/v1", model="m",
                                                     chunk_size=3)
            out = translator(["one", "two", "three", "four", "five"], "sec/x.tex")
        self.assertEqual(out, ["图一", "图二", "图三", "图四", "图五"])
        self.assertEqual(opened.call_count, 2)


if __name__ == "__main__":
    unittest.main()
