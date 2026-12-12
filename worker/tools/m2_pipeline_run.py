"""M2-0.5 / M2-0.G end-to-end run against the isolated Zotero instance.

Chain: seeded real DailyIssue -> select.submit through the file Bridge -> queued
Job -> JobRunner (confirming_paper -> scaffolding -> translating_sections ->
verifying -> writing) -> real LibraryWriter -> live resultItem, then a replayed
package plus a readback of the parent's children.

The bilingual build reuses the translations already paid for by the M2-0.4b-3 run
(matching ``_work`` dump hashes) and still runs apply/compile/both checkers.
No credential is printed or stored; the intent file keeps keys and hashes only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(next(
    parent for parent in Path(__file__).resolve().parents
    if (parent / "worker" / "paperloop_worker").is_dir())))

from worker.paperloop_worker.bridge import Bridge
from worker.paperloop_worker.contracts import PROJECT_ROOT, Contract
from worker.paperloop_worker.http_translator import OpenAIChatCaptionTranslator, OpenAIChatTranslator
from worker.paperloop_worker.job_runner import JobRunner, PendingWrite, StageFailure
from worker.paperloop_worker.zotero_smoke import check_isolated_profile
from worker.paperloop_worker.ledger import Ledger, now
from worker.paperloop_worker.paper_bilingual import BuildSpec
from worker.paperloop_worker.pipeline import (
    PaperMeta,
    PipelineConfig,
    artifacts_from_build,
    make_writer,
    package_from_job,
    stage_handlers,
)
from worker.paperloop_worker.zotero_local import (
    ExpectedTarget,
    IntentStore,
    LibraryWriter,
    LocalApiClient,
    LoopbackTransport,
)

SKILL = Path(r"C:\Users\35150\Desktop\Research\.dsh\skills\paper-bilingual-tex")
SCAFFOLD = PROJECT_ROOT / "worker/validation/m2-arxiv-scaffold/arxiv2612/src"
ISSUE_SOURCE = PROJECT_ROOT / "worker/validation/m2-live-profile/snapshots/latest.json"
BUILD_ROOT = PROJECT_ROOT / "worker/validation/m2-arxiv-full"
OUT = PROJECT_ROOT / "worker/validation/m2-pipeline"
EXTRA_PROSE = ("main.tex", "appendix/appendix.tex", "appendix/benchmark_construction.tex",
               "appendix/benchmark_statistics.tex", "appendix/implementation.tex",
               "appendix/llm_usage.tex", "appendix/prompts.tex", "appendix/results.tex")


def select_job(bridge: Bridge, ledger: Ledger, issue: dict, candidate: str,
               profile: str, server: str) -> str:
    idem = f"m2-pipeline-{candidate}"
    profile_id, server_id = profile, server
    bridge.submit({
        "contractVersion": "0.1", "requestId": f"req-{hashlib.sha256(idem.encode()).hexdigest()[:12]}",
        "correlationId": "m2-pipeline", "producer": "paperloop-worker/m2-pipeline",
        "occurredAt": now(), "name": "select.submit", "idempotencyKey": idem,
        "profileId": profile_id, "serverId": server_id,
        "payload": {"candidateIds": [candidate], "issueId": issue["issueId"],
                    "action": "build_bilingual", "options": {}},
    })
    acks = bridge.poll()
    if not acks or acks[0]["status"] != "completed":
        raise SystemExit(f"select.submit was rejected: {acks}")
    job = ledger.find_job((profile_id, server_id), candidate, idem)
    if job is None:
        raise SystemExit("select.submit produced no Job")
    return job["jobId"]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidate-id", default="arxiv:2612.17347")
    parser.add_argument("--profile-id", default="live-demo")
    parser.add_argument("--server-id", choices=["GQ8niRhtqV07"], default="GQ8niRhtqV07")
    parser.add_argument("--resume-write", type=Path, metavar="ISOLATED_IDS_JSON")
    parser.add_argument("--collection-key", action="append", default=[])
    parser.add_argument("--authorization-timeout", type=float, default=240.0)
    parser.add_argument("--execute", action="store_true",
                        help="perform the Zotero write; without it the run stops after verifying")
    args = parser.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    ledger = Ledger(OUT / "ledger.sqlite3", Contract(PROJECT_ROOT / "contracts"))
    bridge = Bridge(OUT / "bridge", ledger)
    issue = json.loads(ISSUE_SOURCE.read_text(encoding="utf-8"))["issues"][0]
    ledger.seed_issue(issue)
    scope = (args.profile_id, args.server_id)
    if args.execute:
        instance = PROJECT_ROOT / "integration/zotero-m1"
        profile = check_isolated_profile(instance / "profile")
        if Path(profile["dataDir"]).resolve() != (instance / "data").resolve():
            parser.error("wrong isolated Zotero data directory")
    ids = None
    if args.resume_write:
        if not args.execute:
            parser.error("--resume-write requires --execute")
        ids = json.loads(args.resume_write.read_text(encoding="utf-8"))
        existing = ledger.find_job(scope, args.candidate_id, f"m2-pipeline-{args.candidate_id}")
        if (not existing or ids["serverId"] != args.server_id or ids["jobId"] != existing["jobId"]):
            parser.error("isolated ID readback does not match the existing job and server")
        job_id = existing["jobId"]
    else:
        job_id = select_job(bridge, ledger, issue, args.candidate_id, *scope)
    before = ledger.get_job(job_id)

    def no_translation(dump: str, relative: str) -> list[str]:
        raise StageFailure("INTERNAL_ERROR", "resume-write cannot start a translation")

    translator = no_translation if ids else OpenAIChatTranslator.from_env()
    captions = None if ids else OpenAIChatCaptionTranslator.from_env()
    candidate = next((entry for entry in issue.get("candidates", [])
                      if entry.get("candidateId") == args.candidate_id), {})
    identifiers = candidate.get("identifiers") or {}
    config = PipelineConfig(
        spec=BuildSpec(name="arxiv2612-full", out_root=BUILD_ROOT, skill_root=SKILL,
                       source_dir=SCAFFOLD, main_tex="main.tex",
                       caption_translator=captions, extra_prose_files=EXTRA_PROSE,
                       translation_cache=True, timeout_seconds=5400),
        meta=PaperMeta(
            title="MI-MMSearch: Multi-Image Vision Centric Benchmark for Multimodal Agentic Search",
            canonical_id=args.candidate_id, arxiv_id="2612.17347", venue="arXiv",
            tags=("paperloop", "m2-gate"), collections=tuple(args.collection_key),
            source_version=identifiers.get("arxivVersion")),
        translator=translator, caption_translator=captions,
        note_path_ref="reading-navigation.html")
    config.artifact_root.mkdir(parents=True, exist_ok=True)
    (config.artifact_root / config.note_path_ref).write_text(
        '<h2>阅读导航</h2><p>本文有原文和中英对照两份 PDF 附件。'
        '对照版保留英文正文，在段落和图表标题后添加中文。</p>'
        '<p><a href="https://arxiv.org/abs/2612.17347">arXiv 2612.17347</a></p>', encoding="utf-8")

    target = ExpectedTarget(server_id=args.server_id, library_id=0,
                            collection_keys=tuple(args.collection_key))
    client = LocalApiClient(LoopbackTransport(authorization_timeout=args.authorization_timeout),
                            base_url="http://127.0.0.1:23119", library_id=0)
    intent_path = OUT / f"intent-{job_id}.json"
    started = time.monotonic()
    evidence: dict = {
        "task": "M2-0.5/M2-0.G", "jobId": job_id, "candidateId": args.candidate_id,
        "issueId": issue["issueId"], "serverId": args.server_id, "execute": bool(args.execute),
        "jobBefore": before, "intentPath": str(intent_path),
        "buildRoot": str(BUILD_ROOT / "arxiv2612-full"),
    }

    if args.execute:
        write_package = make_writer(config, client, intent_path, target, allow_authorization_prompt=True,
                                    resolve_item_id=ids["itemIds"].get if ids else None)

        def writer(job: dict) -> dict:
            stage_handlers(config)["verifying"](job)
            for artifact in job["artifacts"]:
                path = (config.artifact_root / artifact["pathRef"]).resolve(strict=True)
                if (not path.is_relative_to(config.artifact_root) or
                        hashlib.sha256(path.read_bytes()).hexdigest() != artifact["sha256"]):
                    raise StageFailure("PAPER_MISMATCH", "verified PDF changed before write", retryable=False)
            return write_package(job)
    else:
        def writer(job: dict) -> dict:
            raise PendingWrite("other", "local verification only")

    runner = JobRunner(ledger, stage_handlers(config), writer,
                       correlation_id="m2-pipeline", max_steps=8)
    run = (runner.resume_write(job_id, scope, retry_failed=True) if ids
           else runner.run_next(job_id=job_id))
    bridge.publish()
    evidence["runStatus"] = run.get("status")
    evidence["runError"] = run.get("error")

    after = ledger.get_job(job_id)
    evidence["jobAfter"] = after
    evidence["elapsedSeconds"] = round(time.monotonic() - started, 2)
    evidence["proseUsage"] = translator.usage() if not ids else None
    evidence["captionUsage"] = captions.usage() if captions else None
    evidence["resumedWrite"] = ids is not None

    if after and after["state"] == "ready":
        package = package_from_job(config, after)
        evidence["package"] = package.to_dict()
        replay_writer = LibraryWriter(client, IntentStore(intent_path),
                                      allow_authorization_prompt=True,
                                      correlation_id="m2-pipeline-replay")
        replay = replay_writer.flush_pending(job_id, package, target)
        evidence["replay"] = {"status": replay.status,
                              "attachments": replay.attachments,
                              "parent": replay.parent}
        children = client.get_children(after["resultItem"]["itemKey"])
        evidence["readback"] = {
            "parentKey": after["resultItem"]["itemKey"], "children": len(children),
            "childTypes": sorted({(entry.get("data") or {}).get("itemType", "?") for entry in children}),
            "attachmentKeys": sorted((entry.get("data") or {}).get("key", "") for entry in children),
        }

    (OUT / "result.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n",
                                     encoding="utf-8")
    print(json.dumps({
        "job": job_id, "state": (after or {}).get("state"), "stage": (after or {}).get("stage"),
        "artifacts": [(a["role"], a["status"]) for a in (after or {}).get("artifacts", [])],
        "resultItem": (after or {}).get("resultItem"),
        "replay": (evidence.get("replay") or {}).get("status"),
        "readback": evidence.get("readback"),
        "elapsed": evidence["elapsedSeconds"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
