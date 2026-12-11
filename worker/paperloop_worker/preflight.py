"""Check the tools used by the Windows scaffold before any download."""

import importlib.metadata
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path


def check_environment(skill_root: Path) -> dict:
    report = {"os": platform.platform(), "python": sys.version.split()[0], "tools": {}, "missing": []}
    missing = report["missing"]
    if os.name != "nt":
        missing.append("Windows")
    if sys.version_info < (3, 11):
        missing.append("Python >= 3.11")
    for package in ("jsonschema", "pypdf"):
        try:
            report[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            missing.append(package)
    for name, args in (
        ("python", ["--version"]),
        ("node", ["--version"]),
        ("pdflatex", ["--version"]),
        ("latexmk", ["--version"]),
        ("tar", ["--version"]),
        ("powershell", ["-NoProfile", "-Command", "$PSVersionTable.PSVersion.ToString()"]),
        ("kpsewhich", ["ctex.sty"]),
    ):
        executable = shutil.which(name)
        if not executable:
            missing.append(name)
            continue
        try:
            result = subprocess.run([executable, *args], capture_output=True, timeout=15, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            report["tools"][name] = {"path": executable, "error": str(exc)}
            missing.append(name)
            continue
        report["tools"][name] = {
            "path": executable,
            "exitCode": result.returncode,
            "stdout": result.stdout.decode(errors="replace").strip(),
            "stderr": result.stderr.decode(errors="replace").strip(),
        }
        if result.returncode:
            missing.append(name if name != "kpsewhich" else "ctex.sty (kpsewhich)")
    for relative in ("scripts/scaffold.ps1", "scripts/patch_bilingual.py"):
        if not (skill_root / relative).is_file():
            missing.append(relative)
    report["skillRoot"] = str(skill_root)
    report["status"] = "ENV_DEPENDENCY_MISSING" if missing else "ok"
    return report
