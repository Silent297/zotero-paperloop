"""M2-0.4 TeX/bilingual build adapter.

This wraps the installed ``paper-bilingual-tex`` scripts; it does not copy or
modify the skill. Translation is injected so the adapter can be tested without an
LLM and later driven by Codex:

    translator(dump_text, relative_tex_path) -> [one Chinese line per prose run]

The adapter never fabricates a ready deliverable. A build with untranslated
captions is reported as ``degraded``; the JobRunner must not mark it ready.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

Translator = Callable[[str, str], list[str]]
SECTION_DIRS = ("sections", "sec", "text", "")


class BuildFailure(Exception):
    def __init__(self, code: str, stage: str, message: str):
        super().__init__(message)
        self.code = code
        self.stage = stage
        self.message = message


@dataclass(frozen=True)
class BuildSpec:
    name: str
    out_root: Path
    skill_root: Path
    arxiv_id: str | None = None
    source_dir: Path | None = None
    main_tex: str | None = None
    timeout_seconds: int = 1800
    captions: tuple[tuple[str, str, str], ...] = ()
    skip_translation: bool = False


@dataclass
class BuildResult:
    status: str
    root: Path
    src: Path
    build: Path
    source_pdf: Path | None
    bilingual_pdf: Path | None
    pages_source: int | None
    pages_bilingual: int | None
    sections: list[dict] = field(default_factory=list)
    checks: dict = field(default_factory=dict)
    captions: dict = field(default_factory=dict)
    logs: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        def digest(path: Path | None) -> str | None:
            return hashlib.sha256(path.read_bytes()).hexdigest() if path and path.is_file() else None
        return {
            "status": self.status,
            "root": str(self.root),
            "src": str(self.src),
            "build": str(self.build),
            "sourcePdf": str(self.source_pdf) if self.source_pdf else None,
            "bilingualPdf": str(self.bilingual_pdf) if self.bilingual_pdf else None,
            "sourcePdfSha256": digest(self.source_pdf),
            "bilingualPdfSha256": digest(self.bilingual_pdf),
            "pagesSource": self.pages_source,
            "pagesBilingual": self.pages_bilingual,
            "sections": self.sections,
            "checks": self.checks,
            "captions": self.captions,
            "logs": self.logs,
        }


class PaperBilingualBuilder:
    def __init__(self, spec: BuildSpec, translator: Translator | None = None):
        self.spec = spec
        self.translator = translator
        if translator is None and not spec.skip_translation:
            raise BuildFailure("ENV_DEPENDENCY_MISSING", "translating_sections", "a translator is required")
        self.root = (spec.out_root / spec.name).resolve()
        self.src = self.root / "src"
        self.build = self.root / "build"
        self.work = self.root / "_work"
        self.skill_root = spec.skill_root.resolve()
        self.logs: list[str] = []
        self.sections: list[dict] = []

    def run(self) -> BuildResult:
        self._prepare_source()
        main = self._find_main(self.src)
        self._compile(self.src, main, "source")
        self._prepare_build(main)
        if not self.spec.skip_translation:
            self._translate_sections(main)
            self._apply_captions()
        self._compile(self.build, main, "bilingual")
        checks = self._verify(main)
        source_pdf = self.src / f"{Path(main).stem}.pdf"
        bilingual_pdf = self.build / f"{Path(main).stem}.pdf"
        caption_count = self._caption_count()
        captions_ok = caption_count == 0 or bool(self.spec.captions)
        status = "built" if checks["counts"] and checks["english"] else "failed"
        if status == "built" and not captions_ok:
            status = "degraded"
        if status != "failed" and self.spec.skip_translation:
            status = "scaffolded"
        result = BuildResult(
            status=status, root=self.root, src=self.src, build=self.build,
            source_pdf=source_pdf if source_pdf.is_file() else None,
            bilingual_pdf=bilingual_pdf if bilingual_pdf.is_file() else None,
            pages_source=self._pages(source_pdf), pages_bilingual=self._pages(bilingual_pdf),
            sections=self.sections, checks=checks,
            captions={"required": caption_count, "provided": len(self.spec.captions),
                      "translated": captions_ok},
            logs=self.logs,
        )
        if status == "failed":
            raise BuildFailure("VERIFY_COUNTS_FAILED" if not checks["counts"] else "ENGLISH_CHANGED",
                               "verifying", "TeX build did not pass both checkers")
        return result

    # ---- source / scaffold -------------------------------------------------
    def _prepare_source(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        if self.spec.source_dir is not None:
            if self.src.exists():
                shutil.rmtree(self.src)
            shutil.copytree(self.spec.source_dir, self.src)
            self.build.mkdir(parents=True, exist_ok=True)
            return
        if not self.spec.arxiv_id:
            raise BuildFailure("PAPER_MISMATCH", "confirming_paper", "arxiv_id or source_dir is required")
        scaffold = self.skill_root / "scripts/scaffold.ps1"
        if not scaffold.is_file():
            raise BuildFailure("ENV_DEPENDENCY_MISSING", "scaffolding", f"missing scaffold: {scaffold}")
        command = ["powershell", "-NoProfile", "-NonInteractive", "-File", str(scaffold),
                   "-Name", self.spec.name, "-Arxiv", self.spec.arxiv_id,
                   "-OutRoot", str(self.spec.out_root.resolve())]
        if self.spec.main_tex:
            command.extend(["-Main", self.spec.main_tex])
        process = self._run(command, self.spec.out_root.resolve(), "scaffold")
        src_pdf = list(self.src.glob("*.pdf"))
        # scaffold.ps1 can return non-zero on a PowerShell stderr warning even though
        # the source PDF is valid. The adapter re-copies, patches and compiles build/
        # itself, so only a missing source PDF is fatal here.
        if process.returncode != 0 and not src_pdf:
            raise BuildFailure("BASELINE_COMPILE_FAILED", "scaffolding", "scaffold failed; see logs")

    # ---- build / patch -----------------------------------------------------
    def _prepare_build(self, main: str) -> None:
        if self.spec.source_dir is not None or not self.build.exists():
            if self.build.exists():
                shutil.rmtree(self.build)
            shutil.copytree(self.src, self.build)
        patch = self.skill_root / "scripts/patch_bilingual.py"
        main_path = self.build / main
        self._run([sys.executable, "-B", str(patch), str(main_path)], self.build, "patch")
        if "BILINGUAL PATCH" not in main_path.read_text(encoding="utf-8", errors="replace"):
            raise BuildFailure("INTERNAL_ERROR", "patch", f"patch did not apply to {main_path}")

    def _translate_sections(self, main: str) -> None:
        sub = self._pick_sub()
        if not sub:
            return
        for path in sorted((self.build / sub).glob("*.tex")):
            if path.name == Path(main).name:
                continue
            relative = path.relative_to(self.build)
            list_run = self._run([sys.executable, "-B", str(self.skill_root / "scripts/apply_zh2.py"),
                                  "list", str(path)], self.build, "translate:list")
            match = re.search(r"行段数:\s*(\d+)", list_run.stdout)
            count = int(match.group(1)) if match else 0
            if count == 0:
                self.sections.append({"path": str(relative), "runs": 0, "translated": 0})
                continue
            work_dir = self.work / relative.parent
            work_dir.mkdir(parents=True, exist_ok=True)
            dump = work_dir / f"{relative.stem}.dump.txt"
            self._run([sys.executable, "-B", str(self.skill_root / "scripts/apply_zh2.py"),
                       "dump", str(path), str(dump)], self.build, "translate:dump")
            translated = self.translator(dump.read_text(encoding="utf-8"), str(relative))
            if len(translated) != count or any(not line.strip() or "\n" in line for line in translated):
                raise BuildFailure("TRANSLATION_COUNT_MISMATCH", "translating_sections",
                                   f"{relative}: expected {count} single-line translations, got {len(translated)}")
            zh = work_dir / f"{relative.stem}.zh.txt"
            zh.write_text("\n".join(line.strip() for line in translated) + "\n", encoding="utf-8")
            out = work_dir / f"{relative.stem}.out.tex"
            self._run([sys.executable, "-B", str(self.skill_root / "scripts/apply_zh2.py"),
                       "apply", str(path), str(zh), str(out)], self.build, "translate:apply")
            shutil.copyfile(out, path)
            self.sections.append({"path": str(relative), "runs": count, "translated": len(translated)})

    def _apply_captions(self) -> None:
        if not self.spec.captions:
            return
        tsv = self.work / "captions.tsv"
        tsv.parent.mkdir(parents=True, exist_ok=True)
        tsv.write_text("\n".join("\t".join(row) for row in self.spec.captions) + "\n", encoding="utf-8")
        process = self._run([sys.executable, "-B", str(self.skill_root / "scripts/add_captions.py"),
                             str(tsv), "--root", str(self.build)], self.build, "captions")
        match = re.search(r"插入\s+(\d+)/(\d+)", process.stdout)
        if not match or match.group(1) != match.group(2) or int(match.group(2)) != len(self.spec.captions):
            raise BuildFailure("CAPTION_INCOMPLETE", "translating_captions",
                               f"caption insertion mismatch: {process.stdout[-1500:]}")

    # ---- compile / verify --------------------------------------------------
    def _compile(self, directory: Path, main: str, label: str) -> None:
        process = self._run(["latexmk", "-pdf", "-interaction=nonstopmode", main], directory, f"compile:{label}")
        pdf = directory / f"{Path(main).stem}.pdf"
        log = directory / f"{Path(main).stem}.log"
        if process.returncode != 0 and not pdf.is_file():
            raise BuildFailure("BASELINE_COMPILE_FAILED" if label == "source" else "VERIFY_COUNTS_FAILED",
                               "scaffolding" if label == "source" else "verifying",
                               f"{label} compile failed; see {log}")
        if log.is_file():
            text = log.read_text(encoding="utf-8", errors="replace")
            if re.search(r"(?m)^!", text) or "Missing character" in text:
                raise BuildFailure("VERIFY_COUNTS_FAILED", "verifying",
                                   f"{label} log has TeX errors or missing characters")

    def _verify(self, main: str) -> dict:
        sub = self._pick_sub() or "sections"
        counts = self._run([sys.executable, "-B", str(self.skill_root / "scripts/verify_counts.py"),
                            str(self.src), str(self.build), sub, Path(main).stem], self.build, "verify:counts")
        english = self._run([sys.executable, "-B", str(self.skill_root / "scripts/check_english_intact.py"),
                             str(self.src), str(self.build), sub], self.build, "verify:english")
        return {"counts": counts.returncode == 0, "english": english.returncode == 0,
                "countsOutput": counts.stdout[-2000:], "englishOutput": english.stdout[-2000:]}

    # ---- helpers -----------------------------------------------------------
    def _run(self, command: list[str], cwd: Path, stage: str) -> subprocess.CompletedProcess:
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
        try:
            process = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True,
                                     encoding="utf-8", errors="replace", timeout=self.spec.timeout_seconds)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise BuildFailure("ENV_DEPENDENCY_MISSING" if isinstance(exc, OSError) else "INTERNAL_ERROR",
                               stage, str(exc)) from exc
        self.logs.append(f"[{stage}] exit={process.returncode} cmd={command} "
                         f"stdout={process.stdout[-1000:]!r} stderr={process.stderr[-1000:]!r}")
        if process.returncode != 0 and stage in {
            "patch", "translate:list", "translate:dump", "translate:apply"
        }:
            detail = (process.stderr or process.stdout or "no output")[-1500:]
            raise BuildFailure("INTERNAL_ERROR", stage, f"{stage} failed: {detail}")
        return process

    def _pick_sub(self) -> str | None:
        for sub in SECTION_DIRS:
            directory = self.build / sub if sub else self.build
            if directory.is_dir() and any(directory.glob("*.tex")):
                return sub
        return None

    def _find_main(self, directory: Path) -> str:
        if self.spec.main_tex:
            if not (directory / self.spec.main_tex).is_file():
                raise BuildFailure("PAPER_MISMATCH", "confirming_paper", f"missing main tex: {self.spec.main_tex}")
            return self.spec.main_tex
        candidates = [path for path in directory.glob("*.tex")
                      if "\\documentclass" in path.read_text(encoding="utf-8", errors="replace")[:4000]]
        if not candidates:
            raise BuildFailure("PAPER_MISMATCH", "confirming_paper", "no \\documentclass found")
        return candidates[0].name

    def _caption_count(self) -> int:
        return sum(path.read_text(encoding="utf-8", errors="replace").count("\\caption")
                   for path in self.src.rglob("*.tex"))

    @staticmethod
    def _pages(path: Path) -> int | None:
        if not path.is_file():
            return None
        try:
            from pypdf import PdfReader
            return len(PdfReader(str(path)).pages)
        except Exception:
            return None
