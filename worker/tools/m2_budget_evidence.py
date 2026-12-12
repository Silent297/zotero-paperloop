"""M2 concurrency/budget evidence: lease fencing, hard caps and mid-call cancel.

All scenarios are offline: synthetic handlers, a throwaway ledger, and a builder
cancel check before any file or TeX work. No Zotero, network or TeX run is needed.
"""
from __future__ import annotations

import json
import shutil
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(next(
    parent for parent in Path(__file__).resolve().parents
    if (parent / "worker" / "paperloop_worker").is_dir())))

from worker.paperloop_worker.contracts import PROJECT_ROOT, Contract
from worker.paperloop_worker.job_runner import JobRunner, StageOutput
from worker.paperloop_worker.ledger import LeaseLost, Ledger
from worker.paperloop_worker.paper_bilingual import BuildCancelled, BuildSpec, PaperBilingualBuilder

RUN = PROJECT_ROOT / "worker/validation/m2-budget"
SCOPE = ("budget-evidence", "SERVER-BUDGET")


def stamp(offset: int = 0) -> str:
    return (datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
            + timedelta(seconds=offset)).isoformat(timespec="microseconds")


def job(job_id: str) -> dict:
    return {
        "jobId": job_id, "candidateId": f"arxiv:{job_id}", "issueId": "issue-1",
        "kind": "build_bilingual", "state": "queued", "stage": "selected", "attempt": 0,
        "idempotencyKey": f"idem-{job_id}", "progress": None, "error": None,
        "pendingWriteReason": None, "artifacts": [], "resultItem": None, "cost": None,
        "createdAt": stamp(), "updatedAt": stamp(),
    }


def lease_evidence(ledger: Ledger) -> dict:
    ledger.seed_job(job("job-lease"), SCOPE)
    claimed = ledger.claim_next_job(job_id="job-lease")
    ledger.acquire_lease("job-lease", "worker-a", 60, at=stamp())
    claimed.update(stage="scaffolding", updatedAt=stamp(5))
    ledger.update_job(claimed, lease_owner="worker-a", at=stamp(5))
    stale_update = stale_checkpoint = new_owner_update = False
    try:
        ledger.update_job(claimed, lease_owner="worker-a", at=stamp(90))
    except LeaseLost:
        stale_update = True
    try:
        ledger.save_checkpoint("job-lease", "verifying", lease_owner="worker-a", at=stamp(90))
    except LeaseLost:
        stale_checkpoint = True
    ledger.acquire_lease("job-lease", "worker-b", 60, at=stamp(90))
    try:
        ledger.update_job(claimed, lease_owner="worker-a", at=stamp(95))
    except LeaseLost:
        new_owner_update = True
    return {
        "staleUpdateRefused": stale_update,
        "staleCheckpointRefused": stale_checkpoint,
        "newOwnerTookOver": ledger.lease("job-lease")["owner"] == "worker-b",
        "oldOwnerStillRefusedAfterTakeover": new_owner_update,
    }


def budget_job(ledger: Ledger, job_id: str) -> dict:
    ledger.seed_job(job(job_id), SCOPE)
    return ledger.get_job(job_id)


def budget_evidence(ledger: Ledger) -> dict:
    token_job = budget_job(ledger, "job-token")
    token_result = JobRunner(
        ledger,
        {"confirming_paper": lambda _job: StageOutput(next_stage="scaffolding",
                                                      usage={"tokens": 6}),
         "scaffolding": lambda _job: StageOutput(next_stage="translating_sections",
                                                 usage={"tokens": 6})},
        lambda _job: {}, max_tokens=10).run_next(job_id=token_job["jobId"])

    cost_job = budget_job(ledger, "job-cost")
    cost_result = JobRunner(
        ledger,
        {"confirming_paper": lambda _job: StageOutput(next_stage="scaffolding",
                                                      usage={"cost": 0.4, "currency": "USD"}),
         "scaffolding": lambda _job: StageOutput(next_stage="translating_sections",
                                                 usage={"cost": 0.7, "currency": "USD"})},
        lambda _job: {}, max_cost=1.0).run_next(job_id=cost_job["jobId"])

    turn_job = budget_job(ledger, "job-turn")
    calls: list[str] = []

    def first(_job):
        calls.append("first")
        return StageOutput(next_stage="scaffolding")

    def second(_job):
        calls.append("second")
        return StageOutput(next_stage="translating_sections")

    turn_result = JobRunner(ledger, {"confirming_paper": first, "scaffolding": second},
                            lambda _job: {}, max_turns=1).run_next(job_id=turn_job["jobId"])
    return {
        "tokens": {"status": token_result["status"],
                   "message": token_result.get("error", {}).get("message"),
                   "usage": ledger.get_job(token_job["jobId"])["cost"]},
        "cost": {"status": cost_result["status"],
                 "message": cost_result.get("error", {}).get("message"),
                 "usage": ledger.get_job(cost_job["jobId"])["cost"]},
        "turns": {"status": turn_result["status"],
                  "message": turn_result.get("error", {}).get("message"),
                  "handlersCalled": calls},
    }


def cancel_evidence(ledger: Ledger) -> dict:
    cancel_job = budget_job(ledger, "job-cancel")

    def slow(current, context):
        for index in range(10):
            if index == 3:
                ledger.request_cancel(current["jobId"], by="evidence")
            context.check()
            time.sleep(0.001)
        return StageOutput(next_stage="scaffolding")

    result = JobRunner(ledger, {"confirming_paper": slow}, lambda _job: {}).run_next(
        job_id=cancel_job["jobId"])
    builder_spec = BuildSpec(name="cancelled", out_root=RUN / "cancel-build",
                             skill_root=RUN / "skill", main_tex="main.tex",
                             skip_translation=True)
    builder_cancelled = False
    try:
        PaperBilingualBuilder(builder_spec, None, cancel_check=lambda: True).run()
    except BuildCancelled:
        builder_cancelled = True
    return {"status": result["status"],
            "jobState": ledger.get_job(cancel_job["jobId"])["state"],
            "cancelIntentCleared": not ledger.cancel_requested(cancel_job["jobId"]),
            "builderCancelledBeforeSource": builder_cancelled,
            "builderRootCreated": (RUN / "cancel-build" / "cancelled").exists()}


def main() -> int:
    shutil.rmtree(RUN, ignore_errors=True)
    RUN.mkdir(parents=True, exist_ok=True)
    contract = Contract(PROJECT_ROOT / "contracts")
    ledger = Ledger(RUN / "ledger.sqlite3", contract)
    report = {
        "task": "M2 lease fencing, budgets and mid-call cancellation",
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "leaseFencing": lease_evidence(ledger),
        "budgets": budget_evidence(ledger),
        "cancellation": cancel_evidence(ledger),
        "notes": [
            "Synthetic handlers only; no real translator, TeX, Zotero or network.",
            "Lease timestamps are injected so expiry is deterministic.",
            "The mid-call cancel writes a durable cancel intent and checks it inside the handler; the builder checks before any source work.",
        ],
    }
    ledger.db.close()
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    (RUN / "result.json").write_text(text, encoding="utf-8")
    (PROJECT_ROOT / "integration/evidence/m2-budget-result.json").write_text(text, encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
