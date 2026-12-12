"""M2-1 evidence: idempotent ticks, catch-up after downtime, and a real flush.

The first half uses synthetic arXiv entries against a throwaway ledger, so the
idempotency and catch-up claims cannot depend on the network. The second half
flushes a genuinely pending Job into the isolated library with the real
LibraryWriter; because write intents are keyed by canonical id, it must reuse the
existing parent and both attachments instead of creating duplicates.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(next(
    parent for parent in Path(__file__).resolve().parents
    if (parent / "worker" / "paperloop_worker").is_dir())))

from worker.paperloop_worker.contracts import PROJECT_ROOT, Contract
from worker.paperloop_worker.daily_issue import IssueProfile
from worker.paperloop_worker.job_runner import JobRunner
from worker.paperloop_worker.ledger import Ledger
from worker.paperloop_worker.paper_bilingual import BuildSpec
from worker.paperloop_worker.pipeline import PaperMeta, PipelineConfig, make_writer
from worker.paperloop_worker.scheduler import ScheduleConfig, Scheduler
from worker.paperloop_worker.source_arxiv import ArxivEntry
from worker.paperloop_worker.zotero_local import (ExpectedTarget, LocalApiClient,
                                                  LoopbackTransport)

RUN = PROJECT_ROOT / "worker/validation/m2-pipeline"
SCHED = PROJECT_ROOT / "worker/validation/m2-scheduler"
SKILL = Path(r"C:\Users\35150\Desktop\Research\.dsh\skills\paper-bilingual-tex")
BUILD_ROOT = PROJECT_ROOT / "worker/validation/m2-arxiv-full"
SCAFFOLD = PROJECT_ROOT / "worker/validation/m2-arxiv-scaffold/arxiv2612/src"
EXTRA = ("main.tex", "appendix/appendix.tex", "appendix/benchmark_construction.tex",
         "appendix/benchmark_statistics.tex", "appendix/implementation.tex",
         "appendix/llm_usage.tex", "appendix/prompts.tex", "appendix/results.tex")
TZ = "Asia/Shanghai"
SCOPE = ("live-demo", "GQ8niRhtqV07")


def at(day: str, hour: int = 10) -> datetime:
    year, month, date = map(int, day.split("-"))
    return datetime(year, month, date, hour, tzinfo=ZoneInfo(TZ))


def fetch(day: str):
    stamp = day.replace("-", "")
    return [ArxivEntry(arxiv_id=f"2612.{stamp[-4:]}", version="v1", title=f"Synthetic {day}",
                       abstract="synthetic", authors=("A",), published=f"{day}T00:00:00Z",
                       updated=f"{day}T00:00:00Z", primary_category="cs.AI",
                       categories=("cs.AI",), abs_url=f"https://arxiv.org/abs/2612.{stamp[-4:]}",
                       pdf_url=None, doi=None)]


def main() -> int:
    SCHED.mkdir(parents=True, exist_ok=True)
    for stale in ("offline.sqlite3", "offline-state.json", "bounded-state.json", "live-state.json"):
        (SCHED / stale).unlink(missing_ok=True)
    contract = Contract(PROJECT_ROOT / "contracts")
    offline = Ledger(SCHED / "offline.sqlite3", contract)
    state = SCHED / "offline-state.json"
    if state.exists():
        state.unlink()
    scheduler = Scheduler(offline, ScheduleConfig(time_zone=TZ, enabled=True, lookback_days=7),
                          fetch=fetch, profile=IssueProfile(profile_id="m2-scheduler-evidence"),
                          state_path=state)
    first = scheduler.tick(now=at("2026-12-09"))
    replay = scheduler.tick(now=at("2026-12-09", hour=23))
    catch_up = scheduler.tick(now=at("2026-12-12"))
    bounded = Scheduler(offline, ScheduleConfig(time_zone=TZ, enabled=True, lookback_days=2),
                        fetch=fetch, profile=IssueProfile(profile_id="m2-scheduler-bounded"),
                        state_path=SCHED / "bounded-state.json")
    bounded_first = bounded.tick(now=at("2026-12-01"))
    bounded_catch_up = bounded.tick(now=at("2026-12-12"))

    # ---- real flush against the isolated library -------------------------
    evidence = json.loads((RUN / "result.json").read_text(encoding="utf-8"))
    ready = evidence["jobAfter"]
    ids = json.loads((RUN / "isolated-ids.json").read_text(encoding="utf-8"))
    ledger = Ledger(RUN / "ledger.sqlite3", contract)
    pending_id = "job-schedule-flush-1"
    existing = ledger.get_job(pending_id)
    if existing is not None and existing["state"] == "ready":
        # Re-running the evidence must start from a pending write again.
        existing.update(state="pending_write", stage="pending_write",
                        pendingWriteReason="not_authorized", resultItem=None,
                        updatedAt="2026-12-12T00:00:00Z")
        ledger.update_job(existing)
    if ledger.get_job(pending_id) is None:
        ledger.seed_job({
            "jobId": pending_id, "candidateId": ready["candidateId"],
            "issueId": ready["issueId"], "kind": "build_bilingual",
            "state": "pending_write", "stage": "pending_write", "attempt": 1,
            "idempotencyKey": "schedule-flush-1", "progress": None, "error": None,
            "pendingWriteReason": "not_authorized",
            "artifacts": [{**a, "jobId": pending_id,
                           "artifactId": f"artifact-{a['role']}-flush"}
                          for a in ready["artifacts"]],
            "resultItem": None, "cost": None,
            "createdAt": "2026-12-12T00:00:00Z", "updatedAt": "2026-12-12T00:00:00Z",
        }, SCOPE)
    config = PipelineConfig(
        spec=BuildSpec(name="arxiv2612-full", out_root=BUILD_ROOT, skill_root=SKILL,
                       source_dir=SCAFFOLD, main_tex="main.tex", extra_prose_files=EXTRA,
                       translation_cache=True),
        meta=PaperMeta(title=ready["resultItem"]["title"], canonical_id=ready["candidateId"],
                       arxiv_id="2612.17347", venue="arXiv", tags=("paperloop", "m2-gate")),
        translator=lambda dump, rel: [], note_path_ref="reading-navigation.html")
    (config.artifact_root / config.note_path_ref).write_text(
        '<h2>阅读导航</h2><p>本文有原文和中英对照两份 PDF 附件。</p>', encoding="utf-8")
    target = ExpectedTarget(server_id=SCOPE[1], library_id=0)
    client = LocalApiClient(LoopbackTransport(authorization_timeout=180),
                            base_url="http://127.0.0.1:23119", library_id=0)
    writer = make_writer(config, client, RUN / "intent-schedule-flush.json", target,
                         allow_authorization_prompt=True,
                         resolve_item_id=ids["itemIds"].get)
    runner = JobRunner(ledger, {}, writer, correlation_id="m2-schedule-flush", max_steps=2)

    def flush(job_id: str, scope: tuple[str, str]) -> dict:
        if scope != SCOPE:
            return {"status": "pending_write", "reason": "scope_mismatch"}
        outcome = runner.resume_write(job_id, scope, retry_failed=True)
        return {"status": outcome.get("status"), "reason": outcome.get("reason")}

    live = Scheduler(ledger, ScheduleConfig(time_zone=TZ, enabled=True),
                     fetch=fetch, profile=IssueProfile(profile_id="m2-scheduler-flush"),
                     state_path=SCHED / "live-state.json", flush=flush, scope=SCOPE)
    flush_result = live.flush_pending()
    after = ledger.get_job(pending_id)

    report = {
        "task": "M2-1",
        "timeZone": TZ,
        "enabledByDefault": ScheduleConfig().enabled,
        "firstTick": {"created": first["created"], "replayed": first["replayed"]},
        "sameDayReplay": {"created": replay["created"], "replayed": replay["replayed"]},
        "catchUp": {"days": catch_up["caughtUpDays"], "created": catch_up["created"]},
        "boundedCatchUp": {"lookbackDays": 2, "first": bounded_first["created"],
                           "caught": bounded_catch_up["created"]},
        "flush": flush_result,
        "flushedJob": {"jobId": pending_id, "state": (after or {}).get("state"),
                       "resultItem": (after or {}).get("resultItem"),
                       "attachments": [(a["role"], a.get("attachmentId")) for a in (after or {}).get("artifacts", [])]},
    }
    target_path = SCHED / "result.json"
    target_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"report": str(target_path),
                      "enabledByDefault": report["enabledByDefault"],
                      "first": first["created"], "sameDayReplay": replay["replayed"],
                      "catchUpDays": catch_up["caughtUpDays"],
                      "bounded": len(bounded_catch_up["created"]),
                      "flushStatus": flush_result["status"],
                      "flushed": [entry["jobId"] for entry in flush_result["flushed"]],
                      "remaining": flush_result["remaining"],
                      "jobState": (after or {}).get("state"),
                      "item": ((after or {}).get("resultItem") or {}).get("itemKey")},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
