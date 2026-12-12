"""Evidence run for M2-0.4b-3: the whole real paper, not a single section.

Covers every prose-bearing file the manuscript actually inputs (five main
sections, the abstract/title/footnote block in ``main.tex`` and the appendix
files), plus all 13 figure/table captions, including the multi-line ones.
Translations come from the local OpenAI-compatible gateway named by
PAPERLOOP_TRANSLATOR_*; nothing is written back to the skill or the paper source.
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(next(
    parent for parent in Path(__file__).resolve().parents
    if (parent / "worker" / "paperloop_worker").is_dir())))

from worker.paperloop_worker.contracts import PROJECT_ROOT
from worker.paperloop_worker.http_translator import OpenAIChatCaptionTranslator, OpenAIChatTranslator
from worker.paperloop_worker.paper_bilingual import BuildSpec, PaperBilingualBuilder

SKILL = Path(r"C:\Users\35150\Desktop\Research\.dsh\skills\paper-bilingual-tex")
SCAFFOLD = PROJECT_ROOT / "worker/validation/m2-arxiv-scaffold/arxiv2612/src"
OUT = PROJECT_ROOT / "worker/validation/m2-arxiv-full"
PROSE = ("sections/1_introduction.tex", "sections/4_proposed.tex", "sections/5_experiments.tex",
         "sections/6_results.tex", "sections/7_conclusion.tex", "main.tex",
         "appendix/appendix.tex", "appendix/benchmark_construction.tex",
         "appendix/benchmark_statistics.tex", "appendix/implementation.tex",
         "appendix/llm_usage.tex", "appendix/prompts.tex", "appendix/results.tex")
PATTERNS = {
    "figures": r"\\includegraphics",
    "figureEnv": r"\\begin\{figure\*?\}",
    "tableEnv": r"\\begin\{table\*?\}",
    "displayMath": r"\\begin\{(?:equation|align|gather|multline)\*?\}",
    "captions": r"\\caption(?:of)?\{",
    "zh": r"\\zh\{",
    "zhcap": r"\\zhcap\{",
}


class PreambleAware:
    """Skip prose runs that sit before ``\\begin{document}`` (e.g. ``\\title{}``).

    The skill's run detector happily counts a 60-character title line as prose;
    inserting ``\\zh{}`` there would break the preamble. Runs are identified by
    the dump's ``### [n] Ls-e`` markers and mapped to the build file's own lines.
    """

    def __init__(self, inner, build: Path):
        self.inner = inner
        self.build = build
        self.skipped: list[dict] = []

    def usage(self) -> dict:
        return self.inner.usage()

    def __call__(self, dump: str, relative: str) -> list[str]:
        translated = self.inner(dump, relative)
        source = (self.build / relative).read_bytes().decode("utf-8", errors="replace")
        lines = source.splitlines()
        begin = next((i + 1 for i, line in enumerate(lines) if "\\begin{document}" in line), 0)
        if not begin or relative.count("/"):
            return translated
        spans = [tuple(map(int, match.groups())) for match in
                 re.finditer(r"^### \[\d+\] L(\d+)-(\d+)", dump, re.MULTILINE)]
        for index, (first, last) in enumerate(spans):
            if last < begin:
                translated[index] = "-"
                self.skipped.append({"path": relative, "lines": [first, last]})
        return translated


def count(files: list[Path]) -> dict[str, int]:
    return {label: sum(len(re.findall(pattern, path.read_text(encoding="utf-8")))
                       for path in files) for label, pattern in PATTERNS.items()}


def main() -> int:
    if not SCAFFOLD.is_dir():
        print(f"missing scaffold: {SCAFFOLD}", file=sys.stderr)
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    prose = PreambleAware(OpenAIChatTranslator.from_env(), OUT / "arxiv2612-full/build")
    captions = OpenAIChatCaptionTranslator.from_env()
    started = time.monotonic()
    spec = BuildSpec(name="arxiv2612-full", out_root=OUT, skill_root=SKILL,
                     source_dir=SCAFFOLD, main_tex="main.tex",
                     captions=(), caption_translator=captions,
                     extra_prose_files=("main.tex", "appendix/appendix.tex",
                                        "appendix/benchmark_construction.tex",
                                        "appendix/benchmark_statistics.tex",
                                        "appendix/implementation.tex",
                                        "appendix/llm_usage.tex", "appendix/prompts.tex",
                                        "appendix/results.tex"),
                     timeout_seconds=5400)
    result = PaperBilingualBuilder(spec, prose).run()
    data = result.to_dict()
    build_tex = sorted(result.build.rglob("*.tex"))
    evidence = {
        "task": "M2-0.4b-3",
        "arxivId": "2612.17347",
        "status": data["status"],
        "pagesSource": data["pagesSource"],
        "pagesBilingual": data["pagesBilingual"],
        "countsSrc": count(sorted(SCAFFOLD.rglob("*.tex"))),
        "countsBuild": count(build_tex),
        "sections": data["sections"],
        "captions": data["captions"],
        "checks": {key: data["checks"][key] for key in ("counts", "english")},
        "checkerCountsOutput": data["checks"]["countsOutput"][-1500:],
        "checkerEnglishOutput": data["checks"]["englishOutput"][-1200:],
        "proseUsage": prose.usage(),
        "preambleRunsSkipped": prose.skipped,
        "captionUsage": captions.usage(),
        "translatorUsage": data["translatorUsage"],
        "elapsedSeconds": round(time.monotonic() - started, 2),
        "buildElapsedSeconds": data["elapsedSeconds"],
        "bilingualPdf": data["bilingualPdf"],
        "bilingualPdfSha256": data["bilingualPdfSha256"],
        "sourcePdfSha256": data["sourcePdfSha256"],
    }
    target = OUT / "result.json"
    target.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "result": str(target), "status": data["status"],
        "pages": [data["pagesSource"], data["pagesBilingual"]],
        "zh": evidence["countsBuild"]["zh"], "zhcap": evidence["countsBuild"]["zhcap"],
        "proseFiles": [s["path"] for s in data["sections"]],
        "captionsRequired": data["captions"]["required"],
        "captionsInserted": data["captions"]["inserted"],
        "checks": evidence["checks"], "elapsed": evidence["elapsedSeconds"],
        "proseUsage": evidence["proseUsage"], "captionUsage": evidence["captionUsage"],
        "skippedSections": [s for s in data["sections"] if s.get("skipped")],
    }, ensure_ascii=False, indent=2))
    return 0 if data["status"] in {"built", "degraded"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
