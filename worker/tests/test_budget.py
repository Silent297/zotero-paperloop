"""M2-2c tests: retry limits, stage checkpoints and the time budget."""
from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from worker.paperloop_worker.bridge import Bridge
from worker.paperloop_worker.contracts import PROJECT_ROOT, Contract, read_json
from worker.paperloop_worker.job_runner import JobRunner, StageFailure, StageOutput
from worker.paperloop_worker.ledger import Ledger, now

FIXTURES = PROJECT_ROOT / "fixtures"
SCOPE = ("synthetic-profile", "synthetic-zotero-instance")


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ledger = self.enterContext(Ledger(self.root / "ledger.sqlite3",
                                               Contract(PROJECT_ROOT / "contracts")))

    def selected_job(self) -> dict:
        self.ledger.seed_issue(read_json(FIXTURES / "issues/today.json"))
        bridge = Bridge(self.root, self.ledger)
        bridge.submit(read_json(FIXTURES / "commands/select.json"))
        ack, = bridge.poll()
        return self.ledger.get_job(ack["payload"]["jobId"])

    def artifact(self, job: dict) -> dict:
        import copy

        artifact = copy.deepcopy(read_json(FIXTURES / "jobs/ready.json")["artifacts"][1])
        artifact["jobId"] = job["jobId"]
        return artifact

    def test_stage_progress_is_checkpointed_and_cleared_on_ready(self):
        job = self.selected_job()
        handlers = {
            "confirming_paper": lambda _job: StageOutput(next_stage="scaffolding"),
            "scaffolding": lambda _job: StageOutput(next_stage="translating_sections"),
            "translating_sections": lambda _job: StageOutput(
                next_stage="verifying", artifacts=[self.artifact(job)]),
            "verifying": lambda _job: StageOutput(next_stage="writing"),
        }
        runner = JobRunner(self.ledger, handlers,
                           lambda current: {"serverId": SCOPE[1], "libraryId": 0, "itemId": 5,
                                            "itemKey": "ABCD2345", "version": 7,
                                            "exists": True, "deleted": False})
        result = runner.run_next(job_id=job["jobId"])
        self.assertEqual(result["status"], "ready")
        self.assertIsNone(self.ledger.checkpoint(job["jobId"]))

    def test_failure_keeps_a_resume_point_at_the_failing_stage(self):
        job = self.selected_job()
        handlers = {
            "confirming_paper": lambda _job: StageOutput(next_stage="scaffolding"),
            "scaffolding": lambda _job: (_ for _ in ()).throw(
                StageFailure("SOURCE_UNAVAILABLE", "arxiv unreachable")),
        }
        runner = JobRunner(self.ledger, handlers, lambda _job: {})
        self.assertEqual(runner.run_next(job_id=job["jobId"])["status"], "failed")
        checkpoint = self.ledger.checkpoint(job["jobId"])
        self.assertEqual(checkpoint["nextStage"], "scaffolding")
        self.assertEqual(checkpoint["data"]["failedCode"], "SOURCE_UNAVAILABLE")

    def test_retry_resumes_at_the_checkpoint_and_refuses_when_attempts_run_out(self):
        job = self.selected_job()
        handlers = {"confirming_paper": lambda _job: (_ for _ in ()).throw(
            StageFailure("SOURCE_UNAVAILABLE", "arxiv unreachable"))}
        runner = JobRunner(self.ledger, handlers, lambda _job: {})
        runner.run_next(job_id=job["jobId"])
        queued = self.ledger.retry(job["jobId"], max_attempts=2)
        self.assertEqual(queued["status"], "queued")
        self.assertEqual(queued["stage"], "confirming_paper")
        self.assertEqual(queued["attempt"], 1)
        runner.run_next(job_id=job["jobId"])  # attempt 2, fails again
        refused = self.ledger.retry(job["jobId"], max_attempts=2)
        self.assertEqual(refused["status"], "refused")
        self.assertEqual(refused["reason"], "attempts_exhausted")
        self.assertEqual(self.ledger.get_job(job["jobId"])["state"], "failed")

    def test_reclaim_then_claim_resumes_at_the_checkpoint(self):
        job = self.selected_job()
        self.ledger.claim_next_job(job_id=job["jobId"])
        self.ledger.save_checkpoint(job["jobId"], "translating_sections", {"startedAt": now()})
        self.assertEqual(self.ledger.reclaim_expired(at=now()), [job["jobId"]])
        resumed = self.ledger.claim_next_job(job_id=job["jobId"])
        self.assertEqual(resumed["stage"], "translating_sections")
        self.assertEqual(resumed["attempt"], 2)

    def test_time_budget_stops_before_the_next_stage(self):
        job = self.selected_job()
        self.ledger.save_checkpoint(job["jobId"], "confirming_paper",
                                    {"startedAt": "2026-12-12T00:00:00+00:00"})
        runner = JobRunner(self.ledger, {"confirming_paper": lambda _job: StageOutput(
            next_stage="scaffolding")}, lambda _job: {}, max_seconds=1)
        result = runner.run_next(job_id=job["jobId"])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["error"]["code"], "BUDGET_EXCEEDED")
        self.assertIn("time budget exceeded", result["error"]["message"])
        self.assertFalse(result["error"]["retryable"])

    def test_token_budget_caps_cumulative_usage(self):
        job = self.selected_job()
        handlers = {
            "confirming_paper": lambda _job: StageOutput(next_stage="scaffolding",
                                                         usage={"tokens": 6}),
            "scaffolding": lambda _job: StageOutput(next_stage="translating_sections",
                                                    usage={"tokens": 6}),
        }
        result = JobRunner(self.ledger, handlers, lambda _job: {}, max_tokens=10).run_next(
            job_id=job["jobId"])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["error"]["code"], "BUDGET_EXCEEDED")
        self.assertIn("token budget exceeded", result["error"]["message"])
        self.assertEqual(self.ledger.get_job(job["jobId"])["cost"]["tokens"], 12)

    def test_cost_budget_caps_cumulative_usage(self):
        job = self.selected_job()
        handlers = {
            "confirming_paper": lambda _job: StageOutput(next_stage="scaffolding",
                                                         usage={"cost": 0.4, "currency": "USD"}),
            "scaffolding": lambda _job: StageOutput(next_stage="translating_sections",
                                                    usage={"cost": 0.7, "currency": "USD"}),
        }
        result = JobRunner(self.ledger, handlers, lambda _job: {}, max_cost=1.0).run_next(
            job_id=job["jobId"])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["error"]["code"], "BUDGET_EXCEEDED")
        self.assertIn("cost budget exceeded", result["error"]["message"])
        self.assertAlmostEqual(self.ledger.get_job(job["jobId"])["cost"]["cost"], 1.1)
        self.assertEqual(self.ledger.get_job(job["jobId"])["cost"]["currency"], "USD")

    def test_turn_budget_stops_before_the_next_handler(self):
        job = self.selected_job()
        calls: list[str] = []

        def first(_job):
            calls.append("first")
            return StageOutput(next_stage="scaffolding")

        def second(_job):
            calls.append("second")
            return StageOutput(next_stage="translating_sections")

        result = JobRunner(self.ledger, {"confirming_paper": first, "scaffolding": second},
                           lambda _job: {}, max_turns=1).run_next(job_id=job["jobId"])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["error"]["code"], "BUDGET_EXCEEDED")
        self.assertIn("turn budget exceeded", result["error"]["message"])
        self.assertEqual(calls, ["first"])

    def test_cancel_inside_a_long_handler_stops_it_without_waiting_for_the_boundary(self):
        job = self.selected_job()

        def slow(current, context):
            for index in range(10):
                if index == 3:
                    self.ledger.request_cancel(current["jobId"], by="test")
                context.check()
                time.sleep(0.001)
            return StageOutput(next_stage="scaffolding")

        result = JobRunner(self.ledger, {"confirming_paper": slow}, lambda _job: {}).run_next(
            job_id=job["jobId"])
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(self.ledger.get_job(job["jobId"])["state"], "cancelled")
        self.assertFalse(self.ledger.cancel_requested(job["jobId"]))


