"""Unit tests for the M2-0.5 pipeline adapters.

The build-handler test uses the real mini fixture and real pdflatex; everything
else runs without Zotero, which is why the writer test injects an outcome double
instead of a live LibraryWriter.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from worker.paperloop_worker.bridge import Bridge
from worker.paperloop_worker.contracts import PROJECT_ROOT, Contract, read_json
from worker.paperloop_worker.job_runner import (JobRunner, PendingWrite, StageFailure,
                                                StageOutput)
from worker.paperloop_worker.ledger import Ledger
from worker.paperloop_worker.paper_bilingual import BuildResult, BuildSpec
from worker.paperloop_worker.pipeline import (
    PaperMeta,
    PipelineConfig,
    artifacts_from_build,
    make_build_handler,
    make_verify_handler,
    make_writer,
    package_from_job,
    stage_handlers,
)
from worker.paperloop_worker.zotero_local import ExpectedTarget

SKILL = Path(r"C:\Users\35150\Desktop\Research\.dsh\skills\paper-bilingual-tex")
MINI = Path(__file__).parent / "data/tex_mini"
FIXTURES = PROJECT_ROOT / "fixtures"


def translator(dump: str, relative: str) -> list[str]:
    return ["这是中文译文。"] * dump.count("### [")


def fake_result(root: Path, status: str = "built") -> BuildResult:
    (root / "src").mkdir(parents=True, exist_ok=True)
    (root / "build").mkdir(parents=True, exist_ok=True)
    source = root / "src/main.pdf"
    bilingual = root / "build/main.pdf"
    source.write_bytes(b"%PDF-1.4 source")
    bilingual.write_bytes(b"%PDF-1.4 bilingual")
    return BuildResult(
        status=status, root=root, src=root / "src", build=root / "build",
        source_pdf=source, bilingual_pdf=bilingual, pages_source=21, pages_bilingual=22,
        sections=[{"path": "sections/a.tex", "runs": 7, "translated": 7}],
        checks={"counts": True, "english": True, "countsOutput": "", "englishOutput": ""},
        captions={"required": 13, "insertable": 13, "provided": 13, "inserted": 13,
                  "translated": True, "unsupported": []},
        translator_usage={"calls": 3, "promptTokens": 100, "completionTokens": 200,
                          "totalTokens": 300, "seconds": 12.5},
        elapsed_seconds=42.0,
    )


def job(width: int = 2, status: str = "ready") -> dict:
    root = Path("unused")
    artifacts = [
        {"artifactId": "artifact-a", "jobId": "job-1", "role": "original_pdf", "status": "ready",
         "pathRef": "src/main.pdf", "sha256": "a" * 64, "bytes": 10,
         "pages": {"original": 21, "bilingual": None}, "quality": {"pagesSource": 21},
         "attachmentId": None, "attachmentKey": None},
        {"artifactId": "artifact-b", "jobId": "job-1", "role": "bilingual_pdf", "status": status,
         "pathRef": "build/main.pdf", "sha256": "b" * 64, "bytes": 20,
         "pages": {"original": None, "bilingual": 22},
         "quality": {"status": "built", "counts": True, "englishIntact": True},
         "attachmentId": None, "attachmentKey": None},
    ]
    return {"jobId": "job-1", "kind": "build_bilingual", "state": "running",
            "stage": "verifying", "artifacts": artifacts[:width]}


class ArtifactTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.contract = Contract(PROJECT_ROOT / "contracts")

    def test_artifacts_are_contract_valid_and_carry_checker_quality(self):
        artifacts = artifacts_from_build("job-1", fake_result(self.root), self.root)
        self.assertEqual([item["role"] for item in artifacts], ["original_pdf", "bilingual_pdf"])
        for artifact in artifacts:
            self.contract.validate("Artifact", artifact)
        bilingual = artifacts[1]
        self.assertEqual(bilingual["status"], "ready")
        self.assertTrue(bilingual["quality"]["counts"])
        self.assertTrue(bilingual["quality"]["englishIntact"])
        self.assertEqual(bilingual["pages"]["bilingual"], 22)
        self.assertEqual(bilingual["sha256"], hashlib.sha256(b"%PDF-1.4 bilingual").hexdigest())

    def test_degraded_build_is_recorded_as_degraded_not_ready(self):
        artifacts = artifacts_from_build("job-1", fake_result(self.root, "degraded"), self.root)
        self.assertEqual(artifacts[1]["status"], "degraded")

    def test_verify_refuses_degraded_and_advances_on_both_checkers(self):
        handler = make_verify_handler()
        with self.assertRaises(StageFailure) as caught:
            handler(job(status="degraded"))
        self.assertEqual(caught.exception.code, "QUALITY_DEGRADED")
        output = handler(job())
        self.assertEqual(output.next_stage, "writing")

    def test_verify_refuses_missing_artifact(self):
        with self.assertRaises(StageFailure) as caught:
            make_verify_handler()(job(width=1))
        self.assertEqual(caught.exception.code, "VERIFY_COUNTS_FAILED")


class PackageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = PipelineConfig(
            spec=BuildSpec(name="mini", out_root=self.root, skill_root=SKILL,
                           source_dir=MINI, main_tex="main.tex"),
            meta=PaperMeta(title="A paper", canonical_id="arxiv:2612.17347",
                           arxiv_id="2612.17347", tags=("paperloop",)),
            translator=translator,
        )

    def test_package_has_both_pdfs_with_expected_pages(self):
        package = package_from_job(self.config, job())
        self.assertEqual([spec.role for spec in package.attachments],
                         ["original_pdf", "bilingual_pdf"])
        self.assertEqual([spec.expected_pages for spec in package.attachments], [21, 22])
        self.assertEqual(package.artifact_root, (self.root / "mini").resolve())
        self.assertEqual(package.arxiv_id, "2612.17347")

    def test_package_requires_both_pdfs(self):
        with self.assertRaises(StageFailure) as caught:
            package_from_job(self.config, job(width=1))
        self.assertEqual(caught.exception.code, "VERIFY_COUNTS_FAILED")


class WriterTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = PipelineConfig(
            spec=BuildSpec(name="mini", out_root=self.root, skill_root=SKILL,
                           source_dir=MINI, main_tex="main.tex"),
            meta=PaperMeta(title="A paper", canonical_id="arxiv:2612.17347"),
            translator=translator,
        )
        self.target = ExpectedTarget(server_id="GQ8niRhtqV07")

    def _writer(self, outcome):
        stub = SimpleNamespace(flush_pending=lambda *args: outcome)
        return make_writer(self.config, client=None, intent_path=self.root / "intent.json",
                           target=self.target, writer_factory=lambda: stub)

    def test_real_writer_gets_the_authorization_prompt_flag(self):
        pending = SimpleNamespace(status="pending_write", pending_write_reason="not_authorized",
                                  error=None, parent=None, attachments=[])
        with patch("worker.paperloop_worker.pipeline.LibraryWriter") as factory:
            factory.return_value.flush_pending.return_value = pending
            writer = make_writer(self.config, client=None, intent_path=self.root / "i.json",
                                 target=self.target, allow_authorization_prompt=True)
            with self.assertRaises(PendingWrite):
                writer(job())
        self.assertIs(factory.call_args.kwargs["allow_authorization_prompt"], True)

    def test_ready_outcome_returns_live_item_and_fills_attachment_keys(self):
        outcome = SimpleNamespace(
            status="ready", pending_write_reason=None, error=None,
            parent={"itemId": 41, "itemKey": "ABCD2345", "itemType": "journalArticle",
                    "title": "A paper", "version": 7},
            attachments=[{"role": "original_pdf", "attachmentKey": "ORIG2345", "attachmentId": 42},
                         {"role": "bilingual_pdf", "attachmentKey": "BILI2345", "attachmentId": 43}])
        current = job()
        item = self._writer(outcome)(current)
        self.assertEqual(item["itemKey"], "ABCD2345")
        self.assertTrue(item["exists"])
        self.assertFalse(item["deleted"])
        self.assertEqual(current["artifacts"][1]["attachmentKey"], "BILI2345")
        self.assertEqual(current["artifacts"][0]["attachmentId"], 42)

    def test_pending_outcome_keeps_the_job_pending(self):
        outcome = SimpleNamespace(status="pending_write", pending_write_reason="library_busy",
                                  error=None, parent=None, attachments=[])
        with self.assertRaises(PendingWrite) as caught:
            self._writer(outcome)(job())
        self.assertEqual(caught.exception.reason, "library_busy")

    def test_failed_write_becomes_a_stage_failure(self):
        outcome = SimpleNamespace(status="failed", pending_write_reason=None,
                                  error={"code": "AUTH_REQUIRED", "message": "no write key",
                                         "retryable": True},
                                  parent=None, attachments=[])
        with self.assertRaises(StageFailure) as caught:
            self._writer(outcome)(job())
        self.assertEqual(caught.exception.code, "AUTH_REQUIRED")
        self.assertTrue(caught.exception.retryable)

    def test_unresolvable_numeric_ids_keep_the_job_pending(self):
        outcome = SimpleNamespace(status="ready", pending_write_reason=None, error=None,
                                  parent={"itemId": None, "itemKey": "ABCD2345"},
                                  attachments=[{"role": "original_pdf", "attachmentKey": "ORIG2345",
                                                "attachmentId": None},
                                               {"role": "bilingual_pdf", "attachmentKey": "BILI2345",
                                                "attachmentId": None}])
        with self.assertRaises(PendingWrite) as caught:
            self._writer(outcome)(job())
        self.assertEqual(caught.exception.reason, "other")

    def test_writer_resolves_numeric_ids_from_the_isolated_library(self):
        outcome = SimpleNamespace(
            status="ready", pending_write_reason=None, error=None,
            parent={"itemId": None, "itemKey": "ABCD2345", "itemType": "journalArticle",
                    "title": "A paper", "version": 7},
            attachments=[{"role": "original_pdf", "attachmentKey": "ORIG2345", "attachmentId": None},
                         {"role": "bilingual_pdf", "attachmentKey": "BILI2345", "attachmentId": None}])
        resolved = {"ABCD2345": 5, "ORIG2345": 6, "BILI2345": 7}
        current = job()
        writer = make_writer(self.config, client=None, intent_path=self.root / "i.json",
                             target=self.target, writer_factory=lambda: SimpleNamespace(
                                 flush_pending=lambda *args: outcome),
                             resolve_item_id=resolved.get)
        item = writer(current)
        self.assertEqual((item["itemId"], item["itemKey"]), (5, "ABCD2345"))
        self.assertEqual([a["attachmentId"] for a in current["artifacts"]], [6, 7])


@unittest.skipUnless(SKILL.is_dir() and shutil.which("latexmk") and shutil.which("pdflatex"),
                     "paper-bilingual-tex or TeX toolchain is unavailable")
class BuildHandlerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_real_build_handler_emits_two_verified_artifacts(self):
        config = PipelineConfig(
            spec=BuildSpec(name="mini", out_root=self.root, skill_root=SKILL,
                           source_dir=MINI, main_tex="main.tex"),
            meta=PaperMeta(title="A paper", canonical_id="arxiv:test"),
            translator=translator,
        )
        handlers = stage_handlers(config)
        self.assertEqual(handlers["confirming_paper"]({"jobId": "job-1"}).next_stage, "scaffolding")
        self.assertEqual(handlers["scaffolding"]({"jobId": "job-1"}).next_stage, "translating_sections")
        output = handlers["translating_sections"]({"jobId": "job-1"})
        self.assertEqual(output.next_stage, "verifying")
        self.assertEqual(len(output.artifacts), 2)
        self.assertTrue(all(item["status"] == "ready" for item in output.artifacts))
        Contract(PROJECT_ROOT / "contracts").validate("Artifact", output.artifacts[1])
        self.assertTrue(output.artifacts[1]["quality"]["englishIntact"])

    def test_missing_source_dir_is_reported_before_any_build(self):
        config = PipelineConfig(
            spec=BuildSpec(name="missing", out_root=self.root, skill_root=SKILL,
                           source_dir=self.root / "nope", main_tex="main.tex"),
            meta=PaperMeta(title="A paper", canonical_id="arxiv:test"),
            translator=translator,
        )
        with self.assertRaises(StageFailure) as caught:
            stage_handlers(config)["confirming_paper"]({"jobId": "job-1"})
        self.assertEqual(caught.exception.code, "PAPER_MISMATCH")
        self.assertFalse(caught.exception.retryable)


class DegradedBuildPersistenceTests(unittest.TestCase):
    """A degraded build must fail the Job instead of crashing the runner.

    ``make_verify_handler`` refuses a degraded artifact with ``QUALITY_DEGRADED``.
    Until that code was part of ``ErrorInfo``, persisting the failure raised a
    contract error from inside ``_fail``, so a degraded paper killed the runner
    rather than leaving a retryable-looking failed Job behind.
    """

    def test_quality_degraded_is_part_of_the_error_contract(self):
        Contract(PROJECT_ROOT / "contracts").validate("ErrorInfo", {
            "code": "QUALITY_DEGRADED",
            "message": "bilingual artifact is degraded; refusing ready",
            "retryable": False, "stage": "verifying", "correlationId": "t-degraded"})

    def test_a_degraded_job_fails_with_its_own_code(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        ledger = self.enterContext(Ledger(root / "ledger.sqlite3",
                                         Contract(PROJECT_ROOT / "contracts")))
        ledger.seed_issue(read_json(FIXTURES / "issues/today.json"))
        bridge = Bridge(root, ledger)
        bridge.submit(read_json(FIXTURES / "commands/select.json"))
        ack, = bridge.poll()
        job_id = ack["payload"]["jobId"]

        def degraded(_job):
            raise StageFailure("QUALITY_DEGRADED", "bilingual artifact is degraded",
                               retryable=False)

        def advance(stage: str):
            return lambda _job: StageOutput(next_stage=stage)

        runner = JobRunner(ledger, {"selected": advance("confirming_paper"),
                                    "confirming_paper": advance("scaffolding"),
                                    "scaffolding": advance("translating_sections"),
                                    "translating_sections": advance("verifying"),
                                    "verifying": degraded},
                           lambda _job: {}, correlation_id="t-degraded", max_steps=6)
        result = runner.run_next(job_id=job_id)
        self.assertEqual(result["status"], "failed")
        stored = ledger.get_job(job_id)
        self.assertEqual(stored["state"], "failed")
        self.assertEqual(stored["error"]["code"], "QUALITY_DEGRADED")
        self.assertFalse(stored["error"]["retryable"])


class BudgetPersistenceTests(unittest.TestCase):
    def test_budget_exceeded_is_part_of_the_error_contract(self):
        Contract(PROJECT_ROOT / "contracts").validate("ErrorInfo", {
            "code": "BUDGET_EXCEEDED",
            "message": "translator token budget exceeded",
            "retryable": False, "stage": "translating_sections",
            "correlationId": "t-budget"})

    def test_translation_budget_failure_is_not_retryable(self):
        from worker.paperloop_worker.codex_translator import TranslationError

        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        config = PipelineConfig(
            spec=BuildSpec(name="mini", out_root=root, skill_root=SKILL,
                           source_dir=MINI, main_tex="main.tex"),
            meta=PaperMeta(title="A paper", canonical_id="arxiv:test"),
            translator=translator,
        )
        with patch("worker.paperloop_worker.pipeline.PaperBilingualBuilder") as builder:
            builder.return_value.run.side_effect = TranslationError(
                "BUDGET_EXCEEDED", "translator token budget exceeded")
            with self.assertRaises(StageFailure) as caught:
                make_build_handler(config)({"jobId": "job-1"})
        self.assertEqual(caught.exception.code, "BUDGET_EXCEEDED")
        self.assertFalse(caught.exception.retryable)


if __name__ == "__main__":
    unittest.main()
