"""M2-1 scheduler tests: idempotent tick, catch-up after downtime, honest flush."""
from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from worker.paperloop_worker.bridge import Bridge
from worker.paperloop_worker.contracts import PROJECT_ROOT, Contract, read_json
from worker.paperloop_worker.daily_issue import IssueProfile
from worker.paperloop_worker.ledger import Ledger
from worker.paperloop_worker.source_arxiv import ArxivEntry
from worker.paperloop_worker.scheduler import ScheduleConfig, Scheduler

SCOPE = ("live-demo", "SERVER01")
TZ = "Asia/Shanghai"
FIXTURES = PROJECT_ROOT / "fixtures"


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


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ledger = self.enterContext(Ledger(self.root / "ledger.sqlite3",
                                               Contract(PROJECT_ROOT / "contracts")))
        self.state = self.root / "scheduler-state.json"
        self.fetched: list[str] = []

    def scheduler(self, *, enabled: bool = True, flush=None, lookback: int = 7) -> Scheduler:
        def fetch(day: str):
            self.fetched.append(day)
            return entries(day)

        return Scheduler(self.ledger, ScheduleConfig(time_zone=TZ, enabled=enabled, lookback_days=lookback),
                         fetch=fetch, profile=IssueProfile(profile_id="live-demo"),
                         state_path=self.state, flush=flush, scope=SCOPE)

    def test_disabled_by_default_does_no_work(self):
        result = self.scheduler(enabled=False).tick(now=at("2026-12-12"))
        self.assertEqual(result["status"], "disabled")
        self.assertEqual(result["created"], [])
        self.assertEqual(self.fetched, [])

    def test_second_tick_on_the_same_day_replays_the_issue(self):
        first = self.scheduler().tick(now=at("2026-12-12"))
        second = self.scheduler().tick(now=at("2026-12-12", hour=22))
        self.assertEqual(len(first["created"]), 1)
        self.assertEqual(second["created"], [])
        self.assertEqual(second["replayed"], first["created"])
        self.assertEqual(self.fetched, ["2026-12-12"])

    def test_a_source_outage_leaves_the_day_unfinished_for_the_next_tick(self):
        from worker.paperloop_worker.source_arxiv import ArxivUnavailable

        calls = {"n": 0}

        def failing(day: str):
            calls["n"] += 1
            if calls["n"] == 1:
                raise ArxivUnavailable("arXiv feed unavailable after 4 attempts: HTTP 503")
            return entries(day)

        scheduler = Scheduler(self.ledger,
                              ScheduleConfig(time_zone=TZ, enabled=True, lookback_days=7),
                              fetch=failing, profile=IssueProfile(profile_id="live-demo"),
                              state_path=self.state, scope=SCOPE)
        failed = scheduler.tick(now=at("2026-12-12"))
        self.assertEqual(failed["status"], "fetch_failed")
        self.assertEqual(failed["created"], [])
        self.assertEqual(failed["fetchFailed"][0]["day"], "2026-12-12")
        self.assertIn("503", failed["fetchFailed"][0]["error"])

        retried = scheduler.tick(now=at("2026-12-12", hour=11))
        self.assertEqual(len(retried["created"]), 1)
        self.assertEqual(calls["n"], 2)

    def test_downtime_is_caught_up_once_per_missing_day(self):
        self.scheduler().tick(now=at("2026-12-09"))
        result = self.scheduler().tick(now=at("2026-12-12"))
        self.assertEqual(result["caughtUpDays"], 2)
        self.assertEqual(len(result["created"]), 3)  # 12-10, 12-11, 12-12
        self.assertEqual(self.fetched, ["2026-12-09", "2026-12-10", "2026-12-11", "2026-12-12"])

    def test_catch_up_is_bounded_by_lookback(self):
        self.scheduler().tick(now=at("2026-12-01"))
        result = self.scheduler(lookback=2).tick(now=at("2026-12-12"))
        self.assertEqual(len(result["created"]), 2)
        self.assertEqual(self.fetched[-2:], ["2026-12-11", "2026-12-12"])

    def test_flush_reports_not_configured_and_keeps_the_queue(self):
        job = self._pending_job()
        flush = self.scheduler().flush_pending()
        self.assertEqual(flush["status"], "flush_not_configured")
        self.assertEqual(flush["pendingJobIds"], [job])
        self.assertEqual(self.ledger.pending_jobs(SCOPE), [job])

    def test_configured_flush_marks_ready_and_clears_the_queue(self):
        job = self._pending_job()
        calls: list[str] = []

        def flush(job_id: str, scope: tuple[str, str]) -> dict:
            calls.append(job_id)
            self.assertEqual(scope, SCOPE)
            stored = self.ledger.get_job(job_id)
            stored.update(state="ready", stage="ready",
                          resultItem={"serverId": SCOPE[1], "libraryId": 0, "itemId": 5,
                                      "itemKey": "ABCD2345", "version": 7, "exists": True,
                                      "deleted": False},
                          artifacts=[{"artifactId": "artifact-bilingual", "jobId": job_id,
                                      "role": "bilingual_pdf", "status": "ready",
                                      "pathRef": "build/main.pdf", "sha256": "a" * 64,
                                      "bytes": 10, "pages": {"original": None, "bilingual": 30},
                                      "quality": {"counts": True, "englishIntact": True},
                                      "attachmentId": 7, "attachmentKey": "BILI2345"}],
                          pendingWriteReason=None, updatedAt="2026-12-12T00:00:00Z")
            self.ledger.update_job(stored)
            return {"status": "ready"}

        scheduler = self.scheduler(flush=flush)
        result = scheduler.flush_pending()
        self.assertEqual(calls, [job])
        self.assertEqual(result["status"], "ok")
        self.assertEqual([entry["jobId"] for entry in result["flushed"]], [job])
        self.assertEqual(self.ledger.pending_jobs(SCOPE), [])

    def test_failed_flush_stays_in_the_queue_with_its_reason(self):
        job = self._pending_job()

        result = self.scheduler(flush=lambda _job, _scope: {"status": "pending_write",
                                                            "reason": "not_authorized"}).flush_pending()
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["failed"], [{"jobId": job, "status": "pending_write",
                                             "reason": "not_authorized"}])
        self.assertEqual(result["remaining"], [job])

    def _pending_job(self) -> str:
        job = {
            "jobId": "job-pending-1", "candidateId": "arxiv:2612.17347", "issueId": "issue-1",
            "kind": "build_bilingual", "state": "pending_write", "stage": "pending_write",
            "attempt": 1, "idempotencyKey": "idem-1", "progress": None, "error": None,
            "pendingWriteReason": "not_authorized", "artifacts": [], "resultItem": None,
            "cost": None, "createdAt": "2026-12-12T00:00:00Z", "updatedAt": "2026-12-12T00:00:00Z",
        }
        self.ledger.seed_job(job, SCOPE)
        return job["jobId"]


