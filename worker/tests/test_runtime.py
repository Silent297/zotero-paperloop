"""Runtime tests: daemon lock, restart/catch-up, scoped flush and command ACKs."""
from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from worker.paperloop_worker.auto_select import AutoSelectPolicy, plan_issue
from worker.paperloop_worker.bridge import Bridge
from worker.paperloop_worker.contracts import PROJECT_ROOT, Contract, read_json
from worker.paperloop_worker.daily_issue import IssueProfile
from worker.paperloop_worker.ledger import Ledger
from worker.paperloop_worker.runtime import InstanceLock, RuntimeBusy, WorkerRuntime
from worker.paperloop_worker.runtime_flush import load_pipeline_flush
from worker.paperloop_worker.scheduler import ScheduleConfig, Scheduler

SCOPE = ("live-demo", "SERVER01")
TZ = "Asia/Shanghai"


def at(day: str, hour: int = 10) -> datetime:
    year, month, date = map(int, day.split("-"))
    return datetime(year, month, date, hour, tzinfo=ZoneInfo(TZ))


def entries(day: str):
    from worker.paperloop_worker.source_arxiv import ArxivEntry

    stamp = day.replace("-", "")
    return [ArxivEntry(arxiv_id=f"2612.{stamp[-4:]}", version="v1", title=f"Paper for {day}",
                       abstract="s", authors=("A",), published=f"{day}T00:00:00Z",
                       updated=f"{day}T00:00:00Z", primary_category="cs.AI",
                       categories=("cs.AI",),
                       abs_url=f"https://arxiv.org/abs/2612.{stamp[-4:]}",
                       pdf_url=None, doi=None)]


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.contract = Contract(PROJECT_ROOT / "contracts")
        self.ledger = self.enterContext(Ledger(self.root / "ledger.sqlite3", self.contract))
        self.bridge = Bridge(self.root / "bridge", self.ledger)
        self.fetched: list[str] = []

    def scheduler(self, *, enabled: bool = True, flush=None) -> Scheduler:
        def fetch(day: str):
            self.fetched.append(day)
            return entries(day)

        return Scheduler(self.ledger,
                         ScheduleConfig(time_zone=TZ, enabled=enabled, lookback_days=7),
                         fetch=fetch, profile=IssueProfile(profile_id="live-demo"),
                         state_path=self.root / "scheduler-state.json",
                         flush=flush, scope=SCOPE)

    def runtime(self, scheduler: Scheduler, *, now, max_ticks: int = 1,
                stop_event: threading.Event | None = None) -> WorkerRuntime:
        return WorkerRuntime(
            scheduler, self.bridge,
            lock_path=self.root / "worker.lock",
            status_path=self.root / "runtime-status.json",
            log_path=self.root / "runtime.log",
            interval=0.0, max_ticks=max_ticks, now=lambda: now,
            stop_event=stop_event)

    def test_the_runtime_builds_a_queued_job_then_flushes_it(self):
        job_id = "job-queued-1"
        self.ledger.seed_job({
            "jobId": job_id, "candidateId": "arxiv:2612.17347", "issueId": "issue-1",
            "kind": "build_bilingual", "state": "queued", "stage": "selected",
            "attempt": 0, "idempotencyKey": "idem-queued", "progress": None, "error": None,
            "pendingWriteReason": None, "artifacts": [], "resultItem": None, "cost": None,
            "createdAt": "2026-12-12T00:00:00Z", "updatedAt": "2026-12-12T00:00:00Z",
        }, SCOPE)
        order: list[tuple[str, str]] = []

        def flush(target: str, scope) -> dict:
            order.append(("flush", target))
            return {"status": "pending_write"}

        def build(target: str, scope) -> dict:
            order.append(("build", target))
            stored = self.ledger.get_job(target)
            stored.update(state="pending_write", stage="pending_write",
                          pendingWriteReason="other")
            self.ledger.update_job(stored)
            return {"status": "pending_write"}

        runtime = WorkerRuntime(
            self.scheduler(enabled=False, flush=flush), self.bridge,
            lock_path=self.root / "worker.lock",
            interval=0.0, max_ticks=1, now=lambda: at("2026-12-12"),
            build=build)
        runtime.run()
        self.assertEqual(order, [("build", job_id), ("flush", job_id)])
        self.assertEqual(self.ledger.get_job(job_id)["state"], "pending_write")


    def test_auto_select_submits_a_select_command_for_a_new_issue(self):
        seen: list[list[str]] = []

        def planner(tick: dict) -> list[dict]:
            created = list(tick.get("created") or [])
            seen.append(created)
            if not created:
                return []
            return [{"candidateId": "arxiv:0000.00001", "issueId": created[0]}]

        runtime = WorkerRuntime(
            self.scheduler(enabled=True), self.bridge,
            lock_path=self.root / "worker.lock",
            interval=0.0, max_ticks=1, now=lambda: at("2026-12-12"),
            auto_select=planner)
        runtime.run()

        self.assertTrue(seen and seen[0], "the planner must see the issue created by this tick")
        outbox = self.root / "bridge" / "commands" / "outbox"
        commands = [json.loads(path.read_text(encoding="utf-8"))
                    for path in outbox.glob("*.json")]
        selects = [command for command in commands if command["name"] == "select.submit"]
        self.assertEqual(len(selects), 1)
        self.assertEqual(selects[0]["idempotencyKey"],
                         f"auto:{seen[0][0]}:arxiv:0000.00001")
        self.assertEqual(selects[0]["payload"]["action"], "build_bilingual")

    def pending_job(self, job_id: str = "job-pending-1") -> str:
        self.ledger.seed_job({
            "jobId": job_id, "candidateId": "arxiv:2612.17347", "issueId": "issue-1",
            "kind": "build_bilingual", "state": "pending_write", "stage": "pending_write",
            "attempt": 1, "idempotencyKey": "idem-1", "progress": None, "error": None,
            "pendingWriteReason": "not_authorized", "artifacts": [], "resultItem": None,
            "cost": None, "createdAt": "2026-12-12T00:00:00Z",
            "updatedAt": "2026-12-12T00:00:00Z",
        }, SCOPE)
        return job_id

    def mark_ready(self, job_id: str) -> None:
        stored = self.ledger.get_job(job_id)
        stored.update(state="ready", stage="ready", pendingWriteReason=None,
                      resultItem={"serverId": SCOPE[1], "libraryId": 0, "itemId": 5,
                                  "itemKey": "ABCD2345", "version": 7, "exists": True,
                                  "deleted": False},
                      artifacts=[{"artifactId": "artifact-bilingual", "jobId": job_id,
                                  "role": "bilingual_pdf", "status": "ready",
                                  "pathRef": "build/main.pdf", "sha256": "a" * 64,
                                  "bytes": 10, "pages": {"original": None, "bilingual": 30},
                                  "quality": {"counts": True, "englishIntact": True},
                                  "attachmentId": 7, "attachmentKey": "BILI2345"}],
                      updatedAt="2026-12-12T00:00:00Z")
        self.ledger.update_job(stored)

    def command(self, request_id: str) -> dict:
        return {"contractVersion": "0.1", "requestId": request_id, "correlationId": "t",
                "producer": "paperloop-worker/tests", "occurredAt": "2026-12-12T00:00:00Z",
                "name": "job.flushPendingWrite", "idempotencyKey": f"idem-{request_id}",
                "profileId": SCOPE[0], "serverId": SCOPE[1], "payload": {}}

    # ---- lock -----------------------------------------------------------
    def test_instance_lock_is_exclusive_and_releases(self):
        first = InstanceLock(self.root / "worker.lock")
        second = InstanceLock(self.root / "worker.lock")
        self.assertTrue(first.acquire())
        self.assertFalse(second.acquire())
        self.assertEqual(first.holder().strip(), str(os.getpid()))
        first.release()
        self.assertTrue(second.acquire())
        second.release()

    def test_second_runtime_is_refused_while_the_lock_is_held(self):
        holder = InstanceLock(self.root / "worker.lock")
        self.assertTrue(holder.acquire())
        try:
            with self.assertRaises(RuntimeBusy):
                self.runtime(self.scheduler(), now=at("2026-12-12")).run()
        finally:
            holder.release()

    # ---- scheduling -----------------------------------------------------
    def test_disabled_scheduler_does_not_fetch_but_flushes_pending_writes(self):
        job = self.pending_job()
        calls: list[tuple[str, tuple[str, str]]] = []

        def flush(job_id: str, scope: tuple[str, str]) -> dict:
            calls.append((job_id, scope))
            self.mark_ready(job_id)
            return {"status": "ready"}

        runtime = self.runtime(self.scheduler(enabled=False, flush=flush),
                               now=at("2026-12-12"))
        result = runtime.run()
        self.assertEqual(result["status"], "stopped")
        tick = result["lastResult"]["tick"]
        self.assertEqual(tick["status"], "disabled")
        self.assertEqual(tick["flush"]["status"], "ok")
        self.assertEqual(calls, [(job, SCOPE)])
        self.assertEqual(self.fetched, [])
        status = json.loads((self.root / "runtime-status.json").read_text(encoding="utf-8"))
        self.assertEqual(status["status"], "stopped")
        self.assertEqual(status["ticks"], 1)

    def test_restart_on_the_same_day_replays_the_existing_issue(self):
        first = self.runtime(self.scheduler(), now=at("2026-12-09")).run()
        second = self.runtime(self.scheduler(), now=at("2026-12-09", 22)).run()
        first_tick = first["lastResult"]["tick"]
        second_tick = second["lastResult"]["tick"]
        self.assertEqual(len(first_tick["created"]), 1)
        self.assertEqual(second_tick["created"], [])
        self.assertEqual(second_tick["replayed"], first_tick["created"])
        self.assertEqual(self.fetched, ["2026-12-09"])

    def test_downtime_is_caught_up_after_a_restart(self):
        self.runtime(self.scheduler(), now=at("2026-12-09")).run()
        result = self.runtime(self.scheduler(), now=at("2026-12-12")).run()
        tick = result["lastResult"]["tick"]
        self.assertEqual(tick["caughtUpDays"], 2)
        self.assertEqual(len(tick["created"]), 3)
        self.assertEqual(self.fetched, ["2026-12-09", "2026-12-10", "2026-12-11", "2026-12-12"])

    def test_stop_event_exits_without_a_tick(self):
        stop = threading.Event()
        stop.set()
        runtime = self.runtime(self.scheduler(), now=at("2026-12-12"),
                               max_ticks=None, stop_event=stop)
        result = runtime.run()
        self.assertEqual(result["status"], "stopped")
        self.assertEqual(result["ticks"], 0)
        self.assertEqual(result["reason"], "signal")
        self.assertEqual(self.fetched, [])

    def test_bridge_command_is_acked_in_the_same_cycle(self):
        job = self.pending_job()
        self.bridge = Bridge(self.root / "bridge", self.ledger,
                             flush=lambda job_id, _scope: (self.mark_ready(job_id),
                                                           {"status": "ready"})[1])
        self.bridge.submit(self.command("req-runtime-flush"))
        result = self.runtime(self.scheduler(enabled=False), now=at("2026-12-12")).run()
        acks = result["lastResult"]["acks"]
        self.assertEqual([(ack["requestId"], ack["status"]) for ack in acks],
                         [("req-runtime-flush", "completed")])
        self.assertEqual(self.ledger.get_job(job)["state"], "ready")
        self.assertIsNotNone(self.ledger.get_ack("req-runtime-flush"))

    # ---- scoped pipeline flush -----------------------------------------
    def test_pipeline_flush_refuses_a_scope_mismatch_before_touching_zotero(self):
        config_path = self.root / "pipeline.json"
        config_path.write_text(json.dumps({
            "name": "demo", "build_root": str(self.root / "build"),
            "skill_root": str(self.root / "skill"), "source_dir": str(self.root / "src"),
            "title": "Demo", "canonical_id": "arxiv:demo",
            "server_id": SCOPE[1], "profile_id": SCOPE[0],
            "intent_path": str(self.root / "intent.json"),
            "note_path_ref": "note.html",
        }), encoding="utf-8")
        flush = load_pipeline_flush(config_path, self.ledger)
        self.assertEqual(flush("job-x", ("other", SCOPE[1]))["reason"], "scope_mismatch")
        self.assertEqual(flush("job-x", (SCOPE[0], "OTHER"))["reason"], "scope_mismatch")

    # ---- failed-build fallback ------------------------------------------
    def seed_fallback_issue(self) -> tuple[str, str]:
        issue = copy.deepcopy(read_json(PROJECT_ROOT / "fixtures/issues/today.json"))
        issue["profileId"] = SCOPE[0]
        first = issue["candidates"][0]
        second = copy.deepcopy(first)
        second["candidateId"] = "arxiv:0000.00002"
        second["identifiers"]["arxivId"] = "0000.00002"
        second["title"] = "Second synthetic paper for fallback"
        second["score"]["total"] = 70
        issue["candidates"].append(second)
        self.ledger.seed_issue(issue)
        job_id = "job-fallback-1"
        self.ledger.seed_job({
            "jobId": job_id, "candidateId": first["candidateId"],
            "issueId": issue["issueId"], "kind": "build_bilingual", "state": "queued",
            "stage": "selected", "attempt": 0,
            "idempotencyKey": f"auto:{issue['issueId']}:{first['candidateId']}",
            "progress": None, "error": None, "pendingWriteReason": None,
            "artifacts": [], "resultItem": None, "cost": None,
            "createdAt": "2026-12-12T00:00:00Z", "updatedAt": "2026-12-12T00:00:00Z",
        }, SCOPE)
        return job_id, issue["issueId"]

    def test_build_failure_falls_back_to_the_next_gated_candidate(self):
        _, issue_id = self.seed_fallback_issue()
        built: list[str] = []

        def build(job_id: str, scope) -> dict:
            job = self.ledger.get_job(job_id)
            built.append(job["candidateId"])
            if job["candidateId"] == "arxiv:0000.00001":
                job.update(
                    state="failed", stage="scaffolding",
                    error={"code": "BASELINE_COMPILE_FAILED", "message": "boom",
                           "retryable": True, "stage": "scaffolding",
                           "correlationId": "test"},
                )
                self.ledger.update_job(job)
                return {"status": "failed"}
            job.update(state="pending_write", stage="pending_write",
                       pendingWriteReason="other")
            self.ledger.update_job(job)
            return {"status": "pending_write"}

        policy = AutoSelectPolicy()
        runtime = WorkerRuntime(
            self.scheduler(enabled=False), self.bridge,
            lock_path=self.root / "worker.lock",
            interval=0.0, max_ticks=1, now=lambda: at("2026-12-12"),
            build=build,
            fallback_select=lambda target: plan_issue(self.ledger, SCOPE, target, policy),
            max_fallbacks=1)
        result = runtime.run()
        tick = result["lastResult"]["tick"]

        self.assertEqual(built, ["arxiv:0000.00001", "arxiv:0000.00002"])
        self.assertEqual(tick["buildFailures"][0]["code"], "BASELINE_COMPILE_FAILED")
        self.assertEqual(tick["fallbacks"][0]["candidateId"], "arxiv:0000.00002")
        self.assertEqual(tick["fallbacks"][0]["fromJobId"], "job-fallback-1")
        self.assertEqual(len(tick["build"]), 2)
        jobs = {job["candidateId"]: job for job in self.ledger.all_jobs(SCOPE)}
        self.assertEqual(jobs["arxiv:0000.00001"]["state"], "failed")
        self.assertEqual(jobs["arxiv:0000.00002"]["state"], "pending_write")
        failed_events = [event for event in self.ledger.events_since(0)
                         if event["name"] == "job.failed"]
        self.assertEqual(failed_events[-1]["payload"]["code"], "BASELINE_COMPILE_FAILED")
        self.assertEqual(failed_events[-1]["payload"]["fallbackCandidateId"],
                         "arxiv:0000.00002")
        self.assertEqual(tick["fallbacks"][0]["acks"][0]["status"], "completed")

    def test_environment_failure_notifies_without_trying_another_paper(self):
        self.seed_fallback_issue()
        built: list[str] = []

        def build(job_id: str, scope) -> dict:
            job = self.ledger.get_job(job_id)
            built.append(job["candidateId"])
            job.update(
                state="failed", stage="confirming_paper",
                error={"code": "ENV_DEPENDENCY_MISSING", "message": "no latexmk",
                       "retryable": False, "stage": "confirming_paper",
                       "correlationId": "test"},
            )
            self.ledger.update_job(job)
            return {"status": "failed"}

        fallback_calls: list[str] = []
        runtime = WorkerRuntime(
            self.scheduler(enabled=False), self.bridge,
            lock_path=self.root / "worker.lock",
            interval=0.0, max_ticks=1, now=lambda: at("2026-12-12"),
            build=build,
            fallback_select=lambda target: fallback_calls.append(target) or [],
            max_fallbacks=1)
        result = runtime.run()
        tick = result["lastResult"]["tick"]

        self.assertEqual(built, ["arxiv:0000.00001"])
        self.assertEqual(fallback_calls, [])
        self.assertNotIn("fallbacks", tick)
        failed_events = [event for event in self.ledger.events_since(0)
                         if event["name"] == "job.failed"]
        self.assertEqual(failed_events[-1]["payload"]["code"], "ENV_DEPENDENCY_MISSING")
        self.assertIsNone(failed_events[-1]["payload"]["fallbackCandidateId"])


if __name__ == "__main__":
    unittest.main()
