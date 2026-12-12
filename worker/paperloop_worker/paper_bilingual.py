"""M2-0.4 TeX/bilingual build adapter.

This wraps the installed ``paper-bilingual-tex`` scripts; it does not copy or
modify the skill. Translation is injected so the adapter can be tested without an
LLM and later driven by Codex:

    translator(dump_text, relative_tex_path) -> [one Chinese line per prose run]
    caption_translator([english captions], relative_tex_path) -> [one Chinese line per caption]

Captions are extracted from ``src/**/*.tex`` with nested-brace and comment
handling (``scan_captions``); ``add_captions.py`` must report ``插入 N/N`` with N
equal to every insertable caption, otherwise the build fails with
``CAPTION_INCOMPLETE``.

The adapter never fabricates a ready deliverable. A build whose captions could
not all be translated (or whose captions are only multi-line/unnumbered, which
``add_captions.py`` cannot insert after) is reported as ``degraded``; the
JobRunner must not mark it ready.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

Translator = Callable[[str, str], list[str]]
# caption translator: (english captions of one file, relative tex path) -> same-length Chinese lines
CaptionTranslator = Callable[[list[str], str], list[str]]
SECTION_DIRS = ("sections", "sec", "text", "")
CAPTION_COMMAND_RE = re.compile(r"\\captionof(?![A-Za-z])|\\caption(?![A-Za-z])")


class BuildFailure(Exception):
    def __init__(self, code: str, stage: str, message: str):
        super().__init__(message)
        self.code = code
        self.stage = stage
        self.message = message


@dataclass(frozen=True)
class CaptionMatch:
    """One caption that ``add_captions.py`` can insert a ``\\zhcap`` for."""

    path: str      # relative to the source root, POSIX separators
    fragment: str  # the whole stripped caption line, unique inside its file
    text: str      # English caption text with nested braces resolved
    line: int

    def as_row(self, chinese: str) -> tuple[str, str, str]:
        return (self.path, self.fragment, chinese)


@dataclass
class CaptionScan:
    matches: list[CaptionMatch] = field(default_factory=list)
    unsupported: list[dict] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.matches) + len(self.unsupported)

    def to_dict(self) -> dict:
        return {
            "total": self.total,
            "matches": [{"path": m.path, "line": m.line, "text": m.text, "fragment": m.fragment}
                        for m in self.matches],
            "unsupported": self.unsupported,
        }


def _strip_comment(line: str) -> str:
    """Drop a ``%`` comment; ``\\%`` stays literal text."""
    out: list[str] = []
    index = 0
    while index < len(line):
        char = line[index]
        if char == "\\":
            out.append(line[index:index + 2])
            index += 2
            continue
        if char == "%":
            break
        out.append(char)
        index += 1
    return "".join(out)


def _match_delimiter(text: str, start: int, opening: str, closing: str) -> int | None:
    depth = 0
    index = start
    while index < len(text):
        char = text[index]
        if char == "\\":
            index += 2  # escaped pair, e.g. \{ or \}
            continue
        if char == opening:
            depth += 1
        elif char == closing:
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return None


def _match_brace(text: str, start: int) -> int | None:
    return _match_delimiter(text, start, "{", "}")


def _match_bracket(text: str, start: int) -> int | None:
    return _match_delimiter(text, start, "[", "]")


def _scan_caption_line(line: str) -> list[tuple[str, str | None, str | None]]:
    """Return ``(command, text, reason)`` for every caption command on one line.

    ``text`` is None and ``reason`` names why the caption cannot be handled by
    ``add_captions.py`` (unnumbered ``\\caption*``, multi-line, no argument).
    """
    results: list[tuple[str, str | None, str | None]] = []
    for match in CAPTION_COMMAND_RE.finditer(line):
        command = match.group(0)
        index = match.end()
        if command == "\\caption" and index < len(line) and line[index] == "*":
            results.append((command, None, "unnumbered"))
            continue
        if index < len(line) and line[index] == "[":
            close = _match_bracket(line, index)
            if close is None:
                results.append((command, None, "unclosed-short-caption"))
                continue
            index = close + 1
        while index < len(line) and line[index].isspace():
            index += 1
        if command == "\\captionof":
            if index >= len(line) or line[index] != "{":
                results.append((command, None, "captionof-without-float"))
                continue
            close = _match_brace(line, index)
            if close is None:
                results.append((command, None, "multi-line"))
                continue
            index = close + 1
            while index < len(line) and line[index].isspace():
                index += 1
        if index >= len(line) or line[index] != "{":
            results.append((command, None, "caption-without-argument"))
            continue
        close = _match_brace(line, index)
        if close is None:
            results.append((command, None, "multi-line"))
            continue
        results.append((command, line[index + 1:close], None))
    return results


def _reject_ambiguous_fragments(matches: list[CaptionMatch]) -> None:
    by_path: dict[str, list[CaptionMatch]] = {}
    for item in matches:
        by_path.setdefault(item.path, []).append(item)
    for path, group in by_path.items():
        for index, first in enumerate(group):
            for second in group[index + 1:]:
                if first.fragment == second.fragment:
                    continue  # identical lines are matched in order by add_captions.py
                if first.fragment in second.fragment or second.fragment in first.fragment:
                    raise BuildFailure(
                        "CAPTION_FRAGMENT_AMBIGUOUS", "translating_captions",
                        f"{path}: caption on line {first.line} and line {second.line} overlap; "
                        "cannot build a unique fragment")


def scan_captions(source_dir: Path) -> CaptionScan:
    """Extract ``\\caption{...}``/``\\captionof{...}{...}`` from ``source_dir/**/*.tex``.

    Nested braces are balanced and ``%`` comments are skipped. Only captures that
    ``add_captions.py`` can insert after (single line, unnumbered variants
    excluded) become matches; everything else is reported in ``unsupported`` so
    the build can degrade instead of pretending the caption was translated.
    """
    source_dir = Path(source_dir)
    scan = CaptionScan()
    for path in sorted(source_dir.rglob("*.tex")):
        relative = path.relative_to(source_dir).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        for lineno, raw in enumerate(text.splitlines(), 1):
            line = _strip_comment(raw)
            if "\\caption" not in line:
                continue
            stripped = line.strip()
            for command, caption_text, reason in _scan_caption_line(stripped):
                if reason is None and "\t" in stripped:
                    reason = "tab-in-line"
                if reason is None and not caption_text.strip():
                    reason = "empty-caption"
                if reason is not None:
                    scan.unsupported.append({"path": relative, "line": lineno,
                                             "command": command, "reason": reason})
                    continue
                scan.matches.append(CaptionMatch(path=relative, fragment=stripped,
                                                 text=caption_text, line=lineno))
    _reject_ambiguous_fragments(scan.matches)
    return scan


def extract_captions(source_dir: Path) -> list[CaptionMatch]:
    """`(relative path, unique caption fragment, English text)` for one document."""
    return scan_captions(source_dir).matches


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
    caption_translator: CaptionTranslator | None = None
    skip_translation: bool = False
    section_subset: tuple[str, ...] = ()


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
    translator_usage: dict | None = None
    elapsed_seconds: float | None = None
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
            "translatorUsage": self.translator_usage,
            "elapsedSeconds": self.elapsed_seconds,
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
        self.caption_rows: list[tuple[str, str, str]] = []
        self.caption_inserted = 0

    def run(self) -> BuildResult:
        started = time.monotonic()
        self._prepare_source()
        main = self._find_main(self.src)
        self._compile(self.src, main, "source")
        self._prepare_build(main)
        scan = scan_captions(self.src)
        if not self.spec.skip_translation:
            self._translate_sections(main)
            self._apply_captions(scan)
        self._compile(self.build, main, "bilingual")
        checks = self._verify(main)
        source_pdf = self.src / f"{Path(main).stem}.pdf"
        bilingual_pdf = self.build / f"{Path(main).stem}.pdf"
        captions_ok = scan.total == 0 or (
            not scan.unsupported and self.caption_inserted == len(scan.matches))
        status = "built" if checks["counts"] and checks["english"] else "failed"
        if status == "built":
            if self.spec.skip_translation:
                status = "scaffolded"
            elif not captions_ok or self.spec.section_subset:
                status = "degraded"
        result = BuildResult(
            status=status, root=self.root, src=self.src, build=self.build,
            source_pdf=source_pdf if source_pdf.is_file() else None,
            bilingual_pdf=bilingual_pdf if bilingual_pdf.is_file() else None,
            pages_source=self._pages(source_pdf), pages_bilingual=self._pages(bilingual_pdf),
            sections=self.sections, checks=checks,
            captions={"required": scan.total, "insertable": len(scan.matches),
                      "provided": len(self.caption_rows), "inserted": self.caption_inserted,
                      "translated": captions_ok, "unsupported": scan.unsupported[:20]},
            translator_usage=self._translator_usage(),
            elapsed_seconds=round(time.monotonic() - started, 2),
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
        subset = {self._normalize_rel(item) for item in self.spec.section_subset}
        section_paths = {
            path.relative_to(self.build).as_posix(): path
            for path in sorted((self.build / sub).glob("*.tex"))
            if path != self.build / main
        } if sub is not None else {}
        missing = subset.difference(section_paths)
        if missing:
            raise BuildFailure("PAPER_MISMATCH", "translating_sections",
                               f"unknown section files: {sorted(missing)}")
        for relative, path in section_paths.items():
            if subset and relative not in subset:
                self.sections.append({"path": relative, "runs": None, "translated": 0,
                                      "skipped": "not-in-subset"})
                continue
            list_run = self._run([sys.executable, "-B", str(self.skill_root / "scripts/apply_zh2.py"),
                                  "list", str(path)], self.build, "translate:list")
            match = re.search(r"行段数:\s*(\d+)", list_run.stdout)
            count = int(match.group(1)) if match else 0
            if count == 0:
                self.sections.append({"path": relative, "runs": 0, "translated": 0})
                continue
            work_dir = self.work / Path(relative).parent
            work_dir.mkdir(parents=True, exist_ok=True)
            stem = Path(relative).stem
            dump = work_dir / f"{stem}.dump.txt"
            self._run([sys.executable, "-B", str(self.skill_root / "scripts/apply_zh2.py"),
                       "dump", str(path), str(dump)], self.build, "translate:dump")
            before = self._translator_usage()
            started = time.monotonic()
            translated = self.translator(dump.read_text(encoding="utf-8"), relative)
            elapsed = time.monotonic() - started
            after = self._translator_usage()
            if len(translated) != count or any(not line.strip() or "\n" in line for line in translated):
                raise BuildFailure("TRANSLATION_COUNT_MISMATCH", "translating_sections",
                                   f"{relative}: expected {count} single-line translations, got {len(translated)}")
            zh = work_dir / f"{stem}.zh.txt"
            zh.write_text("\n".join(line.strip() for line in translated) + "\n", encoding="utf-8")
            out = work_dir / f"{stem}.out.tex"
            self._run([sys.executable, "-B", str(self.skill_root / "scripts/apply_zh2.py"),
                       "apply", str(path), str(zh), str(out)], self.build, "translate:apply")
            shutil.copyfile(out, path)
            entry: dict = {"path": relative, "runs": count, "translated": len(translated),
                           "seconds": round(elapsed, 2)}
            delta = self._usage_delta(before, after)
            if delta is not None:
                entry["translatorUsage"] = delta
            self.sections.append(entry)

    @staticmethod
    def _normalize_rel(value: str) -> str:
        return str(value).replace("\\", "/").strip("/")

    def _translator_usage(self) -> dict | None:
        getter = getattr(self.translator, "usage", None)
        if not callable(getter):
            return None
        try:
            return dict(getter())
        except Exception:
            return None

    @staticmethod
    def _usage_delta(before: dict | None, after: dict | None) -> dict | None:
        if not before or not after:
            return None
        delta: dict = {}
        for key in ("calls", "promptTokens", "completionTokens", "totalTokens", "seconds"):
            if key in before and key in after:
                delta[key] = round(after[key] - before[key], 2)
        return delta or None

    def _apply_captions(self, scan: CaptionScan) -> None:
        rows = list(self.spec.captions) if self.spec.captions else self._auto_caption_rows(scan)
        self.caption_rows = rows
        if not rows:
            return  # captions left untranslated: run() reports degraded, never built
        if len(rows) != len(scan.matches):
            raise BuildFailure(
                "CAPTION_INCOMPLETE", "translating_captions",
                f"{len(rows)} caption rows for {len(scan.matches)} insertable caption(s); "
                "every caption needs one row")
        for rel, fragment, zh in rows:
            if "\t" in fragment or "\t" in zh or not zh.strip():
                raise BuildFailure("CAPTION_INCOMPLETE", "translating_captions",
                                   f"caption row for {rel} is not a valid TSV row")
        tsv = self.work / "captions.tsv"
        tsv.parent.mkdir(parents=True, exist_ok=True)
        tsv.write_text("\n".join("\t".join(row) for row in rows) + "\n", encoding="utf-8")
        process = self._run([sys.executable, "-B", str(self.skill_root / "scripts/add_captions.py"),
                             str(tsv), "--root", str(self.build)], self.build, "captions")
        stdout = process.stdout or ""
        match = re.search(r"插入\s+(\d+)/(\d+)", stdout)
        if not match:
            raise BuildFailure("CAPTION_INCOMPLETE", "translating_captions",
                               f"add_captions printed no 插入 N/M: {stdout[-1500:]}")
        inserted, requested = int(match.group(1)), int(match.group(2))
        if inserted != requested or requested != len(rows):
            raise BuildFailure("CAPTION_INCOMPLETE", "translating_captions",
                               f"caption insertion mismatch 插入 {inserted}/{requested} "
                               f"for {len(rows)} row(s): {stdout[-1500:]}")
        self.caption_inserted = inserted

    def _auto_caption_rows(self, scan: CaptionScan) -> list[tuple[str, str, str]]:
        """Translate every extracted caption, one Chinese line per caption."""
        if not scan.matches or self.spec.caption_translator is None:
            return []
        rows: list[tuple[str, str, str]] = []
        grouped: dict[str, list[CaptionMatch]] = {}
        for item in scan.matches:
            grouped.setdefault(item.path, []).append(item)
        for relative, group in grouped.items():
            translated = self.spec.caption_translator([item.text for item in group], relative)
            if not isinstance(translated, list) or len(translated) != len(group):
                raise BuildFailure(
                    "CAPTION_TRANSLATION_FAILED", "translating_captions",
                    f"{relative}: expected {len(group)} caption translations, "
                    f"got {len(translated) if isinstance(translated, list) else type(translated).__name__}")
            for item, chinese in zip(group, translated):
                text = (chinese or "").strip()
                if not text or "\n" in text or "\t" in text:
                    raise BuildFailure("CAPTION_TRANSLATION_FAILED", "translating_captions",
                                       f"{relative} line {item.line}: caption translation is not one line")
                rows.append(item.as_row(text))
        return rows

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

    @staticmethod
    def _pages(path: Path) -> int | None:
        if not path.is_file():
            return None
        try:
            from pypdf import PdfReader
            return len(PdfReader(str(path)).pages)
        except Exception:
            return None
