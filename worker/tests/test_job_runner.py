"""Stage-loop tests for the M2 JobRunner skeleton.

No arXiv, TeX or Zotero process is touched here; handlers and writer are injected.
The tests pin the transition/error semantics that the real adapters must obey.
"""
from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

from worker.paperloop_worker.bridge import Bridge
from worker.paperloop_worker.contracts import PROJECT_ROOT, Contract, read_json
from worker.paperloop_worker.job_runner import JobRunner, PendingWrite, StageFailure, StageOutput
from worker.paperloop_worker.ledger import Ledger

FIXTURES = PROJECT_ROOT / "fixtures"
SCOPE = ("synthetic-profile", "synthetic-zotero-instance")


class JobRunnerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.contract = Contract(PROJECT_ROOT / "contracts")
        self.ledger = self.enterContext(Ledger(self.root / "ledger.sqlite3", self.contract))

    def selected_job(self) -> dict:
        self.ledger.seed_issue(read_json(FIXTURES / "issues/today.json"))
        bridge = Bridge(self.root, self.ledger)
        bridge.submit(read_json(FIXTURES / "commands/select.json"))
        ack, = bridge.poll()
        return self.ledger.get_job(ack["payload"]["jobId"])

    def test_durable_cancel_intent_stops_the_job_at_the_next_boundary(self):
        job = self.selected_job()
        self.ledger.request_cancel(job["jobId"], by="user")
        runner = JobRunner(self.ledger, {}, lambda _job: {}, correlation_id="t")
        result = runner.run_next(job_id=job["jobId"])
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(self.ledger.get_job(job["jobId"])["error"]["code"], "CANCELLED")
        self.assertFalse(self.ledger.cancel_requested(job["jobId"]))

    def test_lost_lease_stops_the_loop_at_the_next_boundary(self):
        job = self.selected_job()

        def lose(current: dict) -> StageOutput:
            self.ledger.release_lease(current["jobId"])  # simulate another owner taking over
            return StageOutput(next_stage="scaffolding")

        runner = JobRunner(self.ledger, {"confirming_paper": lose}, lambda _job: {},
                           max_steps=3, lease_owner="worker-a", lease_seconds=600)
        result = runner.run_next(job_id=job["jobId"])
        self.assertEqual(result["status"], "lease_lost")
        after = self.ledger.get_job(job["jobId"])
        self.assertEqual(after["state"], "running")
        self.assertEqual(after["stage"], "confirming_paper")
        self.assertIsNone(after["error"])

    def test_lease_is_released_when_the_run_ends(self):
        job = self.selected_job()

        def boom(_job: dict) -> StageOutput:
            raise StageFailure("INTERNAL_ERROR", "handler exploded")

        runner = JobRunner(self.ledger, {"confirming_paper": boom}, lambda _job: {},
                           lease_owner="worker-a", lease_seconds=600)
        self.assertEqual(runner.run_next(job_id=job["jobId"])["status"], "failed")
        self.assertIsNone(self.ledger.lease(job["jobId"]))

    def test_old_owner_cannot_mark_ready_after_its_lease_is_gone(self):
        job = self.selected_job()

        def start_write(_job: dict) -> StageOutput:
            return StageOutput(next_stage="writing")

        def release_then_write(current: dict) -> dict:
            self.ledger.release_lease(current["jobId"])
            return {"serverId": SCOPE[1], "libraryId": 0, "itemId": 5,
                    "itemKey": "ABCD2345", "version": 7, "exists": True, "deleted": False}

        runner = JobRunner(self.ledger, {"confirming_paper": start_write}, release_then_write,
                           lease_owner="worker-a", lease_seconds=600)
        result = runner.run_next(job_id=job["jobId"])
        self.assertEqual(result["status"], "lease_lost")
        after = self.ledger.get_job(job["jobId"])
        self.assertEqual(after["state"], "writing")
        self.assertIsNone(after["resultItem"])

    @staticmethod
    def artifact_for(job: dict) -> dict:
        artifact = copy.deepcopy(read_json(FIXTURES / "jobs/ready.json")["artifacts"][1])
        artifact["jobId"] = job["jobId"]
        return artifact

    def handlers(self, *, fail_at: str | None = None, pending_at: str | None = None) -> dict:
        def step(name: str, nxt: str):
            def handler(job: dict) -> StageOutput:
                if fail_at == name:
                    raise StageFailure("BASELINE_COMPILE_FAILED", "synthetic compile failure", retryable=False)
                if pending_at == name:
                    return StageOutput("pending_write", [self.artifact_for(job)], "zotero_not_running")
                if name == "verifying" and nxt == "writing":
                    return StageOutput(nxt, [self.artifact_for(job)])
                return StageOutput(nxt)
            return handler

        return {
            "confirming_paper": step("confirming_paper", "scaffolding"),
            "scaffolding": step("scaffolding", "translating_sections"),
            "translating_sections": step("translating_sections", "translating_captions"),
            "translating_captions": step("translating_captions", "verifying"),
            "verifying": step("verifying", "writing"),
        }

    def ready_result(self) -> dict:
        return copy.deepcopy(read_json(FIXTURES / "jobs/ready.json")["resultItem"])

    def test_normal_flow_reaches_ready_only_through_writer(self) -> None:
        self.selected_job()
        called = []
        runner = JobRunner(self.ledger, self.handlers(),
                           writer=lambda job: called.append(job["state"]) or self.ready_result())
        result = runner.run_next()
        self.assertEqual(result["status"], "ready")
        self.assertEqual(called, ["writing"])
        job = self.ledger.get_job(result["job"]["jobId"])
        self.assertEqual((job["state"], job["stage"], job["attempt"]), ("ready", "ready", 1))
        self.assertEqual(job["resultItem"]["itemKey"], "ABCDEFGH")
        self.assertEqual(len(job["artifacts"]), 1)

    def test_stage_failure_keeps_the_stage_and_error_code(self) -> None:
        self.selected_job()
        runner = JobRunner(self.ledger, self.handlers(fail_at="scaffolding"),
                           writer=lambda job: self.ready_result())
        result = runner.run_next()
        self.assertEqual(result["status"], "failed")
        job = self.ledger.get_job(result["job"]["jobId"])
        self.assertEqual((job["state"], job["stage"]), ("failed", "scaffolding"))
        self.assertEqual(job["error"]["code"], "BASELINE_COMPILE_FAILED")
        self.assertFalse(job["error"]["retryable"])

    def test_pending_stage_keeps_artifacts_for_flush(self) -> None:
        self.selected_job()
        called = []
        runner = JobRunner(self.ledger, self.handlers(pending_at="verifying"),
                           writer=lambda job: called.append("writer") or self.ready_result())
        result = runner.run_next()
        self.assertEqual(result["status"], "pending_write")
        self.assertEqual(called, [])
        job = self.ledger.get_job(result["job"]["jobId"])
        self.assertEqual((job["state"], job["stage"], job["pendingWriteReason"]),
                         ("pending_write", "pending_write", "zotero_not_running"))
        self.assertEqual(len(job["artifacts"]), 1)

    def test_writer_pending_keeps_the_job_pending(self) -> None:
        self.selected_job()

        def writer(job: dict) -> dict:
            raise PendingWrite("not_authorized")

        runner = JobRunner(self.ledger, self.handlers(), writer=writer)
        result = runner.run_next()
        self.assertEqual(result["status"], "pending_write")
        job = self.ledger.get_job(result["job"]["jobId"])
        self.assertEqual((job["state"], job["pendingWriteReason"]),
                         ("pending_write", "not_authorized"))

    def test_cancel_is_evaluated_at_stage_boundaries(self) -> None:
        self.selected_job()
        called = []
        runner = JobRunner(self.ledger, self.handlers(),
                           writer=lambda job: called.append("writer") or self.ready_result(),
                           cancel_requested=lambda job_id: True)
        result = runner.run_next()
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(called, [])
        job = self.ledger.get_job(result["job"]["jobId"])
        self.assertEqual((job["state"], job["error"]["code"]), ("cancelled", "CANCELLED"))

    def test_idle_without_a_queued_job(self) -> None:
        runner = JobRunner(self.ledger, self.handlers(), writer=lambda job: self.ready_result())
        self.assertEqual(runner.run_next()["status"], "idle")

    def test_unknown_stage_fails_without_leaving_running(self) -> None:
        self.selected_job()
        runner = JobRunner(self.ledger, {}, writer=lambda job: self.ready_result())
        result = runner.run_next()
        self.assertEqual(result["status"], "failed")
        job = self.ledger.get_job(result["job"]["jobId"])
        self.assertEqual((job["state"], job["error"]["code"]), ("failed", "INTERNAL_ERROR"))


if __name__ == "__main__":
    unittest.main()
