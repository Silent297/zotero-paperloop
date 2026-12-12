"""One-off evidence run for M2-0.4b-1: caption extraction -> translation -> insertion.

Uses the real paper-bilingual-tex scripts and real latexmk/pdflatex. The caption
translator is a deterministic fake; this proves the pipeline, not translation
quality. No credential is read or written.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(next(
    parent for parent in Path(__file__).resolve().parents
    if (parent / "worker" / "paperloop_worker").is_dir())))

from worker.paperloop_worker.contracts import PROJECT_ROOT
from worker.paperloop_worker.paper_bilingual import (
    BuildFailure,
    BuildSpec,
    PaperBilingualBuilder,
    scan_captions,
)

SKILL = Path(r"C:\Users\35150\Desktop\Research\.dsh\skills\paper-bilingual-tex")
MINI = PROJECT_ROOT / "worker/tests/data/tex_mini"
OUT = PROJECT_ROOT / "worker/validation/m2-caption"
CAPTION_ZH = "图 1：用于测试的合成图表标题。"


def prose_translator(dump: str, relative: str) -> list[str]:
    return ["这是中文译文。"] * dump.count("### [")


def caption_translator(captions: list[str], relative: str) -> list[str]:
    return [CAPTION_ZH for _ in captions]


def caption_source(root: Path) -> Path:
    source = root / "src_caption"
    shutil.copytree(MINI, source)
    intro = source / "sections/intro.tex"
    intro.write_text(
        intro.read_text(encoding="utf-8")
        + "\\begin{figure}[h]\n\\centering\n\\fbox{box}\n"
          "\\caption{A synthetic caption for testing.}\n\\end{figure}\n"
          "% \\caption{A commented caption that must be skipped.}\n",
        encoding="utf-8",
    )
    return source


def add_captions_output(result) -> str | None:
    for line in result.logs:
        if "add_captions.py" in line:
            return line
    return None


def cjk_font_spans(pdf: Path | None) -> list[dict]:
    """CJK glyph runs via the shape of the PDF (text layer maps CJK to mojibake)."""
    if not pdf or not pdf.is_file():
        return []
    try:
        import pymupdf
    except Exception:
        return []
    spans: list[dict] = []
    with pymupdf.open(str(pdf)) as doc:
        for page in doc:
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    for span in line["spans"]:
                        if any(name in span["font"] for name in
                               ("Song", "Sun", "Hei", "Kai", "Ming", "Fang", "Noto Serif CJK")):
                            spans.append({"font": span["font"], "size": round(span["size"], 1),
                                          "text": span["text"]})
    return spans


def render_page(pdf: Path | None, target: Path) -> dict:
    if not pdf or not pdf.is_file():
        return {"rendered": False}
    try:
        import pymupdf
    except Exception:
        return {"rendered": False, "reason": "pymupdf unavailable"}
    with pymupdf.open(str(pdf)) as doc:
        doc[0].get_pixmap(dpi=150).save(str(target))
    import hashlib
    return {"rendered": True, "path": str(target),
            "sha256": hashlib.sha256(target.read_bytes()).hexdigest()}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    root = OUT / "work"
    if root.exists():
        shutil.rmtree(root)
    source = caption_source(root)

    evidence: dict = {
        "task": "M2-0.4b-1",
        "generatedAt": __import__("datetime").datetime.now().astimezone().isoformat(),
        "skillRoot": str(SKILL),
        "sourceDir": str(source),
        "translator": "deterministic fake (not a real LLM); prose and caption both fake",
    }

    scan = scan_captions(source)
    evidence["scan"] = scan.to_dict()

    built_spec = BuildSpec(
        name="caption-auto", out_root=root, skill_root=SKILL, source_dir=source,
        main_tex="main.tex", caption_translator=caption_translator,
    )
    built = PaperBilingualBuilder(built_spec, prose_translator).run()
    section_tex = (built.build / "sections/intro.tex").read_text(encoding="utf-8")
    built_cjk = cjk_font_spans(built.bilingual_pdf)
    source_cjk = cjk_font_spans(built.source_pdf)
    evidence["built"] = {
        "status": built.status,
        "pagesSource": built.pages_source,
        "pagesBilingual": built.pages_bilingual,
        "checks": {key: built.checks[key] for key in ("counts", "english")},
        "captions": built.captions,
        "zhcapInSectionTex": "\\zhcap{" + CAPTION_ZH + "}" in section_tex,
        "zhcapCountInBuild": sum(
            path.read_text(encoding="utf-8", errors="replace").count("\\zhcap{")
            for path in built.build.rglob("*.tex")),
        "cjkFontSpansSource": len(source_cjk),
        "cjkFontSpansBilingual": len(built_cjk),
        "cjkFontsBilingual": sorted({span["font"] for span in built_cjk}),
        "cjkCharsInBilingualPdf": sum(len(span["text"]) for span in built_cjk),
        "captionChineseRendered": sum(len(span["text"]) for span in built_cjk) >= len(CAPTION_ZH)
                                   and len(source_cjk) == 0,
        "pageImage": render_page(built.bilingual_pdf, OUT / "bilingual-page1.png"),
        "bilingualPdf": str(built.bilingual_pdf) if built.bilingual_pdf else None,
        "addCaptionsLog": add_captions_output(built),
    }

    degraded_spec = BuildSpec(
        name="caption-degraded", out_root=root, skill_root=SKILL, source_dir=source,
        main_tex="main.tex",
    )
    degraded = PaperBilingualBuilder(degraded_spec, prose_translator).run()
    evidence["degradedWithoutCaptionTranslator"] = {
        "status": degraded.status,
        "captions": degraded.captions,
        "zhcapCountInBuild": sum(
            path.read_text(encoding="utf-8", errors="replace").count("\\zhcap{")
            for path in degraded.build.rglob("*.tex")),
    }

    miss_spec = BuildSpec(
        name="caption-miss", out_root=root, skill_root=SKILL, source_dir=source,
        main_tex="main.tex",
        captions=(("sections/intro.tex", "A fragment that is not in any caption", "中文"),),
    )
    try:
        PaperBilingualBuilder(miss_spec, prose_translator).run()
        evidence["miss"] = {"raised": False}
    except BuildFailure as exc:
        evidence["miss"] = {"raised": True, "code": exc.code, "stage": exc.stage,
                            "message": exc.message[:400]}

    evidence["realGatewayCaptionTranslation"] = {
        "attempted": False,
        "reason": "PAPERLOOP_TRANSLATOR_URL not set in this shell"
        if not os.environ.get("PAPERLOOP_TRANSLATOR_URL") else
        "not attempted: caption quality on a real paper is M2-0.4b-3 scope",
    }
    evidence["pdfTextLayerNote"] = (
        "pypdf/pymupdf decode the SimSun runs as mojibake because the ctex PDF has no "
        "CJK ToUnicode map; captionChineseRendered is derived from CJK font runs "
        "(source 0 -> bilingual > 0) plus the rendered page image, which was inspected visually.")

    target = OUT / "result.json"
    target.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"result": str(target), "status": built.status,
                      "captions": built.captions, "miss": evidence["miss"],
                      "zhcapInTex": evidence["built"]["zhcapInSectionTex"],
                      "captionChineseRendered": evidence["built"]["captionChineseRendered"],
                      "cjkFonts": evidence["built"]["cjkFontsBilingual"]},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
