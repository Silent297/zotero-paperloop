"""Turn a pipeline JSON into the Worker's build step.

``runtime_flush`` deliberately refuses to translate: it only writes a Job whose
artifacts already exist. That left the daily loop half-wired - ``serve`` could
create issues and flush pending writes, but nothing ever ran a queued Job. This
module supplies the missing half: claim a queued Job, build its bilingual PDFs
from the paper's arXiv id (scaffold + real gateway translation), then hand the
write to the same ``LibraryWriter`` the flush path uses.

Zotero 10 does not return numeric item ids, so the writer is given a resolver
that reads them from the isolated library. If Zotero holds the database lock the
resolver returns ``None`` and the Job simply stays ``pending_write`` for the next
cycle instead of failing.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Callable

from .http_translator import OpenAIChatCaptionTranslator, OpenAIChatTranslator
from .job_runner import JobRunner
from .ledger import Ledger, now
from .paper_bilingual import BuildSpec
from .pipeline import (PaperMeta, PipelineConfig, artifact_dir_name, intent_path_for,
                       make_writer, stage_handlers)
from .zotero_local import ExpectedTarget, LocalApiClient, LoopbackTransport

Build = Callable[[str, tuple[str, str]], dict]


class IsolatedIdResolver:
    """Map Zotero item keys to numeric ids by reading the isolated library.

    The library is served by a running Zotero instance, so a read can collide with
    its write lock. That is not a failure: returning ``None`` keeps the Job in
    ``pending_write`` and the next cycle tries again.
    """

    def __init__(self, db_path: Path, *, timeout: float = 2.0, attempts: int = 3,
                 delay: float = 0.5):
        self.db_path = Path(db_path)
        self.timeout = timeout
        self.attempts = max(1, attempts)
        self.delay = delay

    def __call__(self, key: str) -> int | None:
        for attempt in range(self.attempts):
            try:
                connection = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True,
                                             timeout=self.timeout)
            except sqlite3.OperationalError:
                time.sleep(self.delay)
                continue
            try:
                row = connection.execute(
                    """SELECT i.itemID FROM items i LEFT JOIN deletedItems d USING(itemID)
                       WHERE i.key=? AND d.itemID IS NULL""", (key,)).fetchone()
            except sqlite3.OperationalError:
                row = None
            finally:
                connection.close()
            if row:
                return int(row[0])
            if attempt + 1 < self.attempts:
                time.sleep(self.delay)
        return None


def _safe(value: str) -> str:  # kept for backwards-compatible call sites
    return "".join(char if char.isalnum() or char in "-_." else "_" for char in value)


def load_pipeline_builder(config_path: Path, ledger: Ledger, *,
                          db_path: Path | None = None,
                          bridge_root: Path | None = None,
                          authorization_timeout: float = 240.0,
                          max_tokens: int | None = None,
                          max_seconds: float | None = None,
                          translator=None, caption_translator=None,
                          writer: Callable[[dict], dict] | None = None) -> Build:
    """Build a ``build(jobId, scope)`` callback from a JSON pipeline description."""
    config_path = Path(config_path)
    data = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("pipeline config must be a JSON object")
    build_root = Path(str(data["build_root"]))
    skill_root = Path(str(data["skill_root"]))
    base_name = str(data.get("name", "paperloop"))
    target = ExpectedTarget(server_id=str(data["server_id"]),
                            library_id=int(data.get("library_id", 0)),
                            collection_keys=tuple(data.get("collection_keys", ())))
    profile_id = data.get("profile_id")
    allow_prompt = bool(data.get("allow_authorization_prompt", False))
    timeout_seconds = float(data.get("timeout_seconds", 5400))
    resolver = IsolatedIdResolver(db_path) if db_path is not None else None
    client = LocalApiClient(LoopbackTransport(authorization_timeout=authorization_timeout),
                            base_url="http://127.0.0.1:23119", library_id=target.library_id)

    def build(job_id: str, scope: tuple[str, str]) -> dict:
        if profile_id is not None and scope[0] != profile_id:
            return {"status": "skipped", "reason": "scope_mismatch"}
        if scope[1] != target.server_id:
            return {"status": "skipped", "reason": "scope_mismatch"}
        job = ledger.get_job(job_id)
        if job is None or job.get("state") != "queued":
            return {"status": "skipped", "reason": "not_queued"}
        candidate = ledger.select_candidate(job["candidateId"], job.get("issueId"),
                                            profile_id or "")
        if candidate is None:
            return {"status": "blocked", "reason": "candidate_missing"}
        identifiers = candidate.get("identifiers") or {}
        arxiv_id = identifiers.get("arxivId") or job["candidateId"].split(":")[-1]
        prose = translator
        captions = caption_translator
        if prose is None:
            try:
                prose = OpenAIChatTranslator.from_env()
                captions = OpenAIChatCaptionTranslator.from_env()
            except Exception:  # ENV_DEPENDENCY_MISSING and friends
                return {"status": "blocked", "reason": "translator_missing"}
        name = artifact_dir_name(base_name, job["candidateId"])
        spec = BuildSpec(name=name, out_root=build_root, skill_root=skill_root,
                         arxiv_id=arxiv_id, source_dir=None,
                         main_tex=data.get("main_tex"),
                         extra_prose_files=tuple(data.get("extra_prose_files", ())),
                         caption_translator=captions, translation_cache=True,
                         timeout_seconds=timeout_seconds)
        meta = PaperMeta(
            title=str(candidate.get("title") or arxiv_id)[:300],
            canonical_id=job["candidateId"], arxiv_id=arxiv_id,
            venue=candidate.get("venue") or "arXiv",
            date=candidate.get("publishedAt"),
            tags=tuple(data.get("tags", ())),
            collections=tuple(data.get("collections", ())),
            source_version=identifiers.get("arxivVersion"))
        pipeline = PipelineConfig(spec=spec, meta=meta, translator=prose,
                                  caption_translator=captions,
                                  note_path_ref=data.get("note_path_ref"))
        pipeline.artifact_root.mkdir(parents=True, exist_ok=True)
        note_ref = pipeline.note_path_ref
        if note_ref:
            (pipeline.artifact_root / note_ref).write_text(
                f'<h2>阅读导航</h2><p><a href="https://arxiv.org/abs/{arxiv_id}">'
                f'arXiv {arxiv_id}</a></p>', encoding="utf-8")
        intent_path = intent_path_for(build_root, job["candidateId"])
        commit = writer or make_writer(pipeline, client, intent_path, target,
                                       allow_authorization_prompt=allow_prompt,
                                       resolve_item_id=resolver)
        runner = JobRunner(ledger, stage_handlers(pipeline), commit,
                           correlation_id="paperloop-runtime-build",
                           max_steps=8, max_tokens=max_tokens,
                           max_seconds=max_seconds)
        outcome = runner.run_next(job_id=job_id) or {}
        written = ledger.get_job(job_id) or {}
        if bridge_root is not None and written.get("state") == "pending_write":
            _publish_write_request(Path(bridge_root), written, pipeline)
        return {"status": outcome.get("status"), "reason": outcome.get("reason"),
                "arxivId": arxiv_id}

    return build


def _publish_write_request(bridge_root: Path, job: dict, config: PipelineConfig) -> Path:
    """Hand the plugin everything it needs to write this Job inside Zotero.

    The plugin has no way to know the Worker's artifact directory, and the Job
    contract only carries relative ``pathRef``s, so the request file carries the
    absolute paths. It is removed once the plugin reports the write back.
    """
    attachments = []
    for artifact in job.get("artifacts") or []:
        if artifact.get("role") not in ("original_pdf", "bilingual_pdf"):
            continue
        path = (config.artifact_root / artifact["pathRef"]).resolve()
        attachments.append({"role": artifact["role"], "path": str(path),
                            "title": f"{config.meta.title} ({artifact['role']})",
                            "pages": (artifact.get("pages") or {}).get(
                                "original" if artifact["role"] == "original_pdf" else "bilingual")})
    note = config.note_path_ref
    request = {
        "jobId": job["jobId"], "candidateId": job["candidateId"],
        "title": config.meta.title, "arxivId": config.meta.arxiv_id,
        "venue": config.meta.venue, "date": config.meta.date,
        "creators": list(config.meta.creators or ()),
        "tags": list(config.meta.tags), "collections": list(config.meta.collections),
        "note": {"path": str((config.artifact_root / note).resolve())} if note else None,
        "attachments": attachments,
        "createdAt": now(),
    }
    directory = Path(bridge_root) / "writes"
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{job['jobId']}.json"
    target.write_text(json.dumps(request, ensure_ascii=False, indent=2), encoding="utf-8")
    return target
