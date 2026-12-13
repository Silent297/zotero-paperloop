"""Turn an explicit pipeline JSON into a scope-bound flush callback.

A regular Worker must never write a pending Job into a different profile or Zotero
instance than the command's scope. The callback returned here refuses any scope
whose server id (and optional profile id) does not match the configured target,
then delegates to the existing ``JobRunner.resume_write`` + ``LibraryWriter`` path.

Only already-built artifacts are written: the translator intentionally raises, so a
runtime flush can never start an unbudgeted translation.

With ``"artifact_per_candidate": true`` the pipeline directory is derived from the
Job's candidate (the same name the runtime build uses), because a Worker that
builds several papers cannot share one artifact root.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

from .job_runner import JobRunner, StageFailure
from .ledger import Ledger
from .paper_bilingual import BuildSpec
from .pipeline import (PaperMeta, PipelineConfig, artifact_dir_name, intent_path_for,
                       make_writer)
from .zotero_local import ExpectedTarget, LocalApiClient, LoopbackTransport

Flush = Callable[[str, tuple[str, str]], dict]


def _no_translation(_dump: str, _relative: str) -> list[str]:
    raise StageFailure("INTERNAL_ERROR", "runtime flush cannot start a translation",
                       retryable=False)


def _require(data: dict, key: str) -> object:
    if key not in data:
        raise ValueError(f"pipeline config is missing {key!r}")
    return data[key]


def load_pipeline_flush(config_path: Path, ledger: Ledger, *,
                        resolve_ids: Path | None = None,
                        authorization_timeout: float = 240.0) -> Flush:
    """Build a flush(jobId, scope) callback from a JSON pipeline description."""
    config_path = Path(config_path)
    data = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("pipeline config must be a JSON object")

    build_root = Path(str(_require(data, "build_root")))
    skill_root = Path(str(_require(data, "skill_root")))
    base_name = str(_require(data, "name"))
    per_candidate = bool(data.get("artifact_per_candidate", False))
    target = ExpectedTarget(
        server_id=str(_require(data, "server_id")),
        library_id=int(data.get("library_id", 0)),
        collection_keys=tuple(data.get("collection_keys", ())),
    )
    profile_id = data.get("profile_id")
    intent_path = Path(data.get("intent_path") or config_path.with_suffix(".intent.json"))

    resolve = None
    if resolve_ids is not None:
        resolved = json.loads(Path(resolve_ids).read_text(encoding="utf-8"))
        mapping = resolved.get("itemIds", resolved) if isinstance(resolved, dict) else {}
        if isinstance(mapping, dict):
            resolve = mapping.get

    client = LocalApiClient(
        LoopbackTransport(authorization_timeout=authorization_timeout),
        base_url="http://127.0.0.1:23119", library_id=target.library_id)

    def _pipeline(job: dict | None) -> tuple[PipelineConfig, Path]:
        canonical_id = str(_require(data, "canonical_id"))
        title = str(_require(data, "title"))
        intent = intent_path
        name = base_name
        if per_candidate and job is not None:
            canonical_id = job["candidateId"]
            name = artifact_dir_name(base_name, canonical_id)
            intent = intent_path_for(build_root, canonical_id)
            candidate = ledger.select_candidate(canonical_id, job.get("issueId"),
                                                profile_id or "") or {}
            title = str(candidate.get("title") or title)
        spec = BuildSpec(
            name=name,
            out_root=build_root,
            skill_root=skill_root,
            source_dir=Path(str(_require(data, "source_dir"))),
            main_tex=str(data.get("main_tex", "main.tex")),
            extra_prose_files=tuple(data.get("extra_prose_files", ())),
            translation_cache=True,
            timeout_seconds=float(data.get("timeout_seconds", 5400)),
        )
        meta = PaperMeta(
            title=title,
            canonical_id=canonical_id,
            arxiv_id=data.get("arxiv_id"),
            venue=data.get("venue", "arXiv"),
            tags=tuple(data.get("tags", ())),
            collections=tuple(data.get("collections", ())),
            source_version=data.get("source_version"),
            source_updated=data.get("source_updated"),
        )
        return PipelineConfig(spec=spec, meta=meta, translator=_no_translation,
                              note_path_ref=data.get("note_path_ref")), intent

    def flush(job_id: str, scope: tuple[str, str]) -> dict:
        if profile_id is not None and scope[0] != profile_id:
            return {"status": "pending_write", "reason": "scope_mismatch"}
        if scope[1] != target.server_id:
            return {"status": "pending_write", "reason": "scope_mismatch"}
        job = ledger.get_job(job_id)
        if job is None:
            return {"status": "pending_write", "reason": "unknown_job"}
        pipeline, job_intent = _pipeline(job)
        writer = make_writer(
            pipeline, client, job_intent, target,
            allow_authorization_prompt=bool(data.get("allow_authorization_prompt", False)),
            resolve_item_id=resolve)
        runner = JobRunner(ledger, {}, writer, correlation_id="paperloop-runtime",
                           max_steps=2)
        outcome = runner.resume_write(job_id, scope, retry_failed=True) or {}
        return {"status": outcome.get("status"), "reason": outcome.get("reason")}

    return flush
