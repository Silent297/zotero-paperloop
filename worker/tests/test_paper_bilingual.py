"""Real mini-TeX test for the M2 bilingual build adapter.

The translator is deterministic and fake, but scaffold/build/patch/compile/checkers
are the real skill scripts and real pdflatex. This proves the orchestration without
claiming that a real paper's translation quality was evaluated.

Caption extraction runs without TeX: it only reads ``src/**/*.tex``.
"""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from worker.paperloop_worker.contracts import PROJECT_ROOT
from worker.paperloop_worker.paper_bilingual import (
    BuildCancelled,
    BuildFailure,
    BuildSpec,
    PaperBilingualBuilder,
    caption_line_ranges,
    caption_signature,
    sanitize_caption,
    scan_captions,
)

SKILL = Path(r"C:\Users\35150\Desktop\Research\.dsh\skills\paper-bilingual-tex")
MINI = Path(__file__).parent / "data/tex_mini"
MINI_CAPTION = Path(__file__).parent / "data/tex_mini_caption"


def fake_translator(dump: str, relative: str) -> list[str]:
    count = dump.count("### [")
    return ["这是中文译文。"] * count


def fake_caption_translator(captions: list[str], relative: str) -> list[str]:
    return ["这是测试标题。" for _ in captions]


class CaptionExtractionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def _write(self, relative: str, text: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_caption_sanitising_drops_a_backslash_before_chinese(self):
        backslash = chr(92)
        broken = "准确率" + backslash + "与 Pres." + backslash + "同表"
        self.assertEqual(sanitize_caption(broken), "准确率与 Pres.同表")
        keep = backslash + "textbf{保留}" + backslash + " 与中文"
        self.assertEqual(sanitize_caption(keep), keep)

    def test_caption_line_ranges_cover_a_wrapped_caption(self):
        self._write("sections/wrapped.tex", "\n".join([
            r"\begin{figure}",
            r"\caption{A caption that",
            r"wraps over two lines.}",
            r"\end{figure}",
        ]))
        self.assertEqual(caption_line_ranges(self.root).get("sections/wrapped.tex"), [(2, 3)])

    def test_whitespace_reformatting_keeps_the_caption_signature(self):
        path = self._write("sections/wrap.tex", "\\caption{A caption that wraps\n   over two lines.}\n")
        before = caption_signature(scan_captions(self.root).matches)
        path.write_text("\\caption{A caption that wraps over   two lines.}\n", encoding="utf-8")
        self.assertEqual(before, caption_signature(scan_captions(self.root).matches))
        path.write_text("\\caption{A caption that says something else.}\n", encoding="utf-8")
        self.assertNotEqual(before, caption_signature(scan_captions(self.root).matches))

    def test_nested_braces_comments_and_caption_variants(self):
        self._write("sections/a.tex", "\n".join([
            r"\caption{A \textbf{nested} caption with \{braces\}.}",
            r"% \caption{A commented caption that must be skipped.}",
            r"\captionof{table}{A table caption.}",
            r"\caption[short]{A long caption.}",
        ]))
        scan = scan_captions(self.root)
        self.assertEqual(len(scan.matches), 3)
        self.assertEqual(scan.matches[0].text, r"A \textbf{nested} caption with \{braces\}.")
        self.assertEqual(scan.matches[0].fragment,
                         r"\caption{A \textbf{nested} caption with \{braces\}.}")
        self.assertEqual(scan.matches[1].text, "A table caption.")
        self.assertEqual(scan.matches[2].text, "A long caption.")
        self.assertFalse(any("commented" in item.text for item in scan.matches))

    def test_multiline_caption_balances_braces_across_comments(self):
        self._write("main.tex", "\n".join([
            r"\caption*{Unnumbered.}",
            r"\caption{A caption with \textbf{nested",
            r"text}, 95\% coverage, and % ignore } \caption{fake}",
            r"a second line.}",
        ]))
        scan = scan_captions(self.root)
        self.assertEqual([item.text for item in scan.matches],
                         [r"A caption with \textbf{nested text}, 95\% coverage, and a second line."])
        self.assertEqual([item["reason"] for item in scan.unsupported], ["unnumbered"])
        self.assertEqual(scan.total, 2)


@unittest.skipUnless(SKILL.is_dir() and shutil.which("latexmk") and shutil.which("pdflatex"),
                     "paper-bilingual-tex or TeX toolchain is unavailable")
class PaperBilingualTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.spec = BuildSpec(name="mini", out_root=self.root, skill_root=SKILL,
                              source_dir=MINI, main_tex="main.tex")

    def test_cancel_check_stops_before_touching_the_source(self):
        spec = BuildSpec(name="cancelled", out_root=self.root, skill_root=SKILL,
                         source_dir=MINI, main_tex="main.tex")
        builder = PaperBilingualBuilder(spec, fake_translator, cancel_check=lambda: True)
        with self.assertRaises(BuildCancelled):
            builder.run()
        self.assertFalse((self.root / "cancelled").exists())

    def test_builds_bilingual_pdf_and_passes_both_checkers(self):
        result = PaperBilingualBuilder(self.spec, fake_translator).run()
        self.assertEqual(result.status, "built")
        self.assertTrue(result.source_pdf and result.source_pdf.is_file())
        self.assertTrue(result.bilingual_pdf and result.bilingual_pdf.is_file())
        self.assertEqual(result.pages_source, 1)
        self.assertEqual(result.pages_bilingual, 1)
        self.assertTrue(result.checks["counts"])
        self.assertTrue(result.checks["english"])
        self.assertEqual(result.sections[0]["runs"], 1)
        self.assertEqual(result.sections[0]["translated"], 1)
        section = result.build / "sections/intro.tex"
        self.assertIn("\\zh{这是中文译文。}", section.read_text(encoding="utf-8"))

    def test_single_file_root_layout_translates_main_and_passes_checkers(self):
        source = self.root / "single_file"
        source.mkdir(parents=True)
        (source / "main.tex").write_text(
            "\\documentclass{article}\n\\usepackage{xcolor}\n\\begin{document}\n"
            "\\section{Introduction}\n"
            "This is the first synthetic paragraph with enough words to be "
            "recognized as prose by the line-level detector.\n"
            "This is the second synthetic paragraph with enough words to verify "
            "the count assertion and English integrity checker.\n"
            "\\end{document}\n", encoding="utf-8")
        spec = BuildSpec(name="single-file", out_root=self.root, skill_root=SKILL,
                         source_dir=source, main_tex="main.tex")
        result = PaperBilingualBuilder(spec, fake_translator).run()
        self.assertEqual(result.status, "built")
        self.assertTrue(result.checks["counts"])
        self.assertTrue(result.checks["english"])
        self.assertEqual([item["path"] for item in result.sections], ["main.tex"])
        self.assertGreaterEqual(result.sections[0]["runs"], 1)
        self.assertGreaterEqual(result.sections[0]["translated"], 1)
        main = (result.build / "main.tex").read_text(encoding="utf-8")
        self.assertIn("\\zh{这是中文译文。}", main)
        self.assertNotIn("\\zh{", main.split("\\begin{document}")[0])

    def test_translator_usage_sums_prose_and_caption_backends(self):
        class Usage:
            def __init__(self, calls, tokens, seconds):
                self.calls = calls
                self.tokens = tokens
                self.seconds = seconds

            def usage(self):
                return {"calls": self.calls, "promptTokens": self.tokens // 2,
                        "completionTokens": self.tokens - self.tokens // 2,
                        "totalTokens": self.tokens, "seconds": self.seconds,
                        "joinedBlocks": 0}

        spec = BuildSpec(name="usage", out_root=self.root, skill_root=SKILL,
                         source_dir=MINI, main_tex="main.tex",
                         caption_translator=Usage(1, 30, 2.0))
        builder = PaperBilingualBuilder(spec, Usage(2, 100, 3.5))
        usage = builder._translator_usage()
        self.assertEqual(usage["calls"], 3)
        self.assertEqual(usage["totalTokens"], 130)
        self.assertEqual(usage["seconds"], 5.5)

    def test_scaffold_only_builds_without_translation(self):
        spec = BuildSpec(name="scaffold", out_root=self.root, skill_root=SKILL,
                         source_dir=MINI, main_tex="main.tex", skip_translation=True)
        result = PaperBilingualBuilder(spec).run()
        self.assertEqual(result.status, "scaffolded")
        self.assertTrue(result.checks["counts"])
        self.assertTrue(result.checks["english"])
        self.assertNotIn(chr(92) + "zh{", (result.build / "sections/intro.tex").read_text(encoding="utf-8"))

    def _caption_source(self) -> Path:
        source = self.root / "with_caption"
        shutil.copytree(MINI_CAPTION, source)
        return source

    def test_multiline_caption_insertion_preserves_the_original_latex(self):
        source = self._caption_source()
        path = source / "sections/intro.tex"
        caption = "\\caption{A synthetic\n    \\textbf{multiline} caption.}"
        path.write_text(path.read_text(encoding="utf-8").replace(
            "\\caption{A synthetic caption for testing.}", caption), encoding="utf-8")
        spec = BuildSpec(name="caption-multiline", out_root=self.root, skill_root=SKILL,
                         source_dir=source, main_tex="main.tex",
                         caption_translator=fake_caption_translator)
        result = PaperBilingualBuilder(spec, fake_translator).run()
        self.assertEqual(result.status, "built")
        self.assertEqual(result.captions["inserted"], 1)
        self.assertIn(caption + "\n\\zhcap{这是测试标题。}",
                      (result.build / "sections/intro.tex").read_text(encoding="utf-8"))

    def test_captions_without_translation_are_degraded_not_ready(self):
        spec = BuildSpec(name="caption", out_root=self.root, skill_root=SKILL,
                         source_dir=self._caption_source(), main_tex="main.tex")
        result = PaperBilingualBuilder(spec, fake_translator).run()
        self.assertEqual(result.status, "degraded")
        self.assertEqual(result.captions["required"], 1)
        self.assertEqual(result.captions["inserted"], 0)
        self.assertFalse(result.captions["translated"])

    def test_translated_caption_is_inserted_and_ready(self):
        spec = BuildSpec(
            name="caption-zh", out_root=self.root, skill_root=SKILL,
            source_dir=self._caption_source(), main_tex="main.tex",
            captions=(("sections/intro.tex", "A synthetic caption for testing.", "这是测试标题。"),),
        )
        result = PaperBilingualBuilder(spec, fake_translator).run()
        self.assertEqual(result.status, "built")
        self.assertTrue(result.captions["translated"])
        self.assertIn("\\zhcap{这是测试标题。}", (result.build / "sections/intro.tex").read_text(encoding="utf-8"))

    def test_auto_caption_translation_builds_and_inserts_zhcap(self):
        source = self._caption_source()
        scan = scan_captions(source)
        self.assertEqual(scan.total, 1)
        self.assertEqual(len(scan.matches), 1)
        self.assertEqual(scan.matches[0].path, "sections/intro.tex")
        self.assertEqual(scan.matches[0].text, "A synthetic caption for testing.")
        spec = BuildSpec(name="caption-auto", out_root=self.root, skill_root=SKILL,
                         source_dir=source, main_tex="main.tex",
                         caption_translator=fake_caption_translator)
        result = PaperBilingualBuilder(spec, fake_translator).run()
        self.assertEqual(result.status, "built")
        self.assertEqual(result.captions["required"], 1)
        self.assertEqual(result.captions["insertable"], 1)
        self.assertEqual(result.captions["provided"], 1)
        self.assertEqual(result.captions["inserted"], 1)
        self.assertTrue(result.captions["translated"])
        self.assertEqual(result.captions["unsupported"], [])
        self.assertIn("\\zhcap{这是测试标题。}", (result.build / "sections/intro.tex").read_text(encoding="utf-8"))

    def test_caption_insertion_miss_fails_with_caption_incomplete(self):
        spec = BuildSpec(
            name="caption-miss", out_root=self.root, skill_root=SKILL,
            source_dir=self._caption_source(), main_tex="main.tex",
            captions=(("sections/intro.tex", "A fragment that is not in any caption", "中文"),),
        )
        with self.assertRaises(BuildFailure) as caught:
            PaperBilingualBuilder(spec, fake_translator).run()
        self.assertEqual(caught.exception.code, "CAPTION_INCOMPLETE")
        self.assertEqual(caught.exception.stage, "translating_captions")

    def _two_section_source(self) -> Path:
        source = self.root / "two_sections"
        shutil.copytree(MINI, source)
        (source / "sections/extra.tex").write_text(
            "\\section{Extra}\nThis is an extra synthetic paragraph with enough words to be "
            "recognized as prose by the line-level detector.\n",
            encoding="utf-8",
        )
        return source

    def test_section_subset_translates_only_the_selected_section(self):
        calls: list[str] = []

        def recorder(dump: str, relative: str) -> list[str]:
            calls.append(relative)
            return ["这是中文译文。"] * dump.count("### [")

        spec = BuildSpec(name="subset", out_root=self.root, skill_root=SKILL,
                         source_dir=self._two_section_source(), main_tex="main.tex",
                         section_subset=("sections/intro.tex",))
        result = PaperBilingualBuilder(spec, recorder).run()
        self.assertEqual(calls, ["sections/intro.tex"])
        self.assertEqual(result.status, "degraded")
        self.assertIn("\\zh{这是中文译文。}",
                      (result.build / "sections/intro.tex").read_text(encoding="utf-8"))
        self.assertNotIn("\\zh{",
                         (result.build / "sections/extra.tex").read_text(encoding="utf-8"))
        skipped = [item for item in result.sections if item.get("skipped")]
        self.assertEqual([item["path"] for item in skipped], ["sections/extra.tex"])
        translated = [item for item in result.sections if not item.get("skipped")]
        self.assertEqual(translated[0]["runs"], 1)
        self.assertEqual(translated[0]["translated"], 1)
        self.assertIn("seconds", translated[0])

    def test_translation_cache_skips_the_second_paid_call(self):
        calls: list[str] = []

        def recorder(dump: str, relative: str) -> list[str]:
            calls.append(relative)
            return ["这是中文译文。"] * dump.count("### [")

        source = MINI
        first = BuildSpec(name="cache", out_root=self.root, skill_root=SKILL, source_dir=source,
                          main_tex="main.tex", translation_cache=True)
        PaperBilingualBuilder(first, recorder).run()
        second = BuildSpec(name="cache", out_root=self.root, skill_root=SKILL, source_dir=source,
                           main_tex="main.tex", translation_cache=True)
        result = PaperBilingualBuilder(second, recorder).run()
        self.assertEqual(len(calls), 1)  # the second run reused the verified dump hash
        self.assertEqual(result.status, "built")
        self.assertEqual(result.sections[0]["translationCache"], "hit")
        self.assertIn("\\zh{这是中文译文。}",
                      (result.build / "sections/intro.tex").read_text(encoding="utf-8"))

    def test_preamble_runs_are_skipped_so_the_document_still_compiles(self):
        source = self.root / "preamble"
        (source / "sections").mkdir(parents=True)
        (source / "main.tex").write_text(
            "\\documentclass{article}\n\\usepackage{xcolor}\n"
            "\\title{A deliberately long title that the run detector would treat as prose}\n"
            "\\begin{document}\n\\maketitle\n\\input{sections/intro}\n\\end{document}\n",
            encoding="utf-8")
        (source / "sections/intro.tex").write_text(
            "\\section{Introduction}\nThis is the first synthetic paragraph with enough words to be "
            "recognized as prose by the line-level detector.\n", encoding="utf-8")
        spec = BuildSpec(name="preamble", out_root=self.root, skill_root=SKILL, source_dir=source,
                         main_tex="main.tex", extra_prose_files=("main.tex",))
        result = PaperBilingualBuilder(spec, fake_translator).run()
        self.assertEqual(result.status, "built")
        main = (result.build / "main.tex").read_text(encoding="utf-8")
        self.assertNotIn("\\zh{", main.split("\\begin{document}")[0])
        self.assertIn("\\zh{这是中文译文。}", (result.build / "sections/intro.tex").read_text(encoding="utf-8"))

    def test_caption_translations_are_cached_by_caption_text(self):
        calls: list[str] = []

        def captions(items: list[str], relative: str) -> list[str]:
            calls.append(relative)
            return ["这是测试标题。" for _ in items]

        source = self._caption_source()
        spec = BuildSpec(name="caption-cache", out_root=self.root, skill_root=SKILL,
                         source_dir=source, main_tex="main.tex", translation_cache=True,
                         caption_translator=captions)
        PaperBilingualBuilder(spec, fake_translator).run()
        result = PaperBilingualBuilder(spec, fake_translator).run()
        self.assertEqual(len(calls), 1)
        self.assertEqual(result.captions["cache"], {"hit": 1, "miss": 0})
        self.assertEqual(result.status, "built")

    def test_section_subset_without_match_fails(self):
        spec = BuildSpec(name="subset-miss", out_root=self.root, skill_root=SKILL,
                         source_dir=self._two_section_source(), main_tex="main.tex",
                         section_subset=("sections/does_not_exist.tex",))
        with self.assertRaises(BuildFailure) as caught:
            PaperBilingualBuilder(spec, fake_translator).run()
        self.assertEqual(caught.exception.code, "PAPER_MISMATCH")
        self.assertEqual(caught.exception.stage, "translating_sections")


class RetryPreparationTests(unittest.TestCase):
    """A retry must translate a pristine copy, never an already-patched build."""

    def test_build_is_rebuilt_from_src_on_every_attempt(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name) / "retry"
        shutil.copytree(MINI, root / "src")
        stale = root / "build"
        stale.mkdir(parents=True)
        (stale / "main.tex").write_text("% stale translated copy\n", encoding="utf-8")
        (stale / "leftover.tex").write_text("\\zh{旧译文}\n", encoding="utf-8")

        spec = BuildSpec(name="retry", out_root=Path(temp.name), skill_root=SKILL,
                         arxiv_id="0000.00000", main_tex="main.tex")
        builder = PaperBilingualBuilder(spec, fake_translator)
        builder._prepare_build("main.tex")

        self.assertFalse((root / "build/leftover.tex").exists())
        self.assertIn("BILINGUAL PATCH",
                      (root / "build/main.tex").read_text(encoding="utf-8", errors="replace"))


if __name__ == "__main__":
    unittest.main()
