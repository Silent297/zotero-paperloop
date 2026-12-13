"""M2-4 tests: history snapshots, queue separation, explicit profile application."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from worker.paperloop_worker.bridge import Bridge
from worker.paperloop_worker.contracts import PROJECT_ROOT, Contract, read_json
from worker.paperloop_worker.history import (apply_feedback_to_profile, issue_history,
                                             issue_snapshot, queues)
from worker.paperloop_worker.ledger import Ledger

FIXTURES = PROJECT_ROOT / "fixtures"
SCOPE = ("synthetic-profile", "synthetic-zotero-instance")


class HistoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ledger = self.enterContext(Ledger(self.root / "ledger.sqlite3",
                                               Contract(PROJECT_ROOT / "contracts")))
        self.ledger.seed_issue(read_json(FIXTURES / "issues/today.json"))
        self.ledger.seed_issue(read_json(FIXTURES / "issues/empty.json"))

    def test_history_lists_stored_issues_newest_first(self):
        rows = issue_history(self.ledger)
        self.assertEqual(len(rows), 2)
        self.assertGreaterEqual(rows[0]["localDate"], rows[1]["localDate"])
        self.assertTrue(all({"issueId", "snapshotHash", "candidateCount"} <= set(row)
                            for row in rows))

    def test_history_filters_by_profile_and_date(self):
        rows = issue_history(self.ledger, profile_id="default")
        self.assertTrue(all(row["profileId"] == "default" for row in rows))
        none = issue_history(self.ledger, since="2999-01-01")
        self.assertEqual(none, [])

    def test_snapshot_is_the_stored_issue_not_a_recomputed_one(self):
        stored = read_json(FIXTURES / "issues/today.json")
        self.assertEqual(issue_snapshot(self.ledger, stored["issueId"]), stored)

    def test_queues_keep_jobs_and_reading_separate(self):
        bridge = Bridge(self.root / "bridge", self.ledger)
        bridge.submit(read_json(FIXTURES / "commands/select.json"))
        ack, = bridge.poll()
        self.ledger.enqueue_reading("candidate", "arxiv:2612.17347", note="read tonight")
        state = queues(self.ledger)
        self.assertEqual([item["jobId"] for item in state["machine"]], [ack["payload"]["jobId"]])
        self.assertEqual([item["targetId"] for item in state["reading"]], ["arxiv:2612.17347"])
        self.assertEqual(self.ledger.snapshot()["queues"], state)
        self.ledger.dequeue_reading("candidate", "arxiv:2612.17347")
        self.assertEqual(queues(self.ledger)["reading"], [])
        self.assertEqual(len(queues(self.ledger)["machine"]), 1)

    def test_reading_queue_is_idempotent_and_validates_the_target(self):
        first = self.ledger.enqueue_reading("job", "job-1")
        second = self.ledger.enqueue_reading("job", "job-1")
        self.assertTrue(first["added"])
        self.assertFalse(second["added"])
        self.assertEqual(first["position"], second["position"])
        with self.assertRaises(Exception):
            self.ledger.enqueue_reading("paper", "x")


    def test_bridge_reading_commands_add_and_remove(self):
        bridge = Bridge(self.root / "bridge", self.ledger)

        def command(name: str, request_id: str) -> dict:
            return {"contractVersion": "0.1", "requestId": request_id, "correlationId": "t",
                    "producer": "paperloop-worker/tests", "occurredAt": "2026-12-12T00:00:00Z",
                    "name": name, "idempotencyKey": f"idem-{request_id}",
                    "profileId": SCOPE[0], "serverId": SCOPE[1],
                    "payload": {"kind": "candidate", "target": "arxiv:2612.17347",
                                "note": "read this week"}}

        bridge.submit(command("reading.enqueue", "req-reading-add"))
        added, = bridge.poll()
        self.assertEqual(added["status"], "completed")
        self.assertTrue(added["payload"]["added"])
        self.assertEqual([item["targetId"] for item in self.ledger.reading_queue()],
                         ["arxiv:2612.17347"])
        bridge.submit(command("reading.dequeue", "req-reading-remove"))
        acks = bridge.poll()
        removed = next(ack for ack in acks if ack["requestId"] == "req-reading-remove")
        self.assertEqual(removed["status"], "completed")
        self.assertTrue(removed["payload"]["removed"])
        self.assertEqual(self.ledger.reading_queue(), [])


class ProfileTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ledger = self.enterContext(Ledger(self.root / "ledger.sqlite3",
                                               Contract(PROJECT_ROOT / "contracts")))
        self.profile = self.root / "profile.json"
        self.profile.write_text(json.dumps({
            "profileId": "live-demo", "profileVersion": "profile-v1",
            "topics": ["search"], "methods": [], "applications": [],
            "categories": ["cs.AI"], "minTotal": 40, "minTopic": 15,
        }), encoding="utf-8")
        bridge = Bridge(self.root / "bridge", self.ledger)
        bridge.submit({
            "contractVersion": "0.1", "requestId": "req-feedback", "correlationId": "t",
            "producer": "paperloop-worker/tests", "occurredAt": "2026-12-12T00:00:00Z",
            "name": "feedback.submit", "idempotencyKey": "idem-feedback",
            "profileId": SCOPE[0], "serverId": SCOPE[1],
            "payload": {"feedbackId": "fb-1", "target": {"kind": "candidate", "id": "arxiv:1"},
                        "kind": "rating", "rating": 5, "reason": "very useful",
                        "clientTime": "2026-12-12T00:00:00+00:00"},
        })
        ack, = bridge.poll()
        self.feedback_id = ack["payload"]["feedbackId"]

    def test_submit_alone_never_touches_the_profile(self):
        before = json.loads(self.profile.read_text(encoding="utf-8"))
        stored = self.ledger.feedback(self.feedback_id)
        self.assertFalse(stored["appliedToProfile"])
        self.assertEqual(self.ledger.profile_applications(), [])
        self.assertEqual(json.loads(self.profile.read_text(encoding="utf-8")), before)

    def test_explicit_application_bumps_the_version_without_learning_keywords(self):
        result = apply_feedback_to_profile(self.ledger, self.feedback_id, self.profile,
                                           applied_by="user")
        self.assertFalse(result["keywordsLearned"])
        after = json.loads(self.profile.read_text(encoding="utf-8"))
        self.assertEqual(after["profileVersion"], "profile-v1+fb-1")
        self.assertEqual(after["topics"], ["search"])  # untouched
        self.assertEqual(after["appliedFeedback"][0]["feedbackId"], self.feedback_id)
        self.assertEqual(len(self.ledger.profile_applications()), 1)

    def test_second_application_of_the_same_feedback_is_refused(self):
        apply_feedback_to_profile(self.ledger, self.feedback_id, self.profile, applied_by="user")
        with self.assertRaises(Exception):
            apply_feedback_to_profile(self.ledger, self.feedback_id, self.profile,
                                      applied_by="user")
        self.assertEqual(len(self.ledger.profile_applications()), 1)

    def test_application_requires_an_actor(self):
        with self.assertRaises(Exception):
            apply_feedback_to_profile(self.ledger, self.feedback_id, self.profile, applied_by="")


if __name__ == "__main__":
    unittest.main()
