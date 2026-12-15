"""Regular Worker runtime: daemon loop, single-instance lock and JSONL status.

The daily scheduler is still **off by default**. The runtime therefore always does
two things per cycle:

* poll the File Bridge so commands are acknowledged even when scheduling is off;
* flush pending writes, so queued work is not silently stranded by a disabled timer.

Enabling scheduled issue creation requires an explicit ``ScheduleConfig(enabled=True)``
from the caller (the CLI exposes ``--enable-schedule``). A second process for the same
Bridge root is refused by an OS-level lock, and a crashed cycle leaves the outbox in
place for replay instead of pretending the ACK was written.
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from uuid import uuid4
from pathlib import Path
from typing import Callable

from .bridge import Bridge, atomic_json
from .contracts import VERSION
from .scheduler import Scheduler

Clock = Callable[[], datetime]

# A failure that no other paper can fix: trying the next candidate would only
# burn time or tokens, so the runtime reports it instead of falling back.
NON_FALLBACK_ERROR_CODES = frozenset({
    "ENV_DEPENDENCY_MISSING", "CONTRACT_MISMATCH", "BUDGET_EXCEEDED", "CANCELLED",
})


class RuntimeBusy(RuntimeError):
    """Another Worker runtime already owns this Bridge root."""

    def __init__(self, lock_path: Path, holder: str | None):
        self.lock_path = lock_path
        self.holder = holder
        detail = f" (holder pid {holder})" if holder else ""
        super().__init__(f"Worker runtime already running for {lock_path}{detail}")


class InstanceLock:
    """Non-blocking OS file lock plus a separate owner file for diagnostics."""

    def __init__(self, path: Path):
        self.path = path
        self.owner_path = path.with_name(path.name + ".owner")
        self._file = None
        self._acquired = False
        self._holder: str | None = None

    def acquire(self) -> bool:
        if self._acquired:
            return True
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._file = open(self.path, "a+b")
        try:
            self._file.seek(0, os.SEEK_END)
            if self._file.tell() == 0:
                self._file.write(b"0")
                self._file.flush()
            self._file.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self._file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self._file.close()
            self._file = None
            return False
        self._acquired = True
        self._holder = str(os.getpid())
        try:
            self.owner_path.write_text(self._holder + "\n", encoding="ascii")
        except OSError:
            pass
        return True

    def release(self) -> None:
        if not self._acquired or self._file is None:
            return
        try:
            self._file.seek(0)
            try:
                self.owner_path.unlink(missing_ok=True)
            except OSError:
                pass
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self._file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._file.fileno(), fcntl.LOCK_UN)
        finally:
            self._file.close()
            self._file = None
            self._acquired = False
            self._holder = None

    def holder(self) -> str | None:
        if self._holder:
            return self._holder
        try:
            raw = self.owner_path.read_text(encoding="ascii", errors="ignore").strip()
        except OSError:
            return None
        return raw or None

    def __enter__(self) -> "InstanceLock":
        if not self.acquire():
            raise RuntimeBusy(self.path, self.holder())
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()


class WorkerRuntime:
    """One loop that polls Bridge commands, ticks the scheduler and flushes writes."""

    def __init__(
        self,
        scheduler: Scheduler,
        bridge: Bridge,
        *,
        lock_path: Path,
        status_path: Path | None = None,
        log_path: Path | None = None,
        interval: float = 300.0,
        stop_event: threading.Event | None = None,
        now: Clock | None = None,
        max_ticks: int | None = None,
        build: Callable[[str, tuple[str, str]], dict] | None = None,
        max_builds: int = 1,
        auto_select: Callable[[dict], list[dict]] | None = None,
        auto_select_action: str = "build_bilingual",
        fallback_select: Callable[[str], list[dict]] | None = None,
        max_fallbacks: int = 0,
    ):
        if interval < 0:
            raise ValueError("interval must not be negative")
        if max_fallbacks < 0:
            raise ValueError("max_fallbacks must not be negative")
        self.scheduler = scheduler
        self.bridge = bridge
        self.lock_path = lock_path
        self.status_path = status_path
        self.log_path = log_path
        self.interval = interval
        self.stop_event = stop_event or threading.Event()
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.max_ticks = max_ticks
        self.build = build
        self.max_builds = max_builds
        self.auto_select = auto_select
        self.auto_select_action = auto_select_action
        self.fallback_select = fallback_select
        self.max_fallbacks = max_fallbacks
        self.lock = InstanceLock(lock_path)
        self.ticks = 0
        self.started_at: str | None = None
        self.last_result: dict | None = None

    @staticmethod
    def _iso(value: datetime) -> str:
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()

    def _write_status(self, status: str, **extra) -> None:
        if self.status_path is None:
            return
        payload = {
            "status": status,
            "pid": os.getpid(),
            "startedAt": self.started_at,
            "updatedAt": self._iso(self.now()),
            "ticks": self.ticks,
            "intervalSeconds": self.interval,
            "lockPath": str(self.lock_path),
            "lastResult": self.last_result,
            **extra,
        }
        atomic_json(self.status_path, payload)

    def _select_command(self, pick: dict, at: datetime) -> dict:
        """Command envelope for one auto-selected candidate (idempotent per issue)."""
        return {
            "contractVersion": VERSION,
            "requestId": f"req-auto-{uuid4().hex[:12]}",
            "correlationId": "daily-auto",
            "producer": "paperloop-worker/auto-select",
            "occurredAt": self._iso(at),
            "name": "select.submit",
            "idempotencyKey": f"auto:{pick['issueId']}:{pick['candidateId']}",
            "profileId": self.scheduler.scope[0],
            "serverId": self.scheduler.scope[1],
            "payload": {"candidateIds": [pick["candidateId"]],
                        "issueId": pick["issueId"],
                        "action": self.auto_select_action,
                        "options": {}},
        }

    def _append_log(self, record: dict) -> None:
        if self.log_path is None:
            return
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")

    @staticmethod
    def _ack_summary(acks: list[dict]) -> list[dict]:
        return [{"requestId": ack.get("requestId"), "status": ack.get("status"),
                 "duplicate": bool(ack.get("duplicate"))} for ack in acks]

    def step(self) -> dict:
        """One cycle: recover crashed Jobs, ACK commands, tick, build, flush."""
        at = self.now()
        reclaimed = self.scheduler.ledger.reclaim_expired()
        acks = self.bridge.poll()
        tick = self.scheduler.tick(now=at)
        if tick.get("status") == "disabled":
            # A disabled timer must not strand pending writes: flush on every cycle.
            tick["flush"] = self.scheduler.flush_pending()
        if self.auto_select is not None and tick.get("created"):
            picks = self.auto_select(tick) or []
            if picks:
                for pick in picks:
                    self.bridge.submit(self._select_command(pick, at))
                acks = self.bridge.poll()
                tick["autoSelect"] = {"candidateIds": [pick["candidateId"] for pick in picks],
                                      "acks": self._ack_summary(acks)}
        built: list[dict] = []
        failures: list[dict] = []
        fallbacks: list[dict] = []
        budget_exceeded = False
        if self.build is not None:
            queue = list(self.scheduler.ledger.queued_jobs(self.scheduler.scope,
                                                           limit=self.max_builds))
            attempted: set[str] = set()
            fallback_left = self.max_fallbacks
            while queue and not budget_exceeded:
                job_id = queue.pop(0)
                if job_id in attempted:
                    continue
                attempted.add(job_id)
                outcome = self.build(job_id, self.scheduler.scope) or {}
                built.append({"jobId": job_id, "status": outcome.get("status"),
                              "reason": outcome.get("reason")})
                job = self.scheduler.ledger.get_job(job_id) or {}
                if job.get("state") != "failed":
                    continue
                error = job.get("error") or {}
                code = error.get("code")
                failure = {
                    "jobId": job_id, "candidateId": job.get("candidateId"),
                    "issueId": job.get("issueId"), "code": code,
                    "message": error.get("message"), "retryable": error.get("retryable"),
                    "stage": error.get("stage"),
                }
                failures.append(failure)
                fallback_candidate = None
                if (self.fallback_select is not None and fallback_left > 0
                        and code not in NON_FALLBACK_ERROR_CODES and job.get("issueId")):
                    picks = self.fallback_select(job["issueId"]) or []
                    pick = picks[0] if picks else None
                    if pick:
                        self.bridge.submit(self._select_command(pick, at))
                        fallback_acks = self._ack_summary(self.bridge.poll())
                        idem = f"auto:{pick['issueId']}:{pick['candidateId']}"
                        next_job = self.scheduler.ledger.find_job(
                            self.scheduler.scope, pick["candidateId"], idem)
                        if next_job is not None:
                            fallback_left -= 1
                            fallback_candidate = pick["candidateId"]
                            fallbacks.append({"fromJobId": job_id,
                                              "candidateId": pick["candidateId"],
                                              "jobId": next_job["jobId"],
                                              "acks": fallback_acks})
                            queue.append(next_job["jobId"])
                # The UI shows failed Jobs from the snapshot; this event makes the
                # failure explicit for event consumers without changing state.
                self.scheduler.ledger.emit("job.failed", {
                    **failure, "fallbackCandidateId": fallback_candidate})
                if code == "BUDGET_EXCEEDED":
                    budget_exceeded = True
        if built:
            # A build that finished leaves a pending write; write it in the same cycle.
            tick["build"] = built
            tick["flushAfterBuild"] = self.scheduler.flush_pending()
        if failures:
            tick["buildFailures"] = failures
        if fallbacks:
            tick["fallbacks"] = fallbacks
        if budget_exceeded:
            tick["budgetExceeded"] = True
        if reclaimed:
            tick["reclaimed"] = reclaimed
        self.bridge.publish()
        self.ticks += 1
        self.last_result = {"at": self._iso(at), "acks": self._ack_summary(acks), "tick": tick}
        self._write_status("running")
        self._append_log({"event": "tick", **self.last_result})
        return self.last_result

    def run(self) -> dict:
        if not self.lock.acquire():
            raise RuntimeBusy(self.lock_path, self.lock.holder())
        self.started_at = self._iso(self.now())
        try:
            self._write_status("starting")
            self._append_log({"event": "start", "pid": os.getpid(),
                              "startedAt": self.started_at, "intervalSeconds": self.interval})
            if self.max_ticks is not None and self.max_ticks <= 0:
                self._write_status("stopped", reason="max_ticks")
                return {"status": "stopped", "ticks": self.ticks, "reason": "max_ticks"}
            while not self.stop_event.is_set():
                self.step()
                if self.max_ticks is not None and self.ticks >= self.max_ticks:
                    break
                if self.stop_event.wait(self.interval):
                    break
            reason = "signal" if self.stop_event.is_set() else "max_ticks"
            self._write_status("stopped", reason=reason)
            self._append_log({"event": "stop", "reason": reason, "ticks": self.ticks})
            return {"status": "stopped", "ticks": self.ticks, "reason": reason,
                    "lastResult": self.last_result}
        except BaseException as exc:
            self._write_status("failed", error=f"{type(exc).__name__}: {exc}")
            self._append_log({"event": "failed", "error": f"{type(exc).__name__}: {exc}",
                              "ticks": self.ticks})
            raise
        finally:
            self.lock.release()
