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
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .http_translator import TranslationCancelled

Translator = Callable[[str, str], list[str]]
# caption translator: (english captions of one file, relative tex path) -> same-length Chinese lines
CaptionTranslator = Callable[[list[str], str], list[str]]
SECTION_DIRS = ("sections", "sec", "text", "")
CAPTION_COMMAND_RE = re.compile(r"\\(?:captionof|caption)(?![A-Za-z])|\\[^\r\n]")


class BuildFailure(Exception):
    def __init__(self, code: str, stage: str, message: str):
        super().__init__(message)
        self.code = code
        self.stage = stage
        self.message = message


class BuildCancelled(Exception):
    """A long build observed a durable cancel request between sections."""

    def __init__(self, stage: str, message: str = "build cancelled"):
        super().__init__(message)
        self.stage = stage
        self.message = message


@dataclass(frozen=True)
class CaptionMatch:
    """The source text and closing offset of one LaTeX caption."""

    path: str
    fragment: str
    text: str
    line: int
    end: int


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


def _caption_bounds(text: str, command: str, start: int) -> tuple[int, int] | str:
    index = re.compile(r"\s*").match(text, start).end()
    if text[index:index + 1] == "*":
        return "unnumbered"
    if command == "\\captionof":
        close = _match_brace(text, index) if text[index:index + 1] == "{" else None
        if close is None:
            return "captionof-without-float"
        index = re.compile(r"\s*").match(text, close + 1).end()
    if text[index:index + 1] == "[":
        close = _match_bracket(text, index)
        if close is None:
            return "unclosed-short-caption"
        index = re.compile(r"\s*").match(text, close + 1).end()
    if text[index:index + 1] != "{":
        return "caption-without-argument"
    close = _match_brace(text, index)
    if close is None:
        return "unclosed-caption"
    if not text[index + 1:close].strip():
        return "empty-caption"
    return index, close


def scan_captions(source_dir: Path) -> CaptionScan:
    """Find balanced caption arguments and preserve offsets into the original TeX."""
    scan = CaptionScan()
    for path in sorted(source_dir.rglob("*.tex")):
        relative = path.relative_to(source_dir).as_posix()
        text = path.read_bytes().decode("utf-8", errors="replace")
        if "\\caption" not in text:
            continue
        lines = text.splitlines(keepends=True)
        masked = "".join(_strip_comment(line).ljust(len(line)) for line in lines)
        consumed = 0
        for match in CAPTION_COMMAND_RE.finditer(masked):
            command = match.group()
            if match.start() < consumed or command not in ("\\caption", "\\captionof"):
                continue
            line = text.count("\n", 0, match.start()) + 1
            bounds = _caption_bounds(masked, command, match.end())
            if isinstance(bounds, str):
                scan.unsupported.append({"path": relative, "line": line,
                                         "command": command, "reason": bounds})
                continue
            opening, closing = bounds
            consumed = closing + 1
            fragment = masked[match.start():consumed].strip()
            english = " ".join(masked[opening + 1:closing].split())
            scan.matches.append(CaptionMatch(relative, fragment, english, line, consumed))
    return scan


def extract_captions(source_dir: Path) -> list[CaptionMatch]:
    """`(relative path, unique caption fragment, English text)` for one document."""
    return scan_captions(source_dir).matches


def caption_signature(matches: list[CaptionMatch]) -> list[tuple[str, str]]:
    """Identify captions by their text, not by the whitespace around it.

    ``apply_zh2`` rewrites the .tex files, which can collapse or reflow the
    spaces inside a caption without touching a single word. Comparing raw
    fragments made that harmless reformatting look like a caption change, so the
    guard compares whitespace-normalised text instead.
    """
    return [(item.path, " ".join(item.fragment.split())) for item in matches]


# A model that keeps LaTeX commands sometimes emits a stray backslash in front of
# a Chinese character ("\与"). TeX reads that as an undefined control sequence and
# the bilingual compile dies, so the character is kept and the backslash dropped.
_STRAY_BACKSLASH = re.compile(r"\\(?=[^\x00-\x7f])")


