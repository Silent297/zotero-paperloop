"""Unit tests for the Codex translator wrapper (no model call in the default suite)."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import unittest

from worker.paperloop_worker.codex_translator import (CodexTranslator, TranslationError,
                                                     build_prompt, parse_translation)


class CodexTranslatorTests(unittest.TestCase):
    def test_parse_plain_numbered_and_fenced_lines(self):
        raw = "```\n1. 第一段\n2. 第二段\n```\n"
        self.assertEqual(parse_translation(raw, 2), ["第一段", "第二段"])
        self.assertEqual(parse_translation("第一段\n-\n", 2), ["第一段", "-"])

    def test_wrong_count_is_rejected(self):
        with self.assertRaises(TranslationError) as caught:
            parse_translation("只有一行", 2)
        self.assertEqual(caught.exception.code, "TRANSLATION_COUNT_MISMATCH")

    def test_prompt_states_the_exact_count(self):
        prompt = build_prompt("### [1] text", 1)
        self.assertIn("共 1 段", prompt)
        self.assertIn("只输出 1 行", prompt)
        self.assertIn("\\cite", prompt)

    def test_translator_uses_parsed_output(self):
        translator = CodexTranslator(codex=Path(__file__), attempts=1)
        dump = "### [1] A\n### [2] B\n"
        with patch.object(translator, "_run", return_value="中文一\n中文二\n") as run:
            self.assertEqual(translator(dump, "sections/intro.tex"), ["中文一", "中文二"])
        run.assert_called_once()

    def test_empty_dump_does_not_call_codex(self):
        translator = CodexTranslator(codex=Path(__file__), attempts=1)
        with patch.object(translator, "_run") as run:
            self.assertEqual(translator("", "empty.tex"), [])
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
