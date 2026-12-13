"""M2-2a recovery primitives: leases, crash reclaim and durable cancel intent."""
from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from worker.paperloop_worker.contracts import PROJECT_ROOT, Contract
from worker.paperloop_worker.ledger import LeaseLost, Ledger

SCOPE = ("live-demo", "SERVER01")


def stamp(offset_seconds: int = 0) -> str:
    return (datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
            + timedelta(seconds=offset_seconds)).isoformat(timespec="microseconds")


def job(job_id: str = "job-lease-1") -> dict:
    return {
        "jobId": job_id, "candidateId": "arxiv:2612.17347", "issueId": "issue-1",
        "kind": "build_bilingual", "state": "queued", "stage": "selected", "attempt": 0,
        "idempotencyKey": f"idem-{job_id}", "progress": None, "error": None,
        "pendingWriteReason": None, "artifacts": [], "resultItem": None, "cost": None,
        "createdAt": stamp(), "updatedAt": stamp(),
    }


class LeaseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "ledger.sqlite3"
        self.contract = Contract(PROJECT_ROOT / "contracts")
        self.ledger = self.enterContext(Ledger(self.path, self.contract))
        self.ledger.seed_job(job(), SCOPE)
        self.ledger.claim_next_job(job_id="job-lease-1")

    def test_second_owner_cannot_steal_a_live_lease(self):
        self.assertTrue(self.ledger.acquire_lease("job-lease-1", "worker-a", 60, at=stamp()))
        self.assertFalse(self.ledger.acquire_lease("job-lease-1", "worker-b", 60, at=stamp(30)))
        # The same owner may renew its own lease.
        self.assertTrue(self.ledger.acquire_lease("job-lease-1", "worker-a", 60, at=stamp(30)))

    def test_heartbeat_requires_the_owner_and_an_unexpired_lease(self):
        self.ledger.acquire_lease("job-lease-1", "worker-a", 60, at=stamp())
        self.assertFalse(self.ledger.heartbeat("job-lease-1", "worker-b", 60, at=stamp(10)))
        self.assertTrue(self.ledger.heartbeat("job-lease-1", "worker-a", 60, at=stamp(10)))
        self.assertFalse(self.ledger.heartbeat("job-lease-1", "worker-a", 60, at=stamp(120)))

    def test_expired_owner_cannot_update_the_job_or_its_checkpoint(self):
        self.ledger.acquire_lease("job-lease-1", "worker-a", 60, at=stamp())
        job = self.ledger.get_job("job-lease-1")
        job.update(stage="scaffolding", updatedAt=stamp(5))
        self.ledger.update_job(job, lease_owner="worker-a", at=stamp(5))
        with self.assertRaises(LeaseLost):
            self.ledger.update_job(job, lease_owner="worker-a", at=stamp(90))
        with self.assertRaises(LeaseLost):
            self.ledger.save_checkpoint("job-lease-1", "verifying",
                                        lease_owner="worker-a", at=stamp(90))
        self.assertTrue(self.ledger.acquire_lease("job-lease-1", "worker-b", 60, at=stamp(90)))
        with self.assertRaises(LeaseLost):
            self.ledger.update_job(job, lease_owner="worker-a", at=stamp(95))
        self.ledger.update_job(job, lease_owner="worker-b", at=stamp(95))
        self.ledger.save_checkpoint("job-lease-1", "verifying",
                                    lease_owner="worker-b", at=stamp(95))

    def test_expired_lease_requeues_the_job_and_keeps_the_attempt(self):
        self.ledger.acquire_lease("job-lease-1", "worker-a", 60, at=stamp())
        before = self.ledger.get_job("job-lease-1")
        self.assertEqual(before["attempt"], 1)
        self.assertEqual(self.ledger.reclaim_expired(at=stamp(30)), [])
        reclaimed = self.ledger.reclaim_expired(at=stamp(90))
        self.assertEqual(reclaimed, ["job-lease-1"])
        after = self.ledger.get_job("job-lease-1")
        self.assertEqual(after["state"], "queued")
        self.assertEqual(after["stage"], "confirming_paper")
        self.assertEqual(after["attempt"], 1)
        self.assertIsNone(after["error"])
        event = [entry for entry in self.ledger.events_since(0)
                 if entry["payload"].get("reclaimed")][-1]
        self.assertEqual(event["payload"]["reason"], "lease_expired")
        self.assertEqual(event["payload"]["previousStage"], "confirming_paper")
        self.assertIsNone(self.ledger.lease("job-lease-1"))

    def test_job_without_any_lease_is_treated_as_a_crash(self):
        self.assertEqual(self.ledger.reclaim_expired(at=stamp()), ["job-lease-1"])
        self.assertEqual(self.ledger.get_job("job-lease-1")["state"], "queued")

    def test_a_crash_during_writing_resumes_at_pending_write(self):
        job = self.ledger.get_job("job-lease-1")
        job.update(state="writing", stage="writing", updatedAt=stamp(1))
        self.ledger.update_job(job)
        self.assertEqual(self.ledger.reclaim_expired(at=stamp(2)), ["job-lease-1"])
        after = self.ledger.get_job("job-lease-1")
        self.assertEqual(after["state"], "pending_write")
        self.assertEqual(after["stage"], "pending_write")
        self.assertEqual(after["pendingWriteReason"], "other")

    def test_lease_and_cancel_intent_survive_a_restart(self):
        self.ledger.acquire_lease("job-lease-1", "worker-a", 600, at=stamp())
        self.assertTrue(self.ledger.request_cancel("job-lease-1", by="user", at=stamp()))
        with Ledger(self.path, self.contract) as reopened:
            self.assertEqual(reopened.lease("job-lease-1")["owner"], "worker-a")
            self.assertTrue(reopened.cancel_requested("job-lease-1"))
            reopened.clear_cancel("job-lease-1")
            self.assertFalse(reopened.cancel_requested("job-lease-1"))

    def test_cancel_unknown_job_is_refused(self):
        self.assertFalse(self.ledger.request_cancel("job-missing", by="user"))


class MigrationTests(unittest.TestCase):
    def test_v1_database_is_upgraded_in_place(self):
        import sqlite3

        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / "old.sqlite3"
        from worker.paperloop_worker import ledger as module

        connection = sqlite3.connect(path, isolation_level=None)
        for statement in module._MIGRATION_1:
            connection.execute(statement)
        connection.execute("PRAGMA user_version = 1")
        connection.close()
        with Ledger(path, Contract(PROJECT_ROOT / "contracts")) as upgraded:
            version = upgraded.db.execute("PRAGMA user_version").fetchone()[0]
            self.assertEqual(version, module.SCHEMA_VERSION)
            tables = {row[0] for row in upgraded.db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}
            self.assertIn("leases", tables)
            self.assertIn("cancels", tables)


if __name__ == "__main__":
    unittest.main()
