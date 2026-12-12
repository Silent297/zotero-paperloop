"""M2-2c evidence: checkpoint resume, bounded retries and a time budget.

Offline by design: stages are injected, so this proves the recovery state machine
(what is persisted, what a retry resumes, what a budget refusal looks like) and
does not claim anything about arXiv, TeX or Zotero.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(next(
    parent for parent in Path(__file__).resolve().parents
    if (parent / "worker" / "paperloop_worker").is_dir())))

from worker.paperloop_worker.bridge import Bridge
from worker.paperloop_worker.contracts import PROJECT_ROOT, Contract, read_json
from worker.paperloop_worker.job_runner import JobRunner, StageFailure, StageOutput
from worker.paperloop_worker.ledger import Ledger, now

OUT = PROJECT_ROOT / "worker/validation/m2-recovery"
FIXTURES = PROJECT_ROOT / "fixtures"
SCOPE = ("synthetic-profile", "synthetic-zotero-instance")


def selected_job(ledger: Ledger, root: Path) -> dict:
    ledger.seed_issue(read_json(FIXTURES / "issues/today.json"))
    bridge = Bridge(root, ledger)
    bridge.submit(read_json(FIXTURES / "commands/select.json"))
    ack, = bridge.poll()
    return ledger.get_job(ack["payload"]["jobId"])


def seed_queued(ledger: Ledger, job_id: str) -> dict:
    ledger.seed_job({
        "jobId": job_id, "candidateId": "arxiv:2612.99999", "issueId": "issue-recovery",
        "kind": "build_bilingual", "state": "queued", "stage": "selected", "attempt": 0,
        "idempotencyKey": f"idem-{job_id}", "progress": None, "error": None,
        "pendingWriteReason": None, "artifacts": [], "resultItem": None, "cost": None,
        "createdAt": now(), "updatedAt": now(),
    }, SCOPE)
    return ledger.get_job(job_id)


def artifact(job: dict) -> dict:
    item = copy.deepcopy(read_json(FIXTURES / "jobs/ready.json")["artifacts"][1])
    item["jobId"] = job["jobId"]
    return item


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "ledger.sqlite3").unlink(missing_ok=True)
    ledger = Ledger(OUT / "ledger.sqlite3", Contract(PROJECT_ROOT / "contracts"))
    job = selected_job(ledger, OUT / "bridge")
    report: dict = {"task": "M2-2c", "jobId": job["jobId"]}

    attempts = {"scaffolding": 0}

    def scaffolding(current: dict) -> StageOutput:
        attempts["scaffolding"] += 1
        if attempts["scaffolding"] == 1:
            raise StageFailure("SOURCE_UNAVAILABLE", "simulated arXiv outage")
        return StageOutput(next_stage="translating_sections")

    handlers = {
        "confirming_paper": lambda _job: StageOutput(next_stage="scaffolding"),
        "scaffolding": scaffolding,
        "translating_sections": lambda _job: StageOutput(next_stage="verifying",
                                                         artifacts=[artifact(job)]),
        "verifying": lambda _job: StageOutput(next_stage="writing"),
    }
    writer = lambda current: {"serverId": SCOPE[1], "libraryId": 0, "itemId": 5,
                              "itemKey": "ABCD2345", "version": 7, "exists": True, "deleted": False}
    runner = JobRunner(ledger, handlers, writer, correlation_id="m2-recovery")

    first = runner.run_next(job_id=job["jobId"])
    report["firstRun"] = {"status": first["status"], "error": first.get("error", {}).get("code")}
    report["checkpointAfterFailure"] = ledger.checkpoint(job["jobId"])
    report["artifactCountAfterFailure"] = len(ledger.get_job(job["jobId"])["artifacts"])

    retry = ledger.retry(job["jobId"], max_attempts=2)
    report["retry"] = retry
    second = runner.run_next(job_id=job["jobId"])
    final = ledger.get_job(job["jobId"])
    report["secondRun"] = {"status": second["status"], "state": final["state"],
                           "stage": final["stage"], "attempt": final["attempt"],
                           "resultItem": final["resultItem"]}
    report["checkpointAfterReady"] = ledger.checkpoint(job["jobId"])
    report["scaffoldingCalls"] = attempts["scaffolding"]

    # Bounded retries: fail twice, then refuse the third attempt.
    other = seed_queued(ledger, "job-retry-limit-1")
    failing = {"confirming_paper": lambda _job: (_ for _ in ()).throw(
        StageFailure("SOURCE_UNAVAILABLE", "always down"))}
    fail_runner = JobRunner(ledger, failing, lambda _job: {})
    for _ in range(2):
        fail_runner.run_next(job_id=other["jobId"])
        ledger.retry(other["jobId"], max_attempts=2)
    report["retryLimit"] = ledger.retry(other["jobId"], max_attempts=2)
    report["retryLimitJobState"] = ledger.get_job(other["jobId"])["state"]

    # Time budget: a checkpoint that started long ago must stop the loop.
    budget_job = seed_queued(ledger, "job-budget-1")
    ledger.save_checkpoint(budget_job["jobId"], "confirming_paper",
                           {"startedAt": "2026-12-12T00:00:00+00:00"})
    budget_runner = JobRunner(ledger, {"confirming_paper": lambda _job: StageOutput(
        next_stage="scaffolding")}, lambda _job: {}, max_seconds=1)
    stopped = budget_runner.run_next(job_id=budget_job["jobId"])
    report["budget"] = {"status": stopped["status"],
                        "message": (stopped.get("error") or {}).get("message"),
                        "retryable": (stopped.get("error") or {}).get("retryable")}

    target = OUT / "result.json"
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"report": str(target), "first": report["firstRun"],
                      "checkpoint": report["checkpointAfterFailure"],
                      "retry": report["retry"], "second": report["secondRun"],
                      "checks": [report["checkpointAfterReady"], report["scaffoldingCalls"]],
                      "retryLimit": report["retryLimit"], "budget": report["budget"]},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
