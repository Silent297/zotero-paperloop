"""M2-0.5 adapters between JobRunner, the bilingual builder and LibraryWriter.

JobRunner itself is transport agnostic; this module supplies the real pieces it
was designed around:

* the build unit runs ``PaperBilingualBuilder`` once and emits contract-valid
  artifacts whose quality record is the checker output, never a guess;
* the verify handler re-reads those artifacts and refuses to advance when the
  build degraded, so a Job cannot become ``ready`` on a partial translation;
* the writer turns the artifacts into a ``ResultPackage`` and commits it through
  the existing ``LibraryWriter``, then reports the live ``resultItem``.

The builder is atomic (scaffold → translate → captions → compile → both
checkers), so it is invoked in ``translating_sections``. ``confirming_paper`` and
``scaffolding`` only validate inputs; no stage is reported that did not run.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .codex_translator import TranslationError
from .job_runner import Cancelled, PendingWrite, StageFailure, StageHandler, StageOutput, Writer
from .paper_bilingual import (
    BuildCancelled,
    BuildFailure,
    BuildResult,
    BuildSpec,
    CaptionTranslator,
    PaperBilingualBuilder,
    Translator,
)
from .zotero_local import (
    AttachmentSpec,
    ExpectedTarget,
    IntentStore,
    LibraryWriter,
    ResultPackage,
)

PDF_ROLES = ("original_pdf", "bilingual_pdf")


@dataclass(frozen=True)
class PaperMeta:
    """Library metadata for the paper inside one build."""

    title: str
    canonical_id: str
    arxiv_id: str | None = None
    creators: tuple[dict, ...] = ()
    venue: str | None = None
    date: str | None = None
    collections: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    source_version: str | None = None
    source_updated: str | None = None


@dataclass(frozen=True)
class PipelineConfig:
    spec: BuildSpec
    meta: PaperMeta
    translator: Translator
    caption_translator: CaptionTranslator | None = None
    note_path_ref: str | None = None

    @property
    def artifact_root(self) -> Path:
        return (self.spec.out_root / self.spec.name).resolve()


def artifact_id(job_id: str, role: str) -> str:
    return "artifact-" + hashlib.sha256(f"{job_id}:{role}".encode("utf-8")).hexdigest()[:16]


def safe_component(value: str) -> str:
    """A filesystem-safe name component for a paper identifier."""
    return "".join(char if char.isalnum() or char in "-_." else "_" for char in value)


def artifact_dir_name(base: str, candidate_id: str) -> str:
    """Per-paper artifact directory; the runtime build and flush must agree on it."""
    return f"{safe_component(base)}-{safe_component(candidate_id)}"


def intent_path_for(build_root: Path, candidate_id: str) -> Path:
    return Path(build_root) / "_intents" / f"{safe_component(candidate_id)}.json"


def _pdf_artifact(job_id: str, role: str, path: Path, root: Path, *,
                  pages: int | None, quality: dict, status: str = "ready") -> dict:
    data = path.read_bytes()
    return {
        "artifactId": artifact_id(job_id, role),
        "jobId": job_id,
        "role": role,
        "status": status,
        "pathRef": path.relative_to(root).as_posix(),
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "pages": {"original": pages if role == "original_pdf" else None,
                  "bilingual": pages if role == "bilingual_pdf" else None},
        "quality": quality,
        "attachmentId": None,
        "attachmentKey": None,
    }


def artifacts_from_build(job_id: str, result: BuildResult, root: Path, *,
                         source_version: str | None = None,
                         source_updated: str | None = None) -> list[dict]:
    """Two PDF artifacts with the checker evidence used by the ready gate."""
    quality = {
        "status": result.status,
        "counts": bool(result.checks.get("counts")),
        "englishIntact": bool(result.checks.get("english")),
        "pagesSource": result.pages_source,
        "pagesBilingual": result.pages_bilingual,
        "captions": result.captions,
        "sections": result.sections,
        "translatorUsage": result.translator_usage,
        "elapsedSeconds": result.elapsed_seconds,
        "sourceVersion": source_version,
        "sourceUpdated": source_updated,
    }
    status = "ready" if result.status == "built" else "degraded"
    artifacts = []
    if result.source_pdf and result.source_pdf.is_file():
        artifacts.append(_pdf_artifact(job_id, "original_pdf", result.source_pdf, root,
                                       pages=result.pages_source, quality={"pagesSource": result.pages_source}))
    if result.bilingual_pdf and result.bilingual_pdf.is_file():
        artifacts.append(_pdf_artifact(job_id, "bilingual_pdf", result.bilingual_pdf, root,
                                       pages=result.pages_bilingual, quality=quality, status=status))
    return artifacts


def make_build_handler(config: PipelineConfig) -> StageHandler:
    def handle(job: dict, context=None) -> StageOutput:
        cancel_check = context.cancelled if context is not None else None
        try:
            result = PaperBilingualBuilder(config.spec, config.translator,
                                           cancel_check=cancel_check).run()
        except BuildCancelled as exc:
            raise Cancelled(exc.stage) from exc
        except BuildFailure as exc:
            raise StageFailure(exc.code, exc.message,
                               retryable=exc.code not in {"PAPER_MISMATCH", "ENV_DEPENDENCY_MISSING"}) from exc
        except TranslationError as exc:
            # A gateway timeout or bad payload is transient; it must not become a
            # permanent INTERNAL_ERROR that the runner refuses to retry. Budget
            # exhaustion and missing dependencies are not worth retrying.
            retryable = exc.code not in {"BUDGET_EXCEEDED", "ENV_DEPENDENCY_MISSING",
                                         "CONTRACT_MISMATCH"}
            raise StageFailure(exc.code, exc.message, retryable=retryable) from exc
        artifacts = artifacts_from_build(job["jobId"], result, config.artifact_root,
                                         source_version=config.meta.source_version,
                                         source_updated=config.meta.source_updated)
        if len(artifacts) != 2:
            raise StageFailure("VERIFY_COUNTS_FAILED", "build did not produce both PDFs")
        usage = result.translator_usage or {}
        tokens = usage.get("totalTokens")
        reported = ({"tokens": tokens}
                    if isinstance(tokens, (int, float)) and not isinstance(tokens, bool) else None)
        return StageOutput(next_stage="verifying", artifacts=artifacts, usage=reported)
    return handle


def make_verify_handler() -> StageHandler:
    def handle(job: dict) -> StageOutput:
        if job["kind"] != "build_bilingual":
            raise StageFailure("INTERNAL_ERROR", f"unsupported job kind: {job['kind']}", retryable=False)
        roles = {artifact["role"]: artifact for artifact in job["artifacts"]}
        bilingual = roles.get("bilingual_pdf")
        if bilingual is None or roles.get("original_pdf") is None:
            raise StageFailure("VERIFY_COUNTS_FAILED", "both PDFs must be present")
        quality = bilingual.get("quality") or {}
        if bilingual["status"] != "ready" or not quality:
            raise StageFailure("QUALITY_DEGRADED",
                               f"bilingual artifact is {bilingual['status']}; refusing ready")
        if not (quality.get("counts") and quality.get("englishIntact")):
            raise StageFailure("VERIFY_COUNTS_FAILED", "a checker did not pass")
        return StageOutput(next_stage="writing")
    return handle


def make_confirm_handler(config: PipelineConfig) -> StageHandler:
    def handle(job: dict) -> StageOutput:
        spec = config.spec
        if not config.meta.title.strip() or not config.meta.canonical_id.strip():
            raise StageFailure("PAPER_MISMATCH", "paper metadata is incomplete", retryable=False)
        if spec.source_dir is not None and not Path(spec.source_dir).is_dir():
            raise StageFailure("PAPER_MISMATCH", f"source dir is missing: {spec.source_dir}", retryable=False)
        if spec.source_dir is None and not spec.arxiv_id:
            raise StageFailure("PAPER_MISMATCH", "arxiv_id or source_dir is required", retryable=False)
        return StageOutput(next_stage="scaffolding")
    return handle


def make_scaffold_handler(config: PipelineConfig) -> StageHandler:
    def handle(job: dict) -> StageOutput:
        scripts = config.spec.skill_root / "scripts"
        for name in ("patch_bilingual.py", "apply_zh2.py", "add_captions.py",
                     "verify_counts.py", "check_english_intact.py"):
            if not (scripts / name).is_file():
                raise StageFailure("ENV_DEPENDENCY_MISSING", f"missing skill script: {name}",
                                   retryable=False)
        config.artifact_root.mkdir(parents=True, exist_ok=True)
        return StageOutput(next_stage="translating_sections")
    return handle


def stage_handlers(config: PipelineConfig) -> dict[str, StageHandler]:
    return {
        # A freshly selected Job sits in stage "selected"; it is not a build stage,
        # so it only hands over to the first real stage.
        "selected": lambda job: StageOutput(next_stage="confirming_paper"),
        "confirming_paper": make_confirm_handler(config),
        "scaffolding": make_scaffold_handler(config),
        "translating_sections": make_build_handler(config),
        "verifying": make_verify_handler(),
    }


def package_from_job(config: PipelineConfig, job: dict) -> ResultPackage:
    specs: list[AttachmentSpec] = []
    for artifact in job["artifacts"]:
        if artifact["role"] not in PDF_ROLES:
            continue
        pages = (artifact.get("pages") or {}).get(
            "original" if artifact["role"] == "original_pdf" else "bilingual")
        specs.append(AttachmentSpec(role=artifact["role"], path_ref=artifact["pathRef"],
                                    title=f"{config.meta.title} ({artifact['role']})",
                                    expected_pages=pages))
    if {spec.role for spec in specs} != set(PDF_ROLES):
        raise StageFailure("VERIFY_COUNTS_FAILED", "result package needs both PDFs")
    meta = config.meta
    return ResultPackage(
        job_id=job["jobId"], canonical_id=meta.canonical_id, title=meta.title,
        artifact_root=config.artifact_root, creators=meta.creators,
        arxiv_id=meta.arxiv_id, venue=meta.venue, date=meta.date,
        collections=meta.collections, tags=meta.tags, note_path_ref=config.note_path_ref,
        attachments=tuple(specs),
    )


WriterFactory = Callable[[], LibraryWriter]


def make_writer(config: PipelineConfig, client, intent_path: Path, target: ExpectedTarget,
                *, writer_factory: WriterFactory | None = None,
                allow_authorization_prompt: bool = False,
                resolve_item_id: Callable[[str], int | None] | None = None) -> Writer:
    """Commit the package and hand the live LibraryItemRef back to the Job.

    ``allow_authorization_prompt`` must be True for a first write: Zotero only
    issues a local write key after its own dialog is shown. Without it the writer
    has no key and the Job correctly stays ``pending_write``.
    """

    def write(job: dict) -> dict:
        package = package_from_job(config, job)
        writer = writer_factory() if writer_factory else LibraryWriter(
            client, IntentStore(intent_path),
            allow_authorization_prompt=allow_authorization_prompt,
            correlation_id="paperloop-pipeline")
        outcome = writer.flush_pending(job["jobId"], package, target)
        if outcome.status == "pending_write":
            raise PendingWrite(outcome.pending_write_reason or "other",
                               "Zotero write is pending; the Job stays pending_write")
        if outcome.status != "ready":
            error = outcome.error or {}
            raise StageFailure(error.get("code") or "WRITE_FAILED",
                               error.get("message") or f"write finished as {outcome.status}",
                               retryable=bool(error.get("retryable")))
        def item_id(key: str | None, value: int | None) -> int | None:
            if type(value) is int and value > 0:
                return value
            return resolve_item_id(key) if key and resolve_item_id else None

        parent = outcome.parent or {}
        parent_key = parent.get("itemKey")
        parent_id = item_id(parent_key, parent.get("itemId"))
        receipts = {entry.get("role"): entry for entry in outcome.attachments}
        resolved = {}
        for role in PDF_ROLES:
            receipt = receipts.get(role) or {}
            key = receipt.get("attachmentKey")
            resolved[role] = (key, item_id(key, receipt.get("attachmentId")))
        if not parent_key or not parent_id or any(not key or not numeric for key, numeric in resolved.values()):
            raise PendingWrite("other", "Zotero committed the package but local numeric IDs need reconciliation")
        for artifact in job["artifacts"]:
            if artifact["role"] in resolved:
                artifact["attachmentKey"], artifact["attachmentId"] = resolved[artifact["role"]]
        return {
            "serverId": target.server_id, "libraryId": target.library_id,
            "itemId": parent_id, "itemKey": parent_key,
            "itemType": parent.get("itemType"), "title": parent.get("title"),
            "version": parent.get("version"), "exists": True, "deleted": False,
        }
    return write