class CommandTests(CheckpointTests):
    """job.cancel / job.retry must work through the Bridge, not only the ledger."""

    def command(self, name: str, request_id: str, payload: dict) -> dict:
        return {"contractVersion": "0.1", "requestId": request_id, "correlationId": "t",
                "producer": "paperloop-worker/tests", "occurredAt": "2026-12-12T00:00:00Z",
                "name": name, "idempotencyKey": f"idem-{request_id}",
                "profileId": SCOPE[0], "serverId": SCOPE[1], "payload": payload}

    def test_retry_command_reports_refusal_without_mutating_the_job(self):
        job = self.selected_job()
        handlers = {"confirming_paper": lambda _job: (_ for _ in ()).throw(
            StageFailure("SOURCE_UNAVAILABLE", "arxiv unreachable"))}
        JobRunner(self.ledger, handlers, lambda _job: {}).run_next(job_id=job["jobId"])
        bridge = Bridge(self.root / "bridge", self.ledger)
        bridge.submit(self.command("job.retry", "req-retry",
                                   {"jobId": job["jobId"], "maxAttempts": 1}))
        ack, = bridge.poll()
        self.assertEqual(ack["status"], "completed")
        self.assertEqual(ack["payload"]["status"], "refused")
        self.assertEqual(ack["payload"]["reason"], "attempts_exhausted")
        self.assertEqual(self.ledger.get_job(job["jobId"])["state"], "failed")

    def test_cancel_command_persists_the_intent(self):
        job = self.selected_job()
        bridge = Bridge(self.root / "bridge", self.ledger)
        bridge.submit(self.command("job.cancel", "req-cancel", {"jobId": job["jobId"]}))
        ack, = bridge.poll()
        self.assertEqual(ack["payload"], {"jobId": job["jobId"], "cancelRequested": True})
        self.assertTrue(self.ledger.cancel_requested(job["jobId"]))


if __name__ == "__main__":
    unittest.main()
