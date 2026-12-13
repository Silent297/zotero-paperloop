"""T0277: build a paper the way a daily tick would - from its arXiv id alone.

Every build so far handed ``BuildSpec.source_dir`` a directory that already
existed, so the production branch inside ``PaperBilingualBuilder._prepare_source``
(``scaffold.ps1``: download the e-print, baseline-compile, patch, clean-compile)
had never run inside a contract Job. This tool drives exactly that branch for a
real candidate of the seeded issue, with no Zotero contact.

``--skip-translation`` proves the acquisition and compile path without spending
gateway tokens; running it again without the flag exercises the full build.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(next(
    parent for parent in Path(__file__).resolve().parents
    if (parent / "worker" / "paperloop_worker").is_dir())))

from worker.paperloop_worker.bridge import Bridge
from worker.paperloop_worker.contracts import PROJECT_ROOT, Contract
from worker.paperloop_worker.http_translator import (
    OpenAIChatCaptionTranslator,
    OpenAIChatTranslator,
)
from worker.paperloop_worker.job_runner import JobRunner, PendingWrite
from worker.paperloop_worker.ledger import Ledger, now
from worker.paperloop_worker.paper_bilingual import BuildSpec
from worker.paperloop_worker.pipeline import (
    PaperMeta,
    PipelineConfig,
    stage_handlers,
)

SKILL = Path(r"C:\Users\35150\Desktop\Research\.dsh\skills\paper-bilingual-tex")
ISSUE_SOURCE = PROJECT_ROOT / "worker/validation/m2-live-profile/snapshots/latest.json"
WORK = PROJECT_ROOT / "worker/validation/m2-new-paper"
PROFILE_ID = "live-demo"
SERVER_ID = "GQ8niRhtqV07"


def dump(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--arxiv-id", default="2612.17336")
    parser.add_argument("--name", default="arxiv2612_17336")
    parser.add_argument("--skip-translation", action="store_true")
    parser.add_argument("--timeout", type=int, default=5400)
    parser.add_argument("--chunk", type=int, default=1)
    parser.add_argument("--model", default="ustc/qwen-flash")
    args = parser.parse_args()

    run_root = WORK / args.name
    run_root.mkdir(parents=True, exist_ok=True)
    ledger = Ledger(run_root / "ledger.sqlite3", Contract(PROJECT_ROOT / "contracts"))
    bridge = Bridge(run_root / "bridge", ledger)
    issue = json.loads(ISSUE_SOURCE.read_text(encoding="utf-8"))["issues"][0]
    ledger.seed_issue(issue)
    scope = (PROFILE_ID, SERVER_ID)
    candidate_id = f"arxiv:{args.arxiv_id}"
    candidate = next((entry for entry in issue.get("candidates", [])
                      if entry.get("candidateId") == candidate_id), None)
    if candidate is None:
        raise SystemExit(f"candidate {candidate_id} is not in the seeded issue")

    idem = f"m2-new-paper-{candidate_id}"
    if ledger.find_job(scope, candidate_id, idem) is not None:
        raise SystemExit("a job for this idempotency key already exists; use a fresh --name")
    bridge.submit({
        "contractVersion": "0.1", "requestId": "req-" + args.arxiv_id.replace(".", "-"),
        "correlationId": "m2-new-paper", "producer": "paperloop-worker/m2-new-paper",
        "occurredAt": now(), "name": "select.submit", "idempotencyKey": idem,
        "profileId": PROFILE_ID, "serverId": SERVER_ID,
        "payload": {"candidateIds": [candidate_id], "issueId": issue["issueId"],
                    "action": "build_bilingual", "options": {}},
    })
    acks = bridge.poll()
    if not acks or acks[0]["status"] != "completed":
        raise SystemExit(f"select.submit was rejected: {acks}")
    job = ledger.find_job(scope, candidate_id, idem)
    if job is None:
        raise SystemExit("select.submit produced no Job")
    job_id = job["jobId"]

    translator = captions = None
    if not args.skip_translation:
        import os
        from worker.tools.m2_daily_real_chain import gateway_env

        loaded = gateway_env(args.model, args.chunk)
        if not loaded.get("PAPERLOOP_TRANSLATOR_URL"):
            raise SystemExit("set PAPERLOOP_TRANSLATOR_URL/MODEL or pass --skip-translation")
        for name, value in loaded.items():
            if name.startswith("PAPERLOOP_TRANSLATOR_"):
                os.environ[name] = value
        translator = OpenAIChatTranslator.from_env()
        captions = OpenAIChatCaptionTranslator.from_env()

    spec = BuildSpec(name=args.name, out_root=run_root / "build", skill_root=SKILL,
                     arxiv_id=args.arxiv_id, source_dir=None, main_tex=None,
                     skip_translation=args.skip_translation, translation_cache=True,
                     caption_translator=captions, timeout_seconds=args.timeout)
    meta = PaperMeta(title=(candidate.get("title") or args.name)[:300],
                     canonical_id=candidate_id, arxiv_id=args.arxiv_id, venue="arXiv",
                     tags=("paperloop", "m2-new-paper"))
    config = PipelineConfig(spec=spec, meta=meta, translator=translator,
                            caption_translator=captions,
                            note_path_ref="reading-navigation.html")
    config.artifact_root.mkdir(parents=True, exist_ok=True)
    (config.artifact_root / config.note_path_ref).write_text(
        f'<h2>阅读导航</h2><p><a href="https://arxiv.org/abs/{args.arxiv_id}">'
        f'arXiv {args.arxiv_id}</a></p>', encoding="utf-8")

    def writer(_job: dict) -> dict:
        raise PendingWrite("other", "new-paper run never writes; this proves acquisition and build")

    started = time.monotonic()
    run = JobRunner(ledger, stage_handlers(config), writer,
                    correlation_id="m2-new-paper", max_steps=8).run_next(job_id=job_id)
    bridge.publish()
    after = ledger.get_job(job_id)
    src = config.spec.out_root / args.name / "src"
    bilingual_quality = (after["artifacts"][-1].get("quality") or {}) if after["artifacts"] else {}
    payload = {
        "phase": "build", "arxivId": args.arxiv_id, "jobId": job_id,
        "skipTranslation": args.skip_translation,
        "sourceDirSupplied": False,
        "runStatus": run.get("status"), "runError": run.get("error"),
        "jobState": after["state"], "jobStage": after["stage"],
        "elapsedSeconds": round(time.monotonic() - started, 2),
        "pages": {a["role"]: a.get("pages") for a in after["artifacts"]},
        "artifacts": [{"role": a["role"], "status": a["status"],
                       "quality": {k: (a.get("quality") or {}).get(k)
                                   for k in ("counts", "englishIntact", "captions", "status")}}
                      for a in after["artifacts"]],
        "sections": [{"path": s.get("path"), "cache": s.get("translationCache")}
                     for s in (bilingual_quality.get("sections") or [])],
        "srcExists": src.is_dir(),
        "srcTop": sorted(p.name for p in src.iterdir())[:20] if src.is_dir() else [],
        "srcHasEprint": (src / "eprint.tar.gz").is_file() if src.is_dir() else False,
        "srcTexCount": len(list(src.rglob("*.tex"))) if src.is_dir() else 0,
        "zoteroContact": False,
    }
    if translator is not None:
        payload["proseUsage"] = translator.usage()
        payload["captionUsage"] = captions.usage()
    dump(run_root / "build.json", payload)
    dump(run_root / "pipeline.json", {
        "name": args.name, "build_root": str(run_root / "build"), "skill_root": str(SKILL),
        "source_dir": str(config.spec.out_root / args.name / "src"),
        "title": meta.title, "canonical_id": candidate_id, "arxiv_id": args.arxiv_id,
        "venue": "arXiv", "tags": ["paperloop", "m2-new-paper"],
        "server_id": SERVER_ID, "profile_id": PROFILE_ID, "library_id": 0,
        "intent_path": str(run_root / f"intent-{job_id}.json"),
        "note_path_ref": "reading-navigation.html",
        "allow_authorization_prompt": True, "timeout_seconds": args.timeout,
    })
    print(json.dumps({k: payload[k] for k in
                      ("jobId", "jobState", "jobStage", "runError", "elapsedSeconds",
                       "pages", "srcHasEprint", "srcTexCount", "skipTranslation")},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
