import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from worker.paperloop_worker.bridge import Bridge, atomic_json, read_events
from worker.paperloop_worker.contracts import PROJECT_ROOT, Contract, ContractError, read_json, validate_fixtures
from worker.paperloop_worker.ledger import Ledger

FIXTURES = PROJECT_ROOT / "fixtures"
SCOPE = ("synthetic-profile", "synthetic-zotero-instance")


class WorkerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "ledger.sqlite3"
        self.contract = Contract(PROJECT_ROOT / "contracts")
        self.ledger = self.enterContext(Ledger(self.db, self.contract))
        self.bridge = Bridge(self.root, self.ledger)
        self.command = read_json(FIXTURES / "commands/select.json")

    def seed_issue(self):
        self.ledger.seed_issue(read_json(FIXTURES / "issues/today.json"))

    def feedback(self, name, time, kind, state=None):
        return dict(self.command, requestId=f"req-{name}", idempotencyKey=name, name="feedback.submit",
                    payload={"feedbackId": name, "target": {"kind": "item", "id": "SYNTHETIC"}, "kind": kind,
                             "clientTime": time, "readState": state})

    def test_registered_contract_fixtures(self):
        paths = validate_fixtures(self.contract, FIXTURES)
        self.assertEqual(len(paths), len(read_json(FIXTURES / "manifest.json")["fixtures"]))
        self.assertIn("commands/select.json", paths)
        self.assertIn("acks/select_completed.json", paths)

    def test_atomic_write_exposes_only_complete_old_or_new_json(self):
        target = self.root / "atomic.json"
        atomic_json(target, {"value": "old"})
        real_replace = __import__("os").replace

        def inspect_then_replace(temp, destination):
            self.assertEqual(temp.parent, destination.parent)
            self.assertEqual(temp.suffix, ".tmp")
            self.assertEqual(read_json(temp), {"value": "new"})
            self.assertEqual(read_json(destination), {"value": "old"})
            real_replace(temp, destination)

        with patch("worker.paperloop_worker.bridge.os.replace", side_effect=inspect_then_replace):
            atomic_json(target, {"value": "new"})
        self.assertEqual(read_json(target), {"value": "new"})
        self.assertEqual(list(self.root.glob("*.tmp")), [])
        (self.bridge.outbox / "incomplete.tmp").write_bytes(b'{"requestId":')
        self.assertEqual(self.bridge.poll(), [])

    def test_failed_replace_keeps_previous_value_and_cleans_temp(self):
        target = self.root / "atomic.json"
        atomic_json(target, {"value": 1})
        with patch("worker.paperloop_worker.bridge.os.replace", side_effect=PermissionError("injected")):
            with self.assertRaises(PermissionError):
                atomic_json(target, {"value": 2})
        self.assertEqual(read_json(target), {"value": 1})
        self.assertEqual(list(self.root.glob("*.tmp")), [])

    def test_duplicate_request_replays_first_ack_after_restart(self):
        self.seed_issue()
        path = self.bridge.submit(self.command)
        self.assertEqual(self.bridge.submit(self.command), path)
        first, = self.bridge.poll()
        self.contract.validate("Ack", first)
        self.assertEqual(first["status"], "completed")
        self.assertFalse(first["duplicate"])
        before = read_json(self.bridge.snapshot_path)
        # Even a bad overwrite of the same filename must never dispatch again.
        path.write_bytes(b"{")
        with Ledger(self.db, self.contract) as restarted:
            bridge = Bridge(self.root, restarted)
            replay, = bridge.poll()
            self.assertEqual(replay, {**first, "duplicate": True})
            self.assertEqual(read_json(bridge.ack_dir / path.name), replay)
            self.assertEqual(read_json(bridge.snapshot_path), before)
            self.assertEqual(len(restarted.events_since(0)), 2)
            job, = before["jobs"]
            self.assertEqual(job["jobId"], first["payload"]["jobId"])
            self.assertEqual(job["state"], "queued")

    def test_new_request_same_idempotency_key_reuses_job(self):
        self.seed_issue()
        self.bridge.submit(self.command)
        first, = self.bridge.poll()
        self.bridge.submit(dict(self.command, requestId="req-retry", correlationId="corr-retry"))
        replay, _ = self.bridge.poll()
        self.assertEqual(replay["requestId"], "req-retry")
        self.assertFalse(replay["duplicate"])
        self.assertEqual(replay["payload"], first["payload"])
        self.assertEqual(len(self.ledger.snapshot()["jobs"]), 1)

    def test_incomplete_publication_recovers_from_sqlite(self):
        self.seed_issue()
        path = self.bridge.submit(self.command)
        with patch.object(self.bridge, "publish", side_effect=OSError("simulated interruption")):
            with self.assertRaises(OSError):
                self.bridge.poll()
        self.assertFalse((self.bridge.ack_dir / path.name).exists())
        with Ledger(self.db, self.contract) as restarted:
            bridge = Bridge(self.root, restarted)
            bridge.publish()
            self.assertFalse(read_json(bridge.ack_dir / path.name)["duplicate"])
            self.assertEqual(len(read_json(bridge.snapshot_path)["jobs"]), 1)
            self.assertEqual(len(read_events(self.root, 0, self.contract)), 2)

    def test_events_sort_numerically_and_deduplicate_with_snapshot_cursor(self):
        base = read_json(FIXTURES / "events/job_updated.json")
        for name, seq in (("0-late", 10), ("1-early", 2), ("2-duplicate", 10), ("3-old", 1)):
            atomic_json(self.bridge.events_dir / f"{name}.json", dict(base, seq=seq, eventId=f"evt-{seq}"))
        self.assertEqual([e["seq"] for e in read_events(self.root, 1, self.contract)], [2, 10])
        self.assertEqual(read_events(self.root, 10, self.contract), [])
        atomic_json(self.bridge.events_dir / "4-conflict.json", dict(base, seq=10))
        with self.assertRaisesRegex(ContractError, "reconcile with snapshot"):
            read_events(self.root, 1, self.contract)

    def test_corrupted_and_incompatible_commands_get_rejected_ack(self):
        self.seed_issue()
        (self.bridge.outbox / "bad-data.json").write_bytes(b'{"unterminated":')
        (self.bridge.outbox / "bad-utf8.json").write_bytes(b'\xff')
        (self.bridge.outbox / "duplicated-field.json").write_bytes(b'{"requestId":"a","requestId":"b"}')
        atomic_json(self.bridge.outbox / "version.json", dict(self.command, requestId="version", contractVersion="4.0"))
        atomic_json(self.bridge.outbox / "wrong-name.json", self.command)
        acks = {ack["requestId"]: ack for ack in self.bridge.poll()}
        self.assertEqual(len(acks), 5)
        for request, ack in acks.items():
            self.contract.validate("Ack", ack)
            self.assertEqual(ack["error"]["code"], "CONTRACT_MISMATCH")
            self.assertEqual(ack["status"], "rejected")
            self.assertEqual(read_json(self.bridge.ack_dir / f"{request}.json"), ack)
        self.assertIn("contractVersion", acks["version"]["error"]["message"])
        self.assertEqual(self.ledger.snapshot()["jobs"], [])
        self.assertEqual([e["name"] for e in self.ledger.events_since(0)], ["issue.updated"])

    def test_batch_rejection_rolls_back_all_selected_jobs(self):
        self.seed_issue()
        command = copy.deepcopy(self.command)
        command["payload"]["candidateIds"].append("unknown")
        self.bridge.submit(command)
        ack, = self.bridge.poll()
        self.assertEqual(ack["status"], "rejected")
        self.assertEqual(self.ledger.snapshot()["jobs"], [])
        self.assertEqual(len(self.ledger.events_since(0)), 1)

    def test_pending_write_survives_restart_and_kick(self):
        job = read_json(FIXTURES / "jobs/pending_write.json")
        self.ledger.seed_job(job, SCOPE)
        request = dict(self.command, requestId="req-kick", name="health.kick", payload={})
        self.bridge.submit(request)
        with Ledger(self.db, self.contract) as restarted:
            bridge = Bridge(self.root, restarted)
            first, = bridge.poll()
            second, = bridge.poll()
            # Listing is not flushing: without a flush callback the payload says so.
            self.assertEqual(first["payload"]["pendingJobIds"], [job["jobId"]])
            self.assertEqual(first["payload"]["flushed"], [])
            self.assertEqual(first["payload"]["reason"], "flush_not_configured")
            self.assertEqual(second, {**first, "duplicate": True})
            self.assertEqual(restarted.get_job(job["jobId"]), job)
            self.assertEqual(read_json(bridge.snapshot_path)["jobs"], [job])
            event, = restarted.events_since(0)
            self.assertEqual(event["name"], "write.pending")
            self.assertIsNone(job["artifacts"][0]["attachmentKey"])

    def test_machine_ready_and_reordered_reading_feedback_are_independent(self):
        job = read_json(FIXTURES / "jobs/ready.json")
        self.ledger.seed_job(job, SCOPE)
        self.assertEqual(self.ledger.reading_state("item", "SYNTHETIC", SCOPE), "unread")
        for name, time, kind, state, expected in (
            ("finish", "2026-12-10T10:05:00+08:00", "read_state", "finished", "finished"),
            ("open", "2026-12-10T02:00:00Z", "open_bilingual", None, "finished"),
            ("undo", "2026-12-10T10:06:00+08:00", "read_state", "unread", "unread"),
            ("open-new", "2026-12-10T10:07:00+08:00", "open_original", None, "opened"),
        ):
            self.bridge.submit(self.feedback(name, time, kind, state))
            _, = [ack for ack in self.bridge.poll() if ack["requestId"] == f"req-{name}" and ack["status"] == "completed"]
            self.assertEqual(self.ledger.reading_state("item", "SYNTHETIC", SCOPE), expected)
            self.assertEqual(self.ledger.get_job(job["jobId"]), job)
        with Ledger(self.db, self.contract) as restarted:
            self.assertEqual(restarted.reading_state("item", "SYNTHETIC", SCOPE), "opened")
            self.assertEqual(restarted.reading_state("item", "SYNTHETIC"), "unread")
            self.assertEqual(restarted.db.execute("SELECT COUNT(*) FROM feedback").fetchone()[0], 4)

    def test_schema_migration_rejects_future_ledger(self):
        db = self.root / "future.sqlite3"
        connection = sqlite3.connect(db)
        try:
            connection.execute("PRAGMA user_version = 99")
        finally:
            connection.close()
        with self.assertRaisesRegex(RuntimeError, "Unsupported SQLite ledger version 99"):
            Ledger(db, self.contract)


if __name__ == "__main__":
    unittest.main()
