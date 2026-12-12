"""Evidence run for M2-0.4b-2: translate ONE real section of arXiv 2612.17347.

Reuses the already scaffolded e-print source, translates only
``sections/1_introduction.tex`` through the local OpenAI-compatible gateway,
then compiles the paper and runs both checkers. Gateway configuration comes
from PAPERLOOP_TRANSLATOR_* in the process environment.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(next(
    parent for parent in Path(__file__).resolve().parents
    if (parent / "worker" / "paperloop_worker").is_dir())))

from worker.paperloop_worker.contracts import PROJECT_ROOT
from worker.paperloop_worker.http_translator import OpenAIChatTranslator
from worker.paperloop_worker.paper_bilingual import BuildSpec, PaperBilingualBuilder

SKILL = Path(r"C:\Users\35150\Desktop\Research\.dsh\skills\paper-bilingual-tex")
SCAFFOLD = PROJECT_ROOT / "worker/validation/m2-arxiv-scaffold/arxiv2612/src"
OUT = PROJECT_ROOT / "worker/validation/m2-arxiv-section"
SECTION = "sections/1_introduction.tex"


def count(patterns: dict[str, str], files: list[Path]) -> dict[str, int]:
    return {label: sum(len(re.findall(pattern, path.read_text(encoding="utf-8")))
                       for path in files) for label, pattern in patterns.items()}


def main() -> int:
    if not SCAFFOLD.is_dir():
        print(f"missing scaffold: {SCAFFOLD}", file=sys.stderr)
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    translator = OpenAIChatTranslator.from_env()
    spec = BuildSpec(
        name="arxiv2612-intro", out_root=OUT, skill_root=SKILL,
        source_dir=SCAFFOLD, main_tex="main.tex",
        section_subset=(SECTION,), timeout_seconds=1800,
    )
    result = PaperBilingualBuilder(spec, translator).run()
    data = result.to_dict()

    build_sections = sorted((result.build / "sections").glob("*.tex"))
    src_sections = sorted((SCAFFOLD / "sections").glob("*.tex"))
    patterns = {
        "figures": r"\\includegraphics",
        "figureEnv": r"\\begin\{figure\*?\}",
        "tableEnv": r"\\begin\{table\*?\}",
        "displayMath": r"\\begin\{(?:equation|align|gather|multline)\*?\}",
        "captions": r"\\caption(?:of)?\{",
        "zh": r"\\zh\{",
        "zhcap": r"\\zhcap\{",
    }
    dump = result.root / "_work" / Path(SECTION)
    dump = dump.with_suffix(".dump.txt")

    evidence = {
        "task": "M2-0.4b-2",
        "arxivId": "2612.17347",
        "scaffoldSrc": str(SCAFFOLD),
        "section": SECTION,
        "translator": {"kind": "OpenAIChatTranslator (local gateway)",
                       "baseUrl": translator.base_url, "model": translator.model,
                       "apiKeyUsed": translator.api_key is not None},
        "dumpChars": len(dump.read_text(encoding="utf-8")) if dump.is_file() else None,
        "countsSrc": count(patterns, src_sections),
        "countsBuild": count(patterns, build_sections),
        "status": data["status"],
        "pagesSource": data["pagesSource"],
        "pagesBilingual": data["pagesBilingual"],
        "checks": {key: data["checks"][key] for key in ("counts", "english")},
        "checkerCountsOutput": data["checks"]["countsOutput"][-1200:],
        "checkerEnglishOutput": data["checks"]["englishOutput"][-800:],
        "sections": data["sections"],
        "captions": data["captions"],
        "translatorUsage": data["translatorUsage"],
        "elapsedSeconds": data["elapsedSeconds"],
        "bilingualPdf": data["bilingualPdf"],
        "bilingualPdfSha256": data["bilingualPdfSha256"],
        "sourcePdfSha256": data["sourcePdfSha256"],
    }
    target = OUT / "result.json"
    target.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "result": str(target), "status": data["status"],
        "pages": [data["pagesSource"], data["pagesBilingual"]],
        "sections": data["sections"], "usage": data["translatorUsage"],
        "elapsed": data["elapsedSeconds"], "checks": evidence["checks"],
        "zhInBuild": evidence["countsBuild"]["zh"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
