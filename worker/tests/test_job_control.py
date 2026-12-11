"""Durable Job control primitives used by the M2 runner.

These tests deliberately stop before TeX or Zotero: they pin the database-level
contract that a runner must rely on (single claim, atomic artifact replacement,
pending/ready validation, restart durability).
"""
from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

from worker.paperloop_worker.bridge import Bridge
from worker.paperloop_worker.contracts import PROJECT_ROOT, Contract, ContractError, read_json
from worker.paperloop_worker.ledger import Ledger

FIXTURES = PROJECT_ROOT / "fixtures"
SCOPE = ("synthetic-profile", "synthetic-zotero-instance")


class JobControlTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "ledger.sqlite3"
        self.contract = Contract(PROJECT_ROOT / "contracts")
        self.ledger = self.enterContext(Ledger(self.db, self.contract))

    def selected_job(self) -> dict:
        self.ledger.seed_issue(read_json(FIXTURES / "issues/today.json"))
        bridge = Bridge(self.root, self.ledger)
        bridge.submit(read_json(FIXTURES / "commands/select.json"))
        ack, = bridge.poll()
        self.assertEqual(ack["status"], "completed")
        job = self.ledger.get_job(ack["payload"]["jobId"])
        self.assertIsNotNone(job)
        return job

    def test_claim_moves_exactly_one_queued_job_and_persists_it(self):
        job = self.selected_job()
        claimed = self.ledger.claim_next_job()
        self.assertIsNotNone(claimed)
        self.assertEqual(claimed["jobId"], job["jobId"])
        self.assertEqual((claimed["state"], claimed["stage"], claimed["attempt"]),
                         ("running", "confirming_paper", 1))
        self.assertIsNone(self.ledger.claim_next_job())

        with Ledger(self.db, self.contract) as restarted:
            self.assertIsNone(restarted.claim_next_job())
            durable = restarted.get_job(job["jobId"])
            self.assertEqual((durable["state"], durable["stage"], durable["attempt"]),
                             ("running", "confirming_paper", 1))

    def test_claim_ignores_non_queued_jobs(self):
        ready = read_json(FIXTURES / "jobs/ready.json")
        self.ledger.seed_job(ready, SCOPE)
        self.assertIsNone(self.ledger.claim_next_job())

    def test_update_persists_pending_write_and_emits_pending_event(self):
        self.selected_job()
        claimed = self.ledger.claim_next_job()
        self.assertIsNotNone(claimed)
        claimed.update(state="pending_write", stage="pending_write",
                       pendingWriteReason="zotero_not_running", updatedAt="2026-12-11T00:00:00+00:00")
        self.ledger.update_job(claimed)
        durable = self.ledger.get_job(claimed["jobId"])
        self.assertEqual((durable["state"], durable["pendingWriteReason"]),
                         ("pending_write", "zotero_not_running"))
        self.assertIn("write.pending", [event["name"] for event in self.ledger.events_since(0)])

    def test_update_replaces_the_whole_artifact_set(self):
        self.selected_job()
        claimed = self.ledger.claim_next_job()
        self.assertIsNotNone(claimed)
        ready_artifact = copy.deepcopy(read_json(FIXTURES / "jobs/ready.json")["artifacts"][0])
        ready_artifact["jobId"] = claimed["jobId"]
        claimed.update(state="running", stage="verifying", artifacts=[ready_artifact])
        self.ledger.update_job(claimed)
        self.assertEqual(len(self.ledger.get_job(claimed["jobId"])["artifacts"]), 1)

        claimed["artifacts"] = []
        self.ledger.update_job(claimed)
        self.assertEqual(self.ledger.get_job(claimed["jobId"])["artifacts"], [])

    def test_ready_transition_without_live_result_is_rejected(self):
        ready = read_json(FIXTURES / "jobs/ready.json")
        self.ledger.seed_job(ready, SCOPE)
        invalid = copy.deepcopy(ready)
        invalid["resultItem"] = None
        with self.assertRaises(ContractError):
            self.ledger.update_job(invalid)
        self.assertIsNotNone(self.ledger.get_job(ready["jobId"]))

    def test_update_unknown_job_is_rejected(self):
        ready = read_json(FIXTURES / "jobs/ready.json")
        with self.assertRaises(RuntimeError):
            self.ledger.update_job(ready)


if __name__ == "__main__":
    unittest.main()
