"""Recompute runtime-probe checks from existing event logs without new turns."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "integration/runtime-probes/20261211T045724Z"
REPORT = json.loads((SOURCE / "report.json").read_text(encoding="utf-8"))


def load_events(name: str) -> list[dict]:
    path = SOURCE / name / "events.jsonl"
    if not path.exists():
        return []
    events = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            events.append(value)
    return events


def markers(events: list[dict]) -> list[str]:
    found = []
    for event in events:
        item = event.get("item")
        if not isinstance(item, dict):
            continue
        item_type = str(item.get("type") or "")
        if re.search(r"subagent|agent_task|collab|spawn_agent", item_type, re.IGNORECASE):
            found.append(item_type)
    return found


def by_name(name: str) -> dict:
    return next(probe for probe in REPORT["probes"] if probe["name"] == name)


for probe in REPORT["probes"]:
    probe["subagentMarkers"] = markers(load_events(probe["name"]))

p1 = by_name("p1-trigger")
p2 = by_name("p2-resume")
p3 = by_name("p3-workspace-write")
p4 = by_name("p4-subagent-disabled")
p5 = by_name("p5-explicit-skill-path")
p6 = by_name("p6-cancel")
p7 = by_name("p7-resume-after-cancel")

REPORT["checks"] = {
    "trigger": p1["exitCode"] == 0 and "turn.completed" in p1["eventNames"],
    "resume": p2["exitCode"] == 0 and "turn.completed" in p2["eventNames"],
    "workspaceWrite": p3["exitCode"] == 0 and (p3.get("writeFileContent") or "").strip() == "M1_WRITE_OK",
    "subagentDisabled": p4["exitCode"] == 0 and not p4["subagentMarkers"],
    "explicitSkillPath": p5["exitCode"] == 0 and (p5.get("lastMessage") or "").strip() == "paper-bilingual-tex",
    "cancel": p6["timedOut"] and p6["exitCode"] not in (0, None),
    "resumeAfterCancel": p7["exitCode"] == 0 and "turn.completed" in p7["eventNames"],
}
REPORT["status"] = "PASS" if all(REPORT["checks"].values()) else "PARTIAL"
REPORT["recheckNote"] = (
    "Recomputed from existing JSONL. The first report treated any 'agent' substring "
    "(including agent_message) as a subagent marker and required an exact file body "
    "without its trailing newline. No additional model turns were run."
)
REPORT["nonFatalNotes"] = [
    "P1 had two MCP startup error events because codex_apps was unavailable; turn.completed and exit 0 still succeeded.",
    "Serial/concurrent-resume prevention was not probed; adapter should enforce one active turn per thread.",
    "Cancellation is adapter-enforced (taskkill), because codex exec exposes no cancel command.",
]
TARGET = SOURCE / "report.rechecked.json"
TARGET.write_text(json.dumps(REPORT, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
(ROOT / "integration/evidence/runtime-probe-report.json").write_text(
    json.dumps(REPORT, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
)
print(json.dumps({"status": REPORT["status"], "checks": REPORT["checks"], "out": str(TARGET)}, ensure_ascii=False, indent=2))
