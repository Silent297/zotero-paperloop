"""The in-plugin write path: Zotero-side receipts finish a pending_write Job.

`LibraryWriter` needs a local-API key and therefore an authorization dialog. The
plugin runs inside Zotero, so it can create the item and attachments directly and
report their ids back; the Job then becomes ready exactly as after an HTTP write.
These tests pin that receipt handling and the removal of the request file the
plugin consumes.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from worker.paperloop_worker.bridge import Bridge
from worker.paperloop_worker.contracts import PROJECT_ROOT, Contract
from worker.paperloop_worker.ledger import Ledger, now

SCOPE = ("live-demo", "SERVER01")


def pending_job(job_id: str = "job-write-1") -> dict:
    return {
        "jobId": job_id, "candidateId": "arxiv:2612.17336", "issueId": "issue-1",
        "kind": "build_bilingual", "state": "pending_write", "stage": "pending_write",
        "attempt": 1, "idempotencyKey": "idem-write", "progress": None, "error": None,
        "pendingWriteReason": "not_authorized",
        "artifacts": [
            {"artifactId": "artifact-a", "jobId": job_id, "role": "original_pdf",
             "status": "ready", "pathRef": "src/main.pdf", "sha256": "a" * 64,
             "bytes": 10, "pages": {"original": 26, "bilingual": None},
             "quality": {"pagesSource": 26}, "attachmentId": None, "attachmentKey": None},
            {"artifactId": "artifact-b", "jobId": job_id, "role": "bilingual_pdf",
             "status": "ready", "pathRef": "build/main.pdf", "sha256": "b" * 64,
             "bytes": 20, "pages": {"original": None, "bilingual": 34},
             "quality": {"counts": True, "englishIntact": True},
             "attachmentId": None, "attachmentKey": None},
        ],
        "resultItem": None, "cost": None,
        "createdAt": "2026-12-13T00:00:00Z", "updatedAt": "2026-12-13T00:00:00Z",
    }


class CompleteWriteTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ledger = self.enterContext(Ledger(self.root / "ledger.sqlite3",
                                               Contract(PROJECT_ROOT / "contracts")))
        self.ledger.seed_job(pending_job(), SCOPE)

    def test_receipts_make_the_job_ready(self):
        outcome = self.ledger.complete_write(
            "job-write-1", item_key="AAAA2345", item_id=9, version=23,
            title="A paper",
            attachments=[{"role": "original_pdf", "itemKey": "BBBB2345", "itemId": 11},
                         {"role": "bilingual_pdf", "itemKey": "CCCC2345", "itemId": 12}])
        self.assertEqual(outcome["status"], "ready")
        job = self.ledger.get_job("job-write-1")
        self.assertEqual(job["state"], "ready")
        self.assertEqual(job["resultItem"]["itemKey"], "AAAA2345")
        by_role = {entry["role"]: entry for entry in job["artifacts"]}
        self.assertEqual(by_role["bilingual_pdf"]["attachmentId"], 12)
        self.assertEqual(by_role["original_pdf"]["attachmentKey"], "BBBB2345")

    def test_a_missing_role_is_refused(self):
        with self.assertRaises(Exception):
            self.ledger.complete_write(
                "job-write-1", item_key="AAAA2345", item_id=9,
                attachments=[{"role": "original_pdf", "itemKey": "BBBB2345",
                              "itemId": 11}])

    def test_a_job_that_is_not_pending_is_refused(self):
        stored = self.ledger.get_job("job-write-1")
        stored.update(state="failed", stage="writing")
        self.ledger.update_job(stored)
        outcome = self.ledger.complete_write(
            "job-write-1", item_key="AAAA2345", item_id=9,
            attachments=[{"role": "original_pdf", "itemKey": "B", "itemId": 11},
                         {"role": "bilingual_pdf", "itemKey": "C", "itemId": 12}])
        self.assertEqual(outcome["status"], "refused")

    def test_the_bridge_command_finishes_the_job_and_removes_the_request(self):
        bridge_root = self.root / "bridge"
        (bridge_root / "writes").mkdir(parents=True)
        request = bridge_root / "writes" / "job-write-1.json"
        request.write_text("{}", encoding="utf-8")
        bridge = Bridge(bridge_root, self.ledger)
        bridge.submit({
            "contractVersion": "0.1", "requestId": "req-write-1", "correlationId": "t",
            "producer": "paperloop-plugin/tests", "occurredAt": now(),
            "name": "write.complete", "idempotencyKey": "idem-write-1",
            "profileId": SCOPE[0], "serverId": SCOPE[1],
            "payload": {"jobId": "job-write-1",
                        "item": {"itemKey": "AAAA2345", "itemId": 9, "version": 23,
                                 "itemType": "journalArticle", "title": "A paper"},
                        "attachments": [{"role": "original_pdf", "itemKey": "BBBB2345",
                                         "itemId": 11},
                                        {"role": "bilingual_pdf", "itemKey": "CCCC2345",
                                         "itemId": 12}]},
        })
        ack, = bridge.poll()
        self.assertEqual(ack["status"], "completed")
        self.assertEqual(self.ledger.get_job("job-write-1")["state"], "ready")
        self.assertFalse(request.exists())


if __name__ == "__main__":
    unittest.main()