class MultiSourceTickTests(SchedulerTests):
    def test_tick_merges_a_second_source_before_the_candidate_cap(self):
        from worker.paperloop_worker.multi_source import PaperRecord

        def openalex(day: str):
            return [PaperRecord(source="openalex", external_id="W1",
                                title="Paper for " + day, doi="10.1000/shared",
                                url="https://openalex.org/W1")]

        scheduler = Scheduler(self.ledger,
                              ScheduleConfig(time_zone=TZ, enabled=True, lookback_days=7),
                              fetch=lambda day: entries(day),
                              profile=IssueProfile(profile_id="live-demo"),
                              state_path=self.state, scope=SCOPE,
                              extra_fetches=(("openalex", openalex),))
        result = scheduler.tick(now=at("2026-12-12"))
        self.assertEqual(len(result["created"]), 1)
        issue = self.ledger.get_issue(result["created"][0])
        self.assertEqual([item["name"] for item in issue["sources"]], ["arxiv", "openalex"])
        self.assertLessEqual(len(issue["candidates"]), IssueProfile().max_candidates)


class BridgeFlushTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.contract = Contract(PROJECT_ROOT / "contracts")
        self.ledger = self.enterContext(Ledger(self.root / "ledger.sqlite3", self.contract))
        self.ledger.seed_job({
            "jobId": "job-pending-1", "candidateId": "arxiv:2612.17347", "issueId": "issue-1",
            "kind": "build_bilingual", "state": "pending_write", "stage": "pending_write",
            "attempt": 1, "idempotencyKey": "idem-1", "progress": None, "error": None,
            "pendingWriteReason": "not_authorized", "artifacts": [], "resultItem": None,
            "cost": None, "createdAt": "2026-12-12T00:00:00Z", "updatedAt": "2026-12-12T00:00:00Z",
        }, ("live-demo", "SERVER01"))

    def command(self, name: str, request_id: str) -> dict:
        return {"contractVersion": "0.1", "requestId": request_id, "correlationId": "t",
                "producer": "paperloop-worker/tests", "occurredAt": "2026-12-12T00:00:00Z",
                "name": name, "idempotencyKey": f"idem-{request_id}",
                "profileId": "live-demo", "serverId": "SERVER01", "payload": {}}

    def test_command_lists_without_a_flush_callback(self):
        bridge = Bridge(self.root / "bridge", self.ledger)
        bridge.submit(self.command("job.flushPendingWrite", "req-flush"))
        ack, = bridge.poll()
        self.assertEqual(ack["payload"]["remaining"], ["job-pending-1"])
        self.assertEqual(ack["payload"]["reason"], "flush_not_configured")

    def test_command_calls_the_real_flush(self):
        seen: list[str] = []
        bridge = Bridge(self.root / "bridge", self.ledger,
                        flush=lambda job_id, _scope: (seen.append(job_id), {"status": "ready"})[1])
        bridge.submit(self.command("job.flushPendingWrite", "req-flush"))
        ack, = bridge.poll()
        self.assertEqual(seen, ["job-pending-1"])
        self.assertEqual(ack["payload"]["reason"], None)
        self.assertEqual([entry["status"] for entry in ack["payload"]["flushed"]], ["ready"])

    def test_crash_after_external_write_replays_without_a_second_write(self):
        marker = self.root / "external-writes.jsonl"

        class SimulatedCrash(RuntimeError):
            pass

        def mark_ready(job_id: str) -> None:
            stored = self.ledger.get_job(job_id)
            stored.update(state="ready", stage="ready", pendingWriteReason=None,
                          resultItem={"serverId": "SERVER01", "libraryId": 0, "itemId": 5,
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

        def crashing(job_id: str, scope: tuple[str, str]) -> dict:
            with marker.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps({"jobId": job_id, "scope": list(scope)}) + "\n")
            mark_ready(job_id)
            raise SimulatedCrash("crash before the ACK commit")

        bridge = Bridge(self.root / "bridge", self.ledger, flush=crashing)
        bridge.submit(self.command("job.flushPendingWrite", "req-crash"))
        with self.assertRaises(SimulatedCrash):
            bridge.poll()
        self.assertIsNone(self.ledger.get_ack("req-crash"))
        self.assertEqual(self.ledger.get_job("job-pending-1")["state"], "pending_write")
        self.assertEqual(len(marker.read_text(encoding="utf-8").splitlines()), 1)

        calls: list[tuple[str, tuple[str, str]]] = []

        def replay(job_id: str, scope: tuple[str, str]) -> dict:
            calls.append((job_id, scope))
            mark_ready(job_id)
            return {"status": "ready"}

        restarted = Bridge(self.root / "bridge", self.ledger, flush=replay)
        ack, = restarted.poll()
        self.assertEqual(ack["status"], "completed")
        self.assertFalse(ack["duplicate"])
        self.assertEqual(calls, [("job-pending-1", ("live-demo", "SERVER01"))])
        self.assertEqual(len(marker.read_text(encoding="utf-8").splitlines()), 1)
        self.assertEqual(self.ledger.get_job("job-pending-1")["state"], "ready")


class VersionTickTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ledger = self.enterContext(Ledger(self.root / "ledger.sqlite3",
                                               Contract(PROJECT_ROOT / "contracts")))

    def test_tick_marks_a_ready_build_stale_when_a_new_version_arrives(self):
        ready = read_json(FIXTURES / "jobs/ready.json")
        bilingual = next(item for item in ready["artifacts"] if item["role"] == "bilingual_pdf")
        bilingual["quality"] = {**(bilingual.get("quality") or {}), "sourceVersion": "v1"}
        scope = ("synthetic-profile", "synthetic-zotero-instance")
        self.ledger.seed_job(ready, scope)

        def fetch(_day: str):
            return [ArxivEntry(arxiv_id="0000.00001", version="v2", title="New version",
                               abstract="s", authors=("A",),
                               published="2026-12-12T00:00:00Z",
                               updated="2026-12-12T00:00:00Z", primary_category="cs.AI",
                               categories=("cs.AI",), abs_url="https://arxiv.org/abs/0000.00001",
                               pdf_url=None, doi=None)]

        scheduler = Scheduler(self.ledger, ScheduleConfig(time_zone=TZ, enabled=True),
                              fetch=fetch, profile=IssueProfile(profile_id="version-test"),
                              state_path=self.root / "state.json", scope=scope)
        result = scheduler.tick(now=at("2026-12-12"))
        self.assertEqual(len(result["stale"]), 1)
        self.assertTrue(result["stale"][0]["stale"])
        stored = self.ledger.get_job(ready["jobId"])
        self.assertEqual(stored["state"], "degraded")
        self.assertEqual(next(item for item in stored["artifacts"]
                              if item["role"] == "bilingual_pdf")["status"], "stale")


if __name__ == "__main__":
    unittest.main()
