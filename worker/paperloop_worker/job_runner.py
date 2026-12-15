"""M2-0.2b stage loop.

The runner deliberately depends on injected stage handlers and a writer callback:
the real arXiv/TeX/LibraryWriter adapters can be plugged in without changing the
job transition rules. It never fabricates ``ready``: the writer must return a live
LibraryItemRef and the normal ``build_bilingual`` quality gate still applies.
"""
from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import Callable, Mapping, Sequence

from .ledger import LeaseLost, Ledger, now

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


class Cancelled(Exception):
    """A handler observed a durable cancel request and stopped a long call."""


@dataclass(frozen=True)
class StageContext:
    """Optional second argument for handlers that want to poll cancellation."""

    job_id: str
    cancel_requested: Callable[[str], bool]

    def cancelled(self) -> bool:
        return bool(self.cancel_requested(self.job_id))

    def check(self) -> None:
        if self.cancelled():
            raise Cancelled(self.job_id)


@dataclass(frozen=True)
class StageOutput:
    next_stage: str
    artifacts: Sequence[dict] | None = None
    pending_reason: str | None = None
    usage: dict | None = None


StageHandler = Callable[..., StageOutput]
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
        max_cost: float | None = None,
        max_tokens: int | None = None,
        max_turns: int | None = None,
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
        self.max_cost = max_cost
        self.max_tokens = max_tokens
        self.max_turns = max_turns
        for name, value in (("max_cost", max_cost), ("max_tokens", max_tokens),
                            ("max_turns", max_turns)):
            if value is not None and value < 0:
                raise ValueError(f"{name} must not be negative")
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
        try:
            self.ledger.save_checkpoint(job["jobId"], job["stage"], {"startedAt": started},
                                        lease_owner=self.lease_owner)
        except LeaseLost:
            return self._lease_lost(job, "lease_lost_before_stage")
        for _ in range(self.max_steps):
            if self.max_seconds is not None and self._elapsed(started) > self.max_seconds:
                return self._fail(job, "BUDGET_EXCEEDED",
                                  f"time budget exceeded ({self.max_seconds:.0f}s)", retryable=False)
            if self.cancel_requested and self.cancel_requested(job["jobId"]):
                return self._cancel(job)
            usage = self._usage(job)
            if self.max_turns is not None and int(usage.get("turns") or 0) >= self.max_turns:
                return self._fail(job, "BUDGET_EXCEEDED",
                                  f"turn budget exceeded ({self.max_turns})", retryable=False)
            if self.lease_owner and not self.ledger.heartbeat(job["jobId"], self.lease_owner,
                                                              self.lease_seconds):
                return self._lease_lost(job, "lease_lost_before_stage")

            handler = self.handlers.get(job["stage"])
            if handler is None:
                return self._fail(job, "INTERNAL_ERROR", f"没有阶段处理器：{job['stage']}", retryable=False)

            context = StageContext(job["jobId"], self.cancel_requested)
            try:
                output = self._invoke(handler, job, context)
            except Cancelled:
                return self._cancel(job)
            except PendingWrite as exc:
                return self._pending(job, exc.reason, exc.message)
            except StageFailure as exc:
                return self._fail(job, exc.code, exc.message, retryable=exc.retryable)
            except Exception as exc:  # a handler bug must not leave a running Job
                return self._fail(job, "INTERNAL_ERROR", str(exc), retryable=False)

            usage = self._merge_usage(job, getattr(output, "usage", None))
            job["cost"] = usage
            budget = self._budget_message(usage)
            if budget:
                return self._fail(job, "BUDGET_EXCEEDED", budget, retryable=False)

            previous_stage = job["stage"]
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
            if not self._persist(job):
                return self._lease_lost(job, "lease_lost_after_stage")
            try:
                self.ledger.save_checkpoint(job["jobId"], output.next_stage,
                                            {"startedAt": started,
                                             "completedStage": previous_stage},
                                            lease_owner=self.lease_owner)
            except LeaseLost:
                return self._lease_lost(job, "lease_lost_checkpoint")

        return self._fail(job, "INTERNAL_ERROR", "阶段数超过 max_steps", retryable=False)

    def _write(self, job: dict) -> dict:
        usage = self._usage(job)
        budget = self._budget_message(usage)
        if budget:
            return self._fail(job, "BUDGET_EXCEEDED", budget, retryable=False)
        started = ((self.ledger.checkpoint(job["jobId"]) or {}).get("data", {}).get("startedAt")
                   or now())
        try:
            self.ledger.save_checkpoint(job["jobId"], "writing", {"startedAt": started},
                                        lease_owner=self.lease_owner)
        except LeaseLost:
            return self._lease_lost(job, "lease_lost_before_write")
        job.update(state="writing", stage="writing", error=None,
                   pendingWriteReason=None, updatedAt=now())
        if not self._persist(job):
            return self._lease_lost(job, "lease_lost_before_write")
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
        try:
            self.ledger.clear_checkpoint(job["jobId"], lease_owner=self.lease_owner)
        except LeaseLost:
            return self._lease_lost(job, "lease_lost_after_write")
        job.update(state="ready", stage="ready", resultItem=result_item, error=None,
                   pendingWriteReason=None, updatedAt=now())
        try:
            persisted = self._persist(job)
        except Exception as exc:
            # The ready invariant rejected the writer result (for example a missing
            # bilingual quality artifact); record the failure instead of pretending.
            job.update(state="failed", stage="writing",
                       error=self._error("INTERNAL_ERROR", str(exc), False, "writing"),
                       updatedAt=now())
            self._persist(job)
            return {"status": "failed", "job": job, "error": job["error"]}
        if not persisted:
            return self._lease_lost(job, "lease_lost_after_write")
        return {"status": "ready", "job": job}

    def _apply_artifacts(self, job: dict, output: StageOutput) -> None:
        if output.artifacts is not None:
            job["artifacts"] = list(output.artifacts)

    def _pending(self, job: dict, reason: str, message: str) -> dict:
        job.update(state="pending_write", stage="pending_write", pendingWriteReason=reason,
                   error=None, updatedAt=now())
        if not self._persist(job):
            return self._lease_lost(job, "lease_lost_before_pending")
        return {"status": "pending_write", "job": job, "reason": reason, "message": message}

    def _cancel(self, job: dict) -> dict:
        job.update(state="cancelled", stage=job["stage"],
                   error=self._error("CANCELLED", "用户取消", False, job["stage"]),
                   updatedAt=now())
        if not self._persist(job):
            return self._lease_lost(job, "lease_lost_before_cancel")
        self.ledger.clear_cancel(job["jobId"])
        return {"status": "cancelled", "job": job}

    def _fail(self, job: dict, code: str, message: str, *, retryable: bool) -> dict:
        # Keep a resume point at the failing stage so a retry does not replay the
        # stages that already succeeded.
        try:
            self.ledger.save_checkpoint(job["jobId"], job["stage"],
                                        {"startedAt": (self.ledger.checkpoint(job["jobId"]) or {})
                                         .get("data", {}).get("startedAt") or now(),
                                         "failedCode": code},
                                        lease_owner=self.lease_owner)
        except LeaseLost:
            return self._lease_lost(job, "lease_lost_before_fail")
        job.update(state="failed", stage=job["stage"],
                   error=self._error(code, message, retryable, job["stage"]),
                   updatedAt=now())
        if not self._persist(job):
            return self._lease_lost(job, "lease_lost_before_fail")
        return {"status": "failed", "job": job, "error": job["error"]}

    def _persist(self, job: dict) -> bool:
        try:
            if self.lease_owner:
                self.ledger.update_job(job, lease_owner=self.lease_owner)
            else:
                self.ledger.update_job(job)
            return True
        except LeaseLost:
            return False

    @staticmethod
    def _lease_lost(job: dict, reason: str) -> dict:
        return {"status": "lease_lost", "job": job, "reason": reason}

    @staticmethod
    def _invoke(handler: StageHandler, job: dict, context: StageContext) -> StageOutput:
        try:
            parameters = inspect.signature(handler).parameters.values()
        except (TypeError, ValueError):
            return handler(job)
        positional = [item for item in parameters
                      if item.kind in (item.POSITIONAL_ONLY, item.POSITIONAL_OR_KEYWORD)]
        if len(positional) >= 2:
            return handler(job, context)
        return handler(job)

    @staticmethod
    def _usage(job: dict) -> dict:
        value = job.get("cost")
        return dict(value) if isinstance(value, dict) else {}

    @classmethod
    def _merge_usage(cls, job: dict, delta: dict | None) -> dict:
        merged = cls._usage(job)
        for key, value in (delta or {}).items():
            if key in {"tokens", "cost", "calls", "seconds"}:
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    merged[key] = merged.get(key, 0) + value
            elif key == "currency":
                merged[key] = value
        merged["turns"] = int(merged.get("turns") or 0) + 1
        return merged

    def _budget_message(self, usage: dict) -> str | None:
        if self.max_tokens is not None:
            tokens = usage.get("tokens") or 0
            if isinstance(tokens, (int, float)) and tokens > self.max_tokens:
                return f"token budget exceeded ({tokens:g} > {self.max_tokens})"
        if self.max_cost is not None:
            cost = usage.get("cost")
            if isinstance(cost, (int, float)) and cost > self.max_cost:
                return f"cost budget exceeded ({cost:g} > {self.max_cost:g})"
        return None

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
