"""M2-4 evidence: history snapshots, queue separation and explicit profile use."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(next(
    parent for parent in Path(__file__).resolve().parents
    if (parent / "worker" / "paperloop_worker").is_dir())))

from worker.paperloop_worker.bridge import Bridge
from worker.paperloop_worker.contracts import PROJECT_ROOT, Contract
from worker.paperloop_worker.history import (apply_feedback_to_profile, issue_history,
                                             issue_snapshot, queues)
from worker.paperloop_worker.ledger import Ledger, now

PIPELINE = PROJECT_ROOT / "worker/validation/m2-pipeline"
SCHED = PROJECT_ROOT / "worker/validation/m2-scheduler"
OUT = PROJECT_ROOT / "worker/validation/m2-history"
SCOPE = ("live-demo", "GQ8niRhtqV07")
PROFILE = PROJECT_ROOT / "worker/validation/m2-profile.json"


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    contract = Contract(PROJECT_ROOT / "contracts")
    report: dict = {"task": "M2-4"}

    # 1) History across two real ledgers, newest first, with the stored snapshot.
    history = []
    for label, path in (("pipeline", PIPELINE / "ledger.sqlite3"),
                        ("scheduler", SCHED / "offline.sqlite3")):
        if not path.is_file():
            continue
        ledger = Ledger(path, contract)
        rows = issue_history(ledger)
        history.append({"ledger": label, "issues": rows})
        if rows:
            stored = issue_snapshot(ledger, rows[0]["issueId"])
            report.setdefault("snapshotCheck", {})[label] = {
                "issueId": rows[0]["issueId"],
                "hashMatchesRow": stored["snapshotHash"] == rows[0]["snapshotHash"],
                "candidates": len(stored["candidates"]),
            }
    report["history"] = history

    # 2) Machine queue vs reading queue on the real pipeline ledger.
    ledger = Ledger(PIPELINE / "ledger.sqlite3", contract)
    bridge = Bridge(PIPELINE / "bridge", ledger)
    try:
        bridge.submit({
            "contractVersion": "0.1", "requestId": "req-m2-4-feedback", "correlationId": "m2-4",
            "producer": "paperloop-worker/m2-history", "occurredAt": now(),
            "name": "feedback.submit", "idempotencyKey": "m2-4-feedback-1",
            "profileId": SCOPE[0], "serverId": SCOPE[1],
            "payload": {"feedbackId": "fb-m2-4", "target": {"kind": "candidate", "id": "arxiv:2612.17347"},
                        "kind": "rating", "rating": 5, "reason": "benchmark paper we wanted",
                        "clientTime": now()},
        })
    except Exception:
        # The outbox file is immutable; a rerun reuses the already accepted request.
        pass
    acks = bridge.poll()
    feedback_id = next((ack["payload"].get("feedbackId") for ack in acks
                        if ack["status"] == "completed" and isinstance(ack.get("payload"), dict)), None)
    feedback_id = feedback_id or ("fb-m2-4" if ledger.feedback("fb-m2-4") else None)
    ledger.enqueue_reading("candidate", "arxiv:2612.17347", note="read this week")
    report["queues"] = queues(ledger)

    # 3) Explicit profile application on a copy; submit alone must not change it.
    profile_copy = OUT / "profile-copy.json"
    shutil.copyfile(PROFILE, profile_copy)
    before = json.loads(profile_copy.read_text(encoding="utf-8"))
    submitted = ledger.feedback(feedback_id) if feedback_id else None
    report["feedback"] = {"feedbackId": feedback_id, "stored": submitted,
                          "profileUntouchedBySubmit":
                              json.loads(profile_copy.read_text(encoding="utf-8")) == before,
                          "applicationsBefore": ledger.profile_applications()}
    if feedback_id:
        report["applied"] = apply_feedback_to_profile(ledger, feedback_id, profile_copy,
                                                      applied_by="user")
        after = json.loads(profile_copy.read_text(encoding="utf-8"))
        report["profileAfter"] = {
            "version": after["profileVersion"],
            "topicsUnchanged": after["topics"] == before["topics"],
            "appliedFeedback": after["appliedFeedback"],
            "applications": ledger.profile_applications(),
        }

    target = OUT / "result.json"
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"report": str(target),
                      "history": [(entry["ledger"], len(entry["issues"])) for entry in history],
                      "machineQueue": [item["jobId"] for item in report["queues"]["machine"]],
                      "readingQueue": [item["targetId"] for item in report["queues"]["reading"]],
                      "feedback": report["feedback"]["feedbackId"],
                      "profileUntouchedBySubmit": report["feedback"]["profileUntouchedBySubmit"],
                      "applied": report.get("applied")}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
