"""Tests for the runtime build step.

The builder is the piece that turns a queued Job into artifacts, so the tests pin
two things: it refuses work outside its scope or for a Job that is not queued, and
it derives the paper's arXiv id + build directory from the Job's candidate instead
of whatever the pipeline config happens to say. The real build is stubbed out; the
TeX/gateway path is covered by the phase tools and their evidence.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from worker.paperloop_worker.contracts import PROJECT_ROOT, Contract, read_json
from worker.paperloop_worker.ledger import Ledger
from worker.paperloop_worker.pipeline import artifact_dir_name
from worker.paperloop_worker.runtime_build import load_pipeline_builder

SKILL = Path(r"C:\Users\35150\Desktop\Research\.dsh\skills\paper-bilingual-tex")
SCOPE = ("synthetic-profile", "SERVER01")
ISSUE = read_json(PROJECT_ROOT / "fixtures/issues/today.json")
CANDIDATE = ISSUE["candidates"][0]


def fake_translator(dump: str, relative: str) -> list[str]:
    return ["这是中文译文。"] * dump.count("### [")


class RuntimeBuildTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ledger = self.enterContext(Ledger(self.root / "ledger.sqlite3",
                                               Contract(PROJECT_ROOT / "contracts")))
        self.ledger.seed_issue(ISSUE)
        self.config_path = self.root / "pipeline.json"
        self.config_path.write_text(json.dumps({
            "name": "runtime", "build_root": str(self.root / "build"),
            "skill_root": str(SKILL), "main_tex": "main.tex",
            "server_id": SCOPE[1], "profile_id": SCOPE[0],
            "tags": ["paperloop"], "note_path_ref": "reading-navigation.html",
        }), encoding="utf-8")
        self.ledger.seed_job({
            "jobId": "job-build-1", "candidateId": CANDIDATE["candidateId"],
            "issueId": ISSUE["issueId"], "kind": "build_bilingual", "state": "queued",
            "stage": "selected", "attempt": 0, "idempotencyKey": "idem-build",
            "progress": None, "error": None, "pendingWriteReason": None,
            "artifacts": [], "resultItem": None, "cost": None,
            "createdAt": "2026-12-12T00:00:00Z", "updatedAt": "2026-12-12T00:00:00Z",
        }, SCOPE)

    def build(self):
        return load_pipeline_builder(self.config_path, self.ledger,
                                     bridge_root=self.root / "bridge",
                                     translator=fake_translator,
                                     caption_translator=lambda caps, rel: ["标题"] * len(caps))

    def test_scope_mismatch_is_skipped(self):
        outcome = self.build()("job-build-1", ("other-profile", SCOPE[1]))
        self.assertEqual(outcome["status"], "skipped")
        self.assertEqual(outcome["reason"], "scope_mismatch")

    def test_a_job_that_is_not_queued_is_skipped(self):
        stored = self.ledger.get_job("job-build-1")
        stored.update(state="pending_write", stage="pending_write",
                      pendingWriteReason="other")
        self.ledger.update_job(stored)
        outcome = self.build()("job-build-1", SCOPE)
        self.assertEqual(outcome["status"], "skipped")
        self.assertEqual(outcome["reason"], "not_queued")

    def test_the_build_uses_the_candidates_arxiv_id_not_the_config(self):
        def mark_pending(*_args, **_kwargs):
            stored = self.ledger.get_job("job-build-1")
            stored.update(state="pending_write", stage="pending_write",
                          pendingWriteReason="not_authorized",
                          artifacts=[
                              {"artifactId": "a1", "jobId": "job-build-1",
                               "role": "original_pdf", "status": "ready",
                               "pathRef": "src/main.pdf", "sha256": "a" * 64, "bytes": 10,
                               "pages": {"original": 26, "bilingual": None},
                               "quality": {"pagesSource": 26},
                               "attachmentId": None, "attachmentKey": None},
                              {"artifactId": "a2", "jobId": "job-build-1",
                               "role": "bilingual_pdf", "status": "ready",
                               "pathRef": "build/main.pdf", "sha256": "b" * 64, "bytes": 20,
                               "pages": {"original": None, "bilingual": 34},
                               "quality": {"counts": True, "englishIntact": True},
                               "attachmentId": None, "attachmentKey": None},
                          ])
            self.ledger.update_job(stored)
            return {"status": "pending_write"}

        with patch("worker.paperloop_worker.runtime_build.JobRunner") as runner:
            runner.return_value.run_next.side_effect = mark_pending
            outcome = self.build()("job-build-1", SCOPE)
        self.assertEqual(outcome["status"], "pending_write")
        self.assertEqual(outcome["arxivId"], CANDIDATE["identifiers"]["arxivId"])
        note = (self.root / "build" / artifact_dir_name("runtime", CANDIDATE["candidateId"])
                / "reading-navigation.html")
        self.assertTrue(note.is_file())
        runner.return_value.run_next.assert_called_once_with(job_id="job-build-1")
        request = (self.root / "bridge" / "writes" / "job-build-1.json")
        self.assertTrue(request.is_file())
        payload = json.loads(request.read_text(encoding="utf-8"))
        self.assertEqual(payload["jobId"], "job-build-1")
        self.assertEqual({entry["role"] for entry in payload["attachments"]},
                         {"original_pdf", "bilingual_pdf"})


if __name__ == "__main__":
    unittest.main()
