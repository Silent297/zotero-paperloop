"""Real mini-TeX test for the M2 bilingual build adapter.

The translator is deterministic and fake, but scaffold/build/patch/compile/checkers
are the real skill scripts and real pdflatex. This proves the orchestration without
claiming that a real paper's translation quality was evaluated.
"""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from worker.paperloop_worker.contracts import PROJECT_ROOT
from worker.paperloop_worker.paper_bilingual import BuildSpec, PaperBilingualBuilder

SKILL = Path(r"C:\Users\35150\Desktop\Research\.dsh\skills\paper-bilingual-tex")
MINI = Path(__file__).parent / "data/tex_mini"


def fake_translator(dump: str, relative: str) -> list[str]:
    count = dump.count("### [")
    return ["这是中文译文。"] * count


@unittest.skipUnless(SKILL.is_dir() and shutil.which("latexmk") and shutil.which("pdflatex"),
                     "paper-bilingual-tex or TeX toolchain is unavailable")
class PaperBilingualTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.spec = BuildSpec(name="mini", out_root=self.root, skill_root=SKILL,
                              source_dir=MINI, main_tex="main.tex")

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
        shutil.copytree(MINI, source)
        caption = source / "sections/intro.tex"
        caption.write_text(
            caption.read_text(encoding="utf-8")
            + "\\begin{figure}[h]\n\\centering\n\\fbox{box}\n"
              "\\caption{A synthetic caption for testing.}\n\\end{figure}\n",
            encoding="utf-8",
        )
        return source

    def test_captions_without_translation_are_degraded_not_ready(self):
        spec = BuildSpec(name="caption", out_root=self.root, skill_root=SKILL,
                         source_dir=self._caption_source(), main_tex="main.tex")
        result = PaperBilingualBuilder(spec, fake_translator).run()
        self.assertEqual(result.status, "degraded")
        self.assertGreater(result.captions["required"], 0)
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


if __name__ == "__main__":
    unittest.main()