def sanitize_caption(line: str) -> str:
    """Remove backslashes that prefix a non-ASCII character (never a real command)."""
    return _STRAY_BACKSLASH.sub("", line)


def caption_line_ranges(source_dir: Path) -> dict[str, list[tuple[int, int]]]:
    """Line spans of every caption argument, per file.

    The skill's run detector counts a long caption as a prose paragraph. Translating
    that run puts ``\\zh{...}`` *inside* ``\\caption{...}``, which corrupts the
    caption and makes the "caption source changed" guard fail. Runs overlapping one
    of these spans are skipped, exactly like the preamble runs above.
    """
    ranges: dict[str, list[tuple[int, int]]] = {}
    for match in scan_captions(source_dir).matches:
        text = (source_dir / match.path).read_bytes().decode("utf-8", errors="replace")
        end = text.count("\n", 0, match.end) + 1
        ranges.setdefault(match.path, []).append((match.line, end))
    return ranges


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
    extra_prose_files: tuple[str, ...] = ()
    translation_cache: bool = False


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
    def __init__(self, spec: BuildSpec, translator: Translator | None = None,
                 cancel_check: Callable[[], bool] | None = None):
        self.spec = spec
        self.translator = translator
        self.cancel_check = cancel_check
        # Backends that support mid-request cancellation (the HTTP translator)
        # poll this predicate while their blocking request is in flight.
        if cancel_check is not None:
            for candidate in (translator, spec.caption_translator):
                if candidate is not None and hasattr(candidate, "cancel_check"):
                    candidate.cancel_check = cancel_check
        if translator is None and not spec.skip_translation:
            raise BuildFailure("ENV_DEPENDENCY_MISSING", "translating_sections", "a translator is required")
        self.root = (spec.out_root / spec.name).resolve()
        self.src = self.root / "src"
        self.build = self.root / "build"
        self.work = self.root / "_work"
        self.skill_root = spec.skill_root.resolve()
        self.logs: list[str] = []
        self.sections: list[dict] = []
        self.caption_ranges: dict[str, list[tuple[int, int]]] = {}
        self.caption_rows: list[tuple[str, str, str]] = []
        self.caption_inserted = 0
        self.caption_cache = {"hit": 0, "miss": 0}

    def _check_cancel(self, stage: str) -> None:
        if self.cancel_check is not None and self.cancel_check():
            raise BuildCancelled(stage)

    def run(self) -> BuildResult:
        started = time.monotonic()
        self._check_cancel("scaffolding")
        self._prepare_source()
        main = self._find_main(self.src)
        self._check_cancel("scaffolding")
        self._compile(self.src, main, "source")
        self._prepare_build(main)
        # Captions are translated by their own pass; prose runs that sit inside a
        # caption argument must stay untouched, so remember their line spans.
        self.caption_ranges = caption_line_ranges(self.build)
        self._check_cancel("translating_sections")
        scan = scan_captions(self.src)
        if not self.spec.skip_translation:
            self._translate_sections(main)
            self._check_cancel("translating_sections")
            self._apply_captions(scan)
        self._check_cancel("verifying")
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
                      "translated": captions_ok, "unsupported": scan.unsupported[:20],
                      "cache": self.caption_cache},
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
        # Always rebuild from the pristine source. The arXiv path used to keep a
        # build/ left behind by scaffold (and by any earlier failed attempt), so
        # a retry translated files that already carried \zh insertions and
        # double-applied them. src/ is the immutable input on both paths.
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
        } if sub is not None else {}
        for relative in map(self._normalize_rel, self.spec.extra_prose_files):
            path = self.build / relative
            if (path.suffix != ".tex" or not path.resolve().is_relative_to(self.build)
                    or not path.is_file()):
                raise BuildFailure("PAPER_MISMATCH", "translating_sections",
                                   f"unknown prose file: {relative}")
            section_paths.setdefault(relative, path)
        missing = subset.difference(section_paths)
        if missing:
            raise BuildFailure("PAPER_MISMATCH", "translating_sections",
                               f"unknown section files: {sorted(missing)}")
        for relative, path in section_paths.items():
            self._check_cancel("translating_sections")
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
            dump_text = dump.read_text(encoding="utf-8")
            digest = hashlib.sha256(dump_text.encode("utf-8")).hexdigest()
            stamp = work_dir / f"{stem}.dump.sha256"
            cached = work_dir / f"{stem}.zh.txt"
            cache_hit = False
            if (self.spec.translation_cache and stamp.is_file() and cached.is_file()
                    and stamp.read_text(encoding="utf-8").strip() == digest):
                cached_lines = [line for line in cached.read_text(encoding="utf-8").splitlines() if line.strip()]
                if len(cached_lines) == count:
                    translated = self._skip_preamble_runs(path, relative, cached_lines)
                    cache_hit, elapsed, delta = True, 0.0, None
            if not cache_hit:
                self._check_cancel("translating_sections")
                before = self._translator_usage()
                started = time.monotonic()
                try:
                    translated = self.translator(dump_text, relative)
                except TranslationCancelled as exc:
                    raise BuildCancelled("translating_sections") from exc
                elapsed = time.monotonic() - started
                after = self._translator_usage()
                delta = self._usage_delta(before, after)
                translated = self._skip_preamble_runs(path, relative, translated)
                if len(translated) != count or any(not line.strip() or "\n" in line for line in translated):
                    raise BuildFailure("TRANSLATION_COUNT_MISMATCH", "translating_sections",
                                       f"{relative}: expected {count} single-line translations, got {len(translated)}")
                cached.write_text("\n".join(line.strip() for line in translated) + "\n", encoding="utf-8")
                stamp.write_text(digest + "\n", encoding="utf-8")
            # Apply exactly what the guards decided: the cache file may still hold
            # translations for runs that are now skipped (preamble, caption).
            apply_source = work_dir / f"{stem}.zh.apply.txt"
            apply_source.write_text("\n".join(line.strip() for line in translated) + "\n",
                                    encoding="utf-8")
            out = work_dir / f"{stem}.out.tex"
            applied = self._run([sys.executable, "-B", str(self.skill_root / "scripts/apply_zh2.py"),
                                 "apply", str(path), str(apply_source), str(out)], self.build,
                                "translate:apply")
            inserted = re.search(r"已插入\s+(\d+)\s+段中文", applied.stdout)
            skipped = sum(line.strip() in {"-", "[skip]", "SKIP"} for line in translated)
            # A file whose every run is skipped (preamble-only, or a caption the
            # run detector swallowed) legitimately inserts nothing, and apply_zh2
            # prints no count in that case.
            applied_count = int(inserted.group(1)) if inserted else 0
            if applied_count != count - skipped:
                raise BuildFailure("TRANSLATION_COUNT_MISMATCH", "translating_sections",
                                   f"{relative}: expected {count - skipped} applied translations")
            shutil.copyfile(out, path)
            entry: dict = {"path": relative, "runs": count, "translated": count - skipped,
                           "skippedRuns": skipped, "seconds": round(elapsed, 2),
                           "translationCache": "hit" if cache_hit else "miss"}
            if delta is not None:
                entry["translatorUsage"] = delta
            self.sections.append(entry)

    @staticmethod
    def _normalize_rel(value: str) -> str:
        return str(value).replace("\\", "/").strip("/")

    def _skip_preamble_runs(self, path: Path, relative: str, translated: list[str]) -> list[str]:
        """Never insert ``\\zh`` before ``\\begin{document}`` or inside a caption.

        The skill's run detector counts a long title line as prose; inserting a
        paragraph macro there would break the preamble. A long caption is prose to
        the same detector, and inserting ``\\zh`` inside ``\\caption{...}`` would
        corrupt the caption and trip the caption guard. Runs are identified by the
        dump's ``### [n] Ls-e`` markers, which are line numbers of this file.
        """
        dump = self.work / Path(relative).parent / f"{Path(relative).stem}.dump.txt"
        if not dump.is_file():
            return translated
        spans = [tuple(map(int, match.groups())) for match in
                 re.finditer(r"^### \[\d+\] L(\d+)-(\d+)", dump.read_text(encoding="utf-8"), re.MULTILINE)]
        if len(spans) != len(translated):
            return translated
        source = path.read_bytes().decode("utf-8", errors="replace")
        lines = source.splitlines()
        begin = next((index + 1 for index, line in enumerate(lines) if "\\begin{document}" in line), 0)
        caption_spans = self.caption_ranges.get(relative, [])
        guarded = list(translated)
        for index, (first, last) in enumerate(spans):
            if begin and last < begin:
                guarded[index] = "-"
                continue
            if any(first <= end and last >= start for start, end in caption_spans):
                guarded[index] = "-"
        return guarded

    def _translator_usage(self) -> dict | None:
        parts: list[dict] = []
        for candidate in (self.translator, self.spec.caption_translator):
            getter = getattr(candidate, "usage", None)
            if not callable(getter):
                continue
            try:
                value = dict(getter())
            except Exception:
                continue
            parts.append(value)
        if not parts:
            return None
        if len(parts) == 1:
            return parts[0]
        merged: dict = {}
        for key in ("calls", "promptTokens", "completionTokens", "totalTokens",
                    "seconds", "joinedBlocks"):
            if any(key in part for part in parts):
                total = sum(float(part.get(key) or 0) for part in parts)
                merged[key] = round(total, 2) if key == "seconds" else int(total)
        return merged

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
        if self.spec.captions:
            if len(self.spec.captions) != len(scan.matches):
                raise BuildFailure("CAPTION_INCOMPLETE", "translating_captions",
                                   "every detected caption needs one explicit row")
            self._run_caption_script(list(self.spec.captions), self.build)
        elif scan.matches and self.spec.caption_translator:
            self._apply_automatic_captions(scan)

    def _run_caption_script(self, rows: list[tuple[str, str, str]], root: Path) -> None:
        for relative, fragment, chinese in rows:
            if (not fragment.strip() or chinese.strip() in {"", "-", "SKIP", "[skip]"}
                or any(set(value).intersection("\r\n\t") for value in (relative, fragment, chinese))):
                raise BuildFailure("CAPTION_INCOMPLETE", "translating_captions",
                                   f"invalid caption row for {relative}")
        tsv = self.work / "captions.tsv"
        tsv.parent.mkdir(parents=True, exist_ok=True)
        tsv.write_text("\n".join("\t".join(row) for row in rows) + "\n", encoding="utf-8")
        process = self._run([sys.executable, "-B", str(self.skill_root / "scripts/add_captions.py"),
                             str(tsv), "--root", str(root)], root, "captions")
        match = re.search(r"(?m)^插入\s+(\d+)/(\d+)\b", process.stdout)
        if process.returncode or not match or tuple(map(int, match.groups())) != (len(rows), len(rows)):
            raise BuildFailure("CAPTION_INCOMPLETE", "translating_captions",
                               f"caption insertion mismatch for {len(rows)} row(s): {process.stdout[-1500:]}")
        self.caption_rows = rows
        self.caption_inserted = len(rows)

    def _apply_automatic_captions(self, scan: CaptionScan) -> None:
        current = scan_captions(self.build)
        if caption_signature(scan.matches) != caption_signature(current.matches):
            raise BuildFailure("CAPTION_INCOMPLETE", "translating_captions",
                               "caption source changed during prose translation")

        grouped: dict[str, list[CaptionMatch]] = {}
        for item in current.matches:
            grouped.setdefault(item.path, []).append(item)
        self.work.mkdir(parents=True, exist_ok=True)
        cache_dir = self.work / "captions"
        cache_dir.mkdir(parents=True, exist_ok=True)
        self.caption_cache = {"hit": 0, "miss": 0}
        with tempfile.TemporaryDirectory(prefix="captions-", dir=self.work) as temp:
            root = Path(temp)
            rows = []
            caption_blocks = {}
            for relative, group in grouped.items():
                key = hashlib.sha256("\n".join(item.text for item in group).encode("utf-8")).hexdigest()
                base = cache_dir / relative
                zh_file = base.with_suffix(".zh.txt")
                stamp = base.with_suffix(".sha256")
                lines = None
                hit = False
                if (self.spec.translation_cache and stamp.is_file() and zh_file.is_file()
                        and stamp.read_text(encoding="utf-8").strip() == key):
                    cached = [line.strip() for line in zh_file.read_text(encoding="utf-8").splitlines() if line.strip()]
                    if len(cached) == len(group):
                        lines, hit = [sanitize_caption(line) for line in cached], True
                if lines is None:
                    try:
                        translations = self.spec.caption_translator([item.text for item in group], relative)
                    except TranslationCancelled as exc:
                        raise BuildCancelled("translating_captions") from exc
                    if len(translations) != len(group) or any(not isinstance(line, str) for line in translations):
                        raise BuildFailure("CAPTION_TRANSLATION_FAILED", "translating_captions",
                                           f"{relative}: expected {len(group)} caption translations")
                    lines = [sanitize_caption(line.strip()) for line in translations]
                    zh_file.parent.mkdir(parents=True, exist_ok=True)
                    zh_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
                    stamp.write_text(key + "\n", encoding="utf-8")
                self.caption_cache["hit" if hit else "miss"] += 1
                headings = [f"\\caption{{PaperLoopCaption-{i:08d}-end}}" for i in range(len(group))]
                staged = root / relative
                staged.parent.mkdir(parents=True, exist_ok=True)
                staged.write_text("\n\n".join(headings) + "\n", encoding="utf-8")
                rows.extend((relative, heading, line) for heading, line in zip(headings, lines))
                caption_blocks[relative] = [f"\\zhcap{{{line}}}" for line in lines]

            # The skill uses line matching. Give it one stable line per caption,
            # then project only the verified insertions into the untouched TeX.
            self._run_caption_script(rows, root)
            for relative, group in grouped.items():
                blocks = caption_blocks[relative]
                inserted = [line for line in (root / relative).read_text(encoding="utf-8").splitlines()
                            if line.startswith("\\zhcap{")]
                if inserted != blocks:
                    raise BuildFailure("CAPTION_INCOMPLETE", "translating_captions",
                                       f"{relative}: caption script output did not match translations")
                path = self.build / relative
                source = path.read_bytes().decode("utf-8")
                newline = "\r\n" if "\r\n" in source else "\n"
                for match, block in reversed(list(zip(group, inserted))):
                    source = source[:match.end] + newline + block + source[match.end:]
                path.write_bytes(source.encode("utf-8"))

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
        # ``_pick_sub`` returns "" for a single-file paper rooted at the build
        # directory; that is a real layout, so only None falls back to "sections".
        sub = self._pick_sub()
        if sub is None:
            sub = "sections"
        counts = self._run([sys.executable, "-B", str(self.skill_root / "scripts/verify_counts.py"),
                            str(self.src), str(self.build), sub, Path(main).stem], self.build, "verify:counts")
        english_build = self.build
        if sub == "":
            # The root main.tex is also the file patch_bilingual.py added the
            # generated BILINGUAL PATCH preamble to. English integrity means the
            # paper text, so compare a view with that generated block removed;
            # otherwise the patched preamble is reported as a prose change.
            english_build = self._english_view()
        english = self._run([sys.executable, "-B", str(self.skill_root / "scripts/check_english_intact.py"),
                             str(self.src), str(english_build), sub], self.build, "verify:english")
        return {"counts": counts.returncode == 0, "english": english.returncode == 0,
                "countsOutput": counts.stdout[-2000:], "englishOutput": english.stdout[-2000:]}

    _PATCH_START = "% ===================== BILINGUAL PATCH (Chinese-English) ====================="
    _PATCH_END = "% ============================================================================"

    @classmethod
    def _strip_patch_block(cls, text: str) -> str:
        start = text.find(cls._PATCH_START)
        if start < 0:
            return text
        end = text.find(cls._PATCH_END, start)
        if end < 0:
            return text
        return text[:start] + text[end + len(cls._PATCH_END):]

    def _english_view(self) -> Path:
        view = self.work / "english_view"
        if view.exists():
            shutil.rmtree(view)
        view.mkdir(parents=True)
        for path in sorted(self.build.glob("*.tex")):
            text = path.read_text(encoding="utf-8")
            (view / path.name).write_text(self._strip_patch_block(text), encoding="utf-8")
        return view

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
