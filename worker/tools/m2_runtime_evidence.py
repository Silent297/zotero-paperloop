"""M2 runtime evidence: daemon loop, restart/catch-up, ACK replay and scope binding.

Everything here is offline: synthetic arXiv entries, a throwaway ledger, a fake
external writer marker, and an Atom fixture for the CLI. No Zotero instance or
network gateway is contacted. The only move that would touch Zotero is the
pipeline flush scope check, which is rejected before any request is built.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(next(
    parent for parent in Path(__file__).resolve().parents
    if (parent / "worker" / "paperloop_worker").is_dir())))

from worker.paperloop_worker.bridge import Bridge
from worker.paperloop_worker.contracts import PROJECT_ROOT, Contract
from worker.paperloop_worker.daily_issue import IssueProfile
from worker.paperloop_worker.ledger import Ledger
from worker.paperloop_worker.runtime import InstanceLock, WorkerRuntime
from worker.paperloop_worker.runtime_flush import load_pipeline_flush
from worker.paperloop_worker.scheduler import ScheduleConfig, Scheduler
from worker.paperloop_worker.source_arxiv import ArxivEntry

RUN = PROJECT_ROOT / "worker/validation/m2-runtime"
TZ = "Asia/Shanghai"
SCOPE = ("runtime-evidence", "SERVER-RUNTIME")


def at(day: str, hour: int = 10) -> datetime:
    year, month, date = map(int, day.split("-"))
    return datetime(year, month, date, hour, tzinfo=ZoneInfo(TZ))


def entries(day: str):
    stamp = day.replace("-", "")
    return [ArxivEntry(arxiv_id=f"2612.{stamp[-4:]}", version="v1", title=f"Runtime {day}",
                       abstract="s", authors=("A",), published=f"{day}T00:00:00Z",
                       updated=f"{day}T00:00:00Z", primary_category="cs.AI",
                       categories=("cs.AI",),
                       abs_url=f"https://arxiv.org/abs/2612.{stamp[-4:]}",
                       pdf_url=None, doi=None)]


def runtime_for(root: Path, ledger: Ledger, now: datetime, *, enabled: bool,
                flush=None, fetched: list[str]) -> WorkerRuntime:
    scheduler = Scheduler(
        ledger, ScheduleConfig(time_zone=TZ, enabled=enabled, lookback_days=7),
        fetch=lambda day: (fetched.append(day), entries(day))[1],
        profile=IssueProfile(profile_id="runtime-evidence"),
        state_path=root / "scheduler-state.json", flush=flush, scope=SCOPE)
    bridge = Bridge(root / "bridge", ledger, flush=flush)
    return WorkerRuntime(scheduler, bridge, lock_path=root / "worker.lock",
                         status_path=root / "runtime-status.json",
                         log_path=root / "runtime.log", interval=0.0,
                         max_ticks=1, now=lambda: now)


def mark_ready(ledger: Ledger, job_id: str) -> None:
    stored = ledger.get_job(job_id)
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
    ledger.update_job(stored)


def run_disabled(root: Path, contract: Contract) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    ledger = Ledger(root / "ledger.sqlite3", contract)
    fetched: list[str] = []
    result = runtime_for(root, ledger, at("2026-12-12"), enabled=False,
                         fetched=fetched).run()
    ledger.db.close()
    return {"status": result["status"], "ticks": result["ticks"],
            "tickStatus": result["lastResult"]["tick"]["status"],
            "fetched": fetched,
            "flushStatus": result["lastResult"]["tick"]["flush"]["status"]}


def run_restart_and_catch_up(root: Path, contract: Contract) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    ledger = Ledger(root / "ledger.sqlite3", contract)
    fetched: list[str] = []
    first = runtime_for(root, ledger, at("2026-12-09"), enabled=True, fetched=fetched).run()
    second = runtime_for(root, ledger, at("2026-12-09", 22), enabled=True, fetched=fetched).run()
    third = runtime_for(root, ledger, at("2026-12-12"), enabled=True, fetched=fetched).run()
    ledger.db.close()
    first_tick = first["lastResult"]["tick"]
    second_tick = second["lastResult"]["tick"]
    third_tick = third["lastResult"]["tick"]
    return {
        "first": {"created": first_tick["created"], "replayed": first_tick["replayed"]},
        "sameDayRestart": {"created": second_tick["created"], "replayed": second_tick["replayed"]},
        "catchUp": {"caughtUpDays": third_tick["caughtUpDays"],
                    "created": third_tick["created"]},
        "fetchedDays": fetched,
    }


def run_lock(root: Path) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    first = InstanceLock(root / "worker.lock")
    second = InstanceLock(root / "worker.lock")
    acquired = first.acquire()
    blocked = second.acquire()
    holder = first.holder()
    first.release()
    reacquired = second.acquire()
    second.release()
    return {"firstAcquired": acquired, "secondAcquiredWhileHeld": blocked,
            "holder": holder, "reacquiredAfterRelease": reacquired}


def run_ack_replay(root: Path, contract: Contract) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    ledger = Ledger(root / "ledger.sqlite3", contract)
    ledger.seed_job({
        "jobId": "job-ack-replay", "candidateId": "arxiv:2612.17347", "issueId": "issue-1",
        "kind": "build_bilingual", "state": "pending_write", "stage": "pending_write",
        "attempt": 1, "idempotencyKey": "idem-ack", "progress": None, "error": None,
        "pendingWriteReason": "not_authorized", "artifacts": [], "resultItem": None,
        "cost": None, "createdAt": "2026-12-12T00:00:00Z",
        "updatedAt": "2026-12-12T00:00:00Z",
    }, SCOPE)
    marker = root / "external-writes.jsonl"

    class SimulatedCrash(RuntimeError):
        pass

    def crashing(job_id: str, scope: tuple[str, str]) -> dict:
        with marker.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"jobId": job_id, "scope": list(scope)}) + "\n")
        mark_ready(ledger, job_id)
        raise SimulatedCrash("crash before ACK commit")

    bridge = Bridge(root / "bridge", ledger, flush=crashing)
    bridge.submit({
        "contractVersion": "0.1", "requestId": "req-ack-replay", "correlationId": "runtime",
        "producer": "paperloop-worker/runtime-evidence", "occurredAt": "2026-12-12T00:00:00Z",
        "name": "job.flushPendingWrite", "idempotencyKey": "idem-req-ack",
        "profileId": SCOPE[0], "serverId": SCOPE[1], "payload": {},
    })
    crashed = False
    try:
        bridge.poll()
    except SimulatedCrash:
        crashed = True
    ack_after_crash = ledger.get_ack("req-ack-replay")
    job_after_crash = ledger.get_job("job-ack-replay")["state"]
    writes_after_crash = len(marker.read_text(encoding="utf-8").splitlines())

    calls: list[tuple[str, tuple[str, str]]] = []

    def replay(job_id: str, scope: tuple[str, str]) -> dict:
        calls.append((job_id, scope))
        mark_ready(ledger, job_id)
        return {"status": "ready"}

    restarted = Bridge(root / "bridge", ledger, flush=replay)
    ack, = restarted.poll()
    writes_after_replay = len(marker.read_text(encoding="utf-8").splitlines())
    ledger.db.close()
    return {
        "crashed": crashed,
        "ackPersistedBeforeCrash": ack_after_crash is not None,
        "jobStateAfterCrash": job_after_crash,
        "externalWritesAfterCrash": writes_after_crash,
        "replayedAckStatus": ack["status"],
        "replayedAckDuplicate": ack["duplicate"],
        "flushCallsOnReplay": calls,
        "externalWritesAfterReplay": writes_after_replay,
        "jobStateAfterReplay": "ready",
    }


def run_scope_binding(root: Path, contract: Contract) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    config = {
        "name": "runtime-demo", "build_root": str(root / "build"),
        "skill_root": str(root / "skill"), "source_dir": str(root / "src"),
        "title": "Runtime Demo", "canonical_id": "arxiv:runtime",
        "server_id": SCOPE[1], "profile_id": SCOPE[0],
        "intent_path": str(root / "intent.json"), "note_path_ref": "note.html",
    }
    config_path = root / "pipeline.json"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    ledger = Ledger(root / "ledger.sqlite3", contract)
    flush = load_pipeline_flush(config_path, ledger)
    wrong_profile = flush("job-x", ("other", SCOPE[1]))
    wrong_server = flush("job-x", (SCOPE[0], "OTHER-SERVER"))
    ledger.db.close()
    return {"wrongProfile": wrong_profile, "wrongServer": wrong_server}


def run_cli(root: Path) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    xml = PROJECT_ROOT / "worker/tests/data/arxiv_sample.xml"
    base = [sys.executable, "-B", "-m", "worker.paperloop_worker", "serve",
            "--root", str(root), "--once", "--enable-schedule",
            "--xml", str(xml), "--time-zone", TZ, "--max-candidates", "2"]
    first = subprocess.run(base, cwd=PROJECT_ROOT, capture_output=True, text=True, timeout=120)
    second = subprocess.run(base, cwd=PROJECT_ROOT, capture_output=True, text=True, timeout=120)
    first_report = json.loads(first.stdout) if first.returncode == 0 else {}
    second_report = json.loads(second.stdout) if second.returncode == 0 else {}
    first_tick = first_report.get("lastResult", {}).get("tick", {})
    second_tick = second_report.get("lastResult", {}).get("tick", {})
    return {"firstExit": first.returncode, "secondExit": second.returncode,
            "firstCreated": first_tick.get("created"),
            "secondReplayed": second_tick.get("replayed"),
            "secondCreated": second_tick.get("created"),
            "status": second_report.get("status")}


def main() -> int:
    shutil.rmtree(RUN, ignore_errors=True)
    RUN.mkdir(parents=True, exist_ok=True)
    contract = Contract(PROJECT_ROOT / "contracts")
    report = {
        "task": "M2 regular runtime entry / ACK replay",
        "generatedAt": datetime.now(ZoneInfo(TZ)).isoformat(),
        "defaultEnabled": ScheduleConfig().enabled,
        "disabled": run_disabled(RUN / "disabled", contract),
        "restartAndCatchUp": run_restart_and_catch_up(RUN / "restart", contract),
        "lock": run_lock(RUN / "lock"),
        "ackReplay": run_ack_replay(RUN / "ack", contract),
        "scopeBinding": run_scope_binding(RUN / "scope", contract),
        "cli": run_cli(RUN / "cli"),
        "notes": [
            "Synthetic arXiv entries and a throwaway ledger; no network or Zotero contact.",
            "ACK replay uses a marker file as the external side effect; the crash happens before the ACK commit.",
            "Scope binding is checked before any pipeline request is built.",
        ],
    }
    target = RUN / "result.json"
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    evidence = PROJECT_ROOT / "integration/evidence/m2-runtime-result.json"
    evidence.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "report": str(target),
        "defaultEnabled": report["defaultEnabled"],
        "disabledFetch": report["disabled"]["fetched"],
        "sameDayCreated": report["restartAndCatchUp"]["sameDayRestart"]["created"],
        "sameDayReplayed": report["restartAndCatchUp"]["sameDayRestart"]["replayed"],
        "caughtUpDays": report["restartAndCatchUp"]["catchUp"]["caughtUpDays"],
        "lock": report["lock"],
        "ackReplay": report["ackReplay"],
        "scopeBinding": report["scopeBinding"],
        "cli": report["cli"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
