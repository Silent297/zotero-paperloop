"""M2-0.6 gate capture: point the plugin at the real bridge and collect its report.

Run this only after the pipeline job is ``ready``. It stops the isolated Zotero
instance, installs the freshly built XPI, writes the PaperLoop preferences
(real FileBridge root, real reader, one-shot gate probe), restarts the instance
and waits for the probe's JSON report.

The default library is never touched: the launcher keeps using the isolated
profile and data directory.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(next(
    parent for parent in Path(__file__).resolve().parents
    if (parent / "worker" / "paperloop_worker").is_dir())))

from worker.paperloop_worker.contracts import PROJECT_ROOT

INSTANCE = PROJECT_ROOT / "integration/zotero-m1"
PROFILE = INSTANCE / "profile"
XPI = PROJECT_ROOT / "plugin/dist/paperloop-0.0.0.xpi"
RUN = PROJECT_ROOT / "worker/validation/m2-pipeline"
REPORT = RUN / "gate-report.json"
EVIDENCE = PROJECT_ROOT / "integration/evidence/plugin-gate-report.json"


def powershell(script: Path, *args: str) -> str:
    result = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                             "-File", str(script), *args], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=180)
    return (result.stdout or "") + (result.stderr or "")


def main() -> int:
    result = json.loads((RUN / "result.json").read_text(encoding="utf-8"))
    job = result["jobAfter"]
    if job["state"] != "ready":
        print(json.dumps({"error": f"job is {job['state']}, gate capture needs ready"},
                         ensure_ascii=False))
        return 1
    bridge_root = RUN / "bridge"
    prefs = {
        "bridge.root": str(bridge_root),
        "reader.real": True,
        "gate.enabled": True,
        "gate.reportPath": str(REPORT),
        "gate.jobId": job["jobId"],
    }
    config = RUN / "plugin-prefs.json"
    config.write_text(json.dumps(prefs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(powershell(PROJECT_ROOT / "integration/stop_isolated_zotero.ps1", "-Instance", "zotero-m1"))
    time.sleep(5)
    if not XPI.is_file():
        print(json.dumps({"error": f"missing XPI: {XPI}"}, ensure_ascii=False))
        return 1
    extensions = PROFILE / "extensions"
    extensions.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(XPI, extensions / XPI.name)
    subprocess.run([sys.executable, "-B", str(PROJECT_ROOT / "worker/tools/m2_set_plugin_prefs.py"),
                    str(PROFILE), str(config)], check=True)
    if REPORT.exists():
        REPORT.unlink()
    # The launcher blocks for the whole Zotero session, so start it detached and
    # wait for the probe's report instead of waiting for the process.
    subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                      "-File", str(PROJECT_ROOT / "integration/launch_isolated_zotero.ps1"),
                      "-Instance", "zotero-m1"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    deadline = time.time() + 300
    while time.time() < deadline and not REPORT.is_file():
        time.sleep(5)
    if not REPORT.is_file():
        print(json.dumps({"error": "gate report was not written within 300s",
                          "expected": str(REPORT)}, ensure_ascii=False))
        return 2
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    EVIDENCE.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"report": str(EVIDENCE), "jobFound": report.get("jobFound"),
                      "jobState": report.get("jobState"), "bridgeKind": report.get("bridgeKind"),
                      "reads": {role: (data.get("openedKeys") or []) for role, data in
                                (report.get("reads") or {}).items()},
                      "readerTabs": report.get("readerTabs"),
                      "artifacts": report.get("artifacts")}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
