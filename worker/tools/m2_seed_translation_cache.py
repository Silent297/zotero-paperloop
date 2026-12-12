"""Seed translation-cache sidecars from a verified build.

The M2-0.4b-3 run paid for every translation. Before a later Job reuses them, each
cached dump is proved to be byte-identical to a fresh dump of the same source
file; only then is the sidecar written. A mismatch leaves the section uncached so
the next build re-translates instead of silently serving stale Chinese.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(next(
    parent for parent in Path(__file__).resolve().parents
    if (parent / "worker" / "paperloop_worker").is_dir())))

from worker.paperloop_worker.contracts import PROJECT_ROOT

SKILL = Path(r"C:\Users\35150\Desktop\Research\.dsh\skills\paper-bilingual-tex")
SRC = PROJECT_ROOT / "worker/validation/m2-arxiv-scaffold/arxiv2612/src"
BUILD = PROJECT_ROOT / "worker/validation/m2-arxiv-full/arxiv2612-full"


def main() -> int:
    dumps = sorted((BUILD / "_work").rglob("*.dump.txt"))
    report = []
    for dump in dumps:
        relative = dump.relative_to(BUILD / "_work").with_suffix("").with_suffix(".tex")
        source = SRC / relative
        if not source.is_file():
            report.append({"path": relative.as_posix(), "seeded": False, "reason": "source missing"})
            continue
        with tempfile.TemporaryDirectory() as temp:
            fresh = Path(temp) / "fresh.txt"
            staged = Path(temp) / relative.name
            staged.write_bytes(source.read_bytes())
            if relative.name == "main.tex":
                # The builder dumps the patched copy, so patch a temp copy first;
                # otherwise the bilingual preamble shifts every line number.
                subprocess.run([sys.executable, "-B", str(SKILL / "scripts/patch_bilingual.py"),
                                str(staged)], check=True, capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
            subprocess.run([sys.executable, "-B", str(SKILL / "scripts/apply_zh2.py"),
                            "dump", str(staged), str(fresh)], check=True, capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
            fresh_text = fresh.read_text(encoding="utf-8")
        cached = dump.read_text(encoding="utf-8")
        zh = dump.with_name(dump.name.replace(".dump.txt", ".zh.txt"))
        same = fresh_text == cached and zh.is_file()
        if same:
            digest = hashlib.sha256(cached.encode("utf-8")).hexdigest()
            dump.with_name(dump.name.replace(".dump.txt", ".dump.sha256")).write_text(
                digest + "\n", encoding="utf-8")
        report.append({"path": relative.as_posix(), "seeded": same,
                       "reason": None if same else "dump differs from source or zh missing"})
    summary = {"seeded": sum(item["seeded"] for item in report), "total": len(report),
               "sections": report}
    (BUILD.parent / "cache-seed.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                                                  encoding="utf-8")
    print(json.dumps({"seeded": summary["seeded"], "total": summary["total"],
                      "failed": [item["path"] for item in report if not item["seeded"]]},
                     ensure_ascii=False, indent=2))
    return 0 if summary["seeded"] == summary["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
