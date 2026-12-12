"""M2-0.2b stage loop.

The runner deliberately depends on injected stage handlers and a writer callback:
the real arXiv/TeX/LibraryWriter adapters can be plugged in without changing the
job transition rules. It never fabricates ``ready``: the writer must return a live
LibraryItemRef and the normal ``build_bilingual`` quality gate still applies.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Mapping, Sequence

from .ledger import Ledger, now

NORMAL_STAGES = (
    "confirming_paper",
    "scaffolding",
    "translating_sections",
    "translating_captions",
    "verifying",
)


class StageFailure(Exception):
    """A stage failed with a stable error code; the runner records state=failed."""

    def __init__(self, code: str, message: str, *, retryable: bool = True):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


class PendingWrite(Exception):
    """The machine work finished but Zotero is not available; keep the Job pending."""

    def __init__(self, reason: str = "other", message: str = "Zotero write is pending"):
        super().__init__(message)
        self.reason = reason
        self.message = message


@dataclass(frozen=True)
class StageOutput:
    next_stage: str
    artifacts: Sequence[dict] | None = None
    pending_reason: str | None = None


StageHandler = Callable[[dict], StageOutput]
Writer = Callable[[dict], dict]


class JobRunner:
    def __init__(
        self,
        ledger: Ledger,
        handlers: Mapping[str, StageHandler],
        writer: Writer,
        *,
        cancel_requested: Callable[[str], bool] | None = None,
        max_steps: int = 12,
        correlation_id: str = "job-runner",
        lease_owner: str | None = None,
        lease_seconds: float = 0.0,
        max_seconds: float | None = None,
    ):
        self.ledger = ledger
        self.handlers = dict(handlers)
        self.writer = writer
        # A durable cancel intent is the default source of truth; callers may still
        # inject their own predicate (tests, alternate UI).
        self.cancel_requested = cancel_requested or ledger.cancel_requested
        self.lease_owner = lease_owner
        self.lease_seconds = lease_seconds
        self.max_seconds = max_seconds
        self.max_steps = max_steps
        self.correlation_id = correlation_id

    def run_next(self, *, job_id: str | None = None) -> dict:
        job = self.ledger.claim_next_job(job_id=job_id)
        if job is None:
            return {"status": "idle", "job": None}
        return self._run(job)

    def resume_write(self, job_id: str, scope: tuple[str, str], *, retry_failed: bool = False) -> dict:
        job = self.ledger.claim_pending_write(job_id, scope, retry_failed=retry_failed)
        if job is None:
            return {"status": "idle", "job": None}
        if self.cancel_requested and self.cancel_requested(job_id):
            return self._cancel(job)
        return self._write(job)

    def _run(self, job: dict) -> dict:
        if self.lease_owner and not self.ledger.acquire_lease(job["jobId"], self.lease_owner,
                                                              self.lease_seconds):
            return {"status": "busy", "job": job, "reason": "lease_held"}
        try:
            return self._steps(job)
        finally:
            if self.lease_owner:
                self.ledger.release_lease(job["jobId"], self.lease_owner)

    def _steps(self, job: dict) -> dict:
        checkpoint = self.ledger.checkpoint(job["jobId"]) or {}
        started = (checkpoint.get("data") or {}).get("startedAt") or now()
        self.ledger.save_checkpoint(job["jobId"], job["stage"], {"startedAt": started})
        for _ in range(self.max_steps):
            if self.max_seconds is not None and self._elapsed(started) > self.max_seconds:
                return self._fail(job, "INTERNAL_ERROR",
                                  f"time budget exceeded ({self.max_seconds:.0f}s)", retryable=False)
            if self.cancel_requested and self.cancel_requested(job["jobId"]):
                return self._cancel(job)
            if self.lease_owner and not self.ledger.heartbeat(job["jobId"], self.lease_owner,
                                                              self.lease_seconds):
                return self._fail(job, "INTERNAL_ERROR", "lease lost before stage boundary",
                                  retryable=True)

            handler = self.handlers.get(job["stage"])
            if handler is None:
                return self._fail(job, "INTERNAL_ERROR", f"没有阶段处理器：{job['stage']}", retryable=False)

            try:
                output = handler(job)
            except PendingWrite as exc:
                return self._pending(job, exc.reason, exc.message)
            except StageFailure as exc:
                return self._fail(job, exc.code, exc.message, retryable=exc.retryable)
            except Exception as exc:  # a handler bug must not leave a running Job
                return self._fail(job, "INTERNAL_ERROR", str(exc), retryable=False)

            self._apply_artifacts(job, output)
            if output.next_stage == "writing":
                return self._write(job)
            if output.next_stage == "pending_write":
                return self._pending(job, output.pending_reason or "other",
                                     "stage requested pending_write")
            if output.next_stage not in {*NORMAL_STAGES, "writing", "pending_write"}:
                return self._fail(job, "INTERNAL_ERROR",
                                  f"非法下一阶段：{output.next_stage}", retryable=False)

            job.update(state="running", stage=output.next_stage, error=None,
                       pendingWriteReason=None, updatedAt=now())
            self.ledger.update_job(job)
            self.ledger.save_checkpoint(job["jobId"], output.next_stage,
                                        {"startedAt": started,
                                         "completedStage": job["stage"]})

        return self._fail(job, "INTERNAL_ERROR", "阶段数超过 max_steps", retryable=False)

    def _write(self, job: dict) -> dict:
        self.ledger.save_checkpoint(job["jobId"], "writing",
                                    {"startedAt": (self.ledger.checkpoint(job["jobId"]) or {})
                                     .get("data", {}).get("startedAt") or now()})
        job.update(state="writing", stage="writing", error=None,
                   pendingWriteReason=None, updatedAt=now())
        self.ledger.update_job(job)
        try:
            result_item = self.writer(job)
        except PendingWrite as exc:
            return self._pending(job, exc.reason, exc.message)
        except StageFailure as exc:
            return self._fail(job, exc.code, exc.message, retryable=exc.retryable)
        except Exception as exc:
            return self._fail(job, "INTERNAL_ERROR", str(exc), retryable=False)

        if not isinstance(result_item, dict):
            return self._fail(job, "INTERNAL_ERROR", "writer 未返回 LibraryItemRef", retryable=False)
        self.ledger.clear_checkpoint(job["jobId"])
        job.update(state="ready", stage="ready", resultItem=result_item, error=None,
                   pendingWriteReason=None, updatedAt=now())
        try:
            self.ledger.update_job(job)
        except Exception as exc:
            # The ready invariant rejected the writer result (for example a missing
            # bilingual quality artifact); record the failure instead of pretending.
            job.update(state="failed", stage="writing",
                       error=self._error("INTERNAL_ERROR", str(exc), False, "writing"),
                       updatedAt=now())
            self.ledger.update_job(job)
            return {"status": "failed", "job": job, "error": job["error"]}
        return {"status": "ready", "job": job}

    def _apply_artifacts(self, job: dict, output: StageOutput) -> None:
        if output.artifacts is not None:
            job["artifacts"] = list(output.artifacts)

    def _pending(self, job: dict, reason: str, message: str) -> dict:
        job.update(state="pending_write", stage="pending_write", pendingWriteReason=reason,
                   error=None, updatedAt=now())
        self.ledger.update_job(job)
        return {"status": "pending_write", "job": job, "reason": reason, "message": message}

    def _cancel(self, job: dict) -> dict:
        job.update(state="cancelled", stage=job["stage"],
                   error=self._error("CANCELLED", "用户取消", False, job["stage"]),
                   updatedAt=now())
        self.ledger.update_job(job)
        self.ledger.clear_cancel(job["jobId"])
        return {"status": "cancelled", "job": job}

    def _fail(self, job: dict, code: str, message: str, *, retryable: bool) -> dict:
        # Keep a resume point at the failing stage so a retry does not replay the
        # stages that already succeeded.
        self.ledger.save_checkpoint(job["jobId"], job["stage"],
                                    {"startedAt": (self.ledger.checkpoint(job["jobId"]) or {})
                                     .get("data", {}).get("startedAt") or now(),
                                     "failedCode": code})
        job.update(state="failed", stage=job["stage"],
                   error=self._error(code, message, retryable, job["stage"]),
                   updatedAt=now())
        self.ledger.update_job(job)
        return {"status": "failed", "job": job, "error": job["error"]}

    @staticmethod
    def _elapsed(started: str) -> float:
        from datetime import datetime

        try:
            began = datetime.fromisoformat(started)
            return (datetime.now(began.tzinfo) - began).total_seconds()
        except (TypeError, ValueError):
            return 0.0

    def _error(self, code: str, message: str, retryable: bool, stage: str) -> dict:
        return {"code": code, "message": message, "retryable": retryable,
                "stage": stage, "correlationId": self.correlation_id}
