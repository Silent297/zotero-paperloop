"""Single-writer file Bridge for the v0.1 command, snapshot and event envelopes."""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path
from typing import Callable
from uuid import uuid4

from .contracts import ContractError, PRODUCER, VERSION, file_id, json_text, read_json
from .ledger import Ledger, now


def atomic_json(path: Path, value: object, *, exclusive: bool = False) -> None:
    """Publish a complete JSON file without exposing a partially written name."""
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = (json_text(value) + "\n").encode("utf-8")
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False) as file:
        temp = Path(file.name)
        try:
            file.write(encoded)
            file.flush()
            os.fsync(file.fileno())
            file.close()
            if exclusive:
                if os.name == "nt":
                    os.rename(temp, path)
                else:
                    # POSIX rename replaces existing files. Link preserves the immutable outbox name.
                    os.link(temp, path)
            else:
                os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def read_events(root: Path, since: int, contract) -> list[dict]:
    """Read hints in sequence order, skipping duplicates and entries covered by the cursor."""
    selected = {}
    for path in sorted((root / "events").glob("*.json")):
        event = read_json(path)
        contract.validate("Event", event)
        if event["seq"] <= since:
            continue
        previous = selected.setdefault(event["seq"], event)
        if previous != event:
            raise ContractError("Conflicting event sequence; reconcile with snapshot")
    return [selected[seq] for seq in sorted(selected)]


class Bridge:
    def __init__(self, root: Path, ledger: Ledger, *, flush: Callable[[str, tuple[str, str]], dict] | None = None):
        self.root = root
        self.ledger = ledger
        # A flush callback is the only thing that may report a pending write as
        # written; without it the command lists the queue and says so.
        self.flush = flush
        self.outbox = root / "commands" / "outbox"
        self.ack_dir = root / "commands" / "ack"
        self.events_dir = root / "events"
        self.snapshot_path = root / "snapshots" / "latest.json"
        for path in (self.outbox, self.ack_dir, self.events_dir, self.snapshot_path.parent):
            path.mkdir(parents=True, exist_ok=True)

    def submit(self, command: dict) -> Path:
        """Producer helper for the headless demo and tests."""
        self.ledger.contract.validate("Command", command)
        request_id = command["requestId"]
        if not file_id(request_id):
            raise ContractError("requestId cannot be used as a Bridge filename")
        path = self.outbox / f"{request_id}.json"
        try:
            atomic_json(path, command, exclusive=True)
        except FileExistsError:
            if read_json(path) != command:
                raise ContractError("The outbox already has a different immutable request") from None
        return path

    def poll(self) -> list[dict]:
        acks = [self._ingest(path) for path in sorted(self.outbox.glob("*.json")) if path.is_file()]
        self.publish()
        return acks

    def _ingest(self, path: Path) -> dict:
        safe_name = file_id(path.stem)
        request_id = path.stem if safe_name else f"_invalid-{hashlib.sha256(path.name.encode()).hexdigest()}"
        with self.ledger.transaction():
            previous = self.ledger.get_ack(request_id)
            if previous:
                self.ledger.mark_duplicate(request_id)
                return {**previous, "duplicate": True}
            correlation_id = request_id
            ack = {"contractVersion": VERSION, "requestId": request_id, "producer": PRODUCER,
                   "occurredAt": now(), "status": "completed", "duplicate": False, "payload": None, "error": None}
            self.ledger.db.execute("SAVEPOINT dispatch")
            try:
                if not safe_name or path.is_symlink():
                    raise ContractError("Outbox command must have a safe filename and be a regular file")
                command = read_json(path)
                if isinstance(command, dict) and isinstance(command.get("correlationId"), str):
                    correlation_id = command["correlationId"]
                self.ledger.contract.validate("Command", command)
                if command["requestId"] != request_id:
                    raise ContractError("requestId must match the outbox filename")
                ack["payload"] = self._dispatch(command)
            except ContractError as exc:
                self.ledger.db.execute("ROLLBACK TO dispatch")
                ack.update(status="rejected", error={
                    "code": "CONTRACT_MISMATCH", "message": str(exc), "retryable": False,
                    "stage": None, "correlationId": correlation_id,
                })
            self.ledger.db.execute("RELEASE dispatch")
            ack["correlationId"] = correlation_id
            self.ledger.contract.validate("Ack", ack)
            self.ledger.save_ack(request_id, ack)
            return ack

    def _dispatch(self, command: dict) -> dict:
        scope = (command.get("profileId") or "", command.get("serverId") or "")
        name = command["name"]
        payload = command["payload"]
        if name == "select.submit":
            return self._select(scope, command)
        if name == "write.complete":
            return self._complete_write(scope, command)
        if name == "job.cancel":
            job_id = payload.get("jobId")
            if not isinstance(job_id, str) or not job_id:
                raise ContractError("job.cancel requires a non-empty jobId")
            if not self.ledger.request_cancel(job_id, by=payload.get("by")):
                raise ContractError("job.cancel targets an unknown Job")
            return {"jobId": job_id, "cancelRequested": True}
        if name == "job.retry":
            job_id = payload.get("jobId")
            if not isinstance(job_id, str) or not job_id:
                raise ContractError("job.retry requires a non-empty jobId")
            max_attempts = payload.get("maxAttempts", 3)
            if not isinstance(max_attempts, int) or isinstance(max_attempts, bool) or max_attempts < 1:
                raise ContractError("maxAttempts must be a positive integer")
            return self.ledger.retry(job_id, max_attempts=max_attempts)
        if name == "feedback.submit":
            feedback = dict(payload)
            # Profile changes are outside the feedback submit operation.
            feedback["appliedToProfile"] = False
            idem = self._idempotency_key(command)
            if feedback.get("idempotencyKey", idem) != idem:
                raise ContractError("Feedback idempotencyKey must match the command")
            feedback["idempotencyKey"] = idem
            return {"feedbackId": self.ledger.record_feedback(feedback, scope)}
        if name in {"reading.enqueue", "reading.dequeue"}:
            kind, target, note = self._reading_target(payload)
            if name == "reading.enqueue":
                outcome = self.ledger.enqueue_reading(kind, target, note=note)
                return {"kind": kind, "target": target,
                        "position": outcome["position"], "added": outcome["added"]}
            return {"kind": kind, "target": target,
                    "removed": self.ledger.dequeue_reading(kind, target)}
        if name in {"health.kick", "job.flushPendingWrite"}:
            job_id = payload.get("jobId")
            if job_id is not None and (not isinstance(job_id, str) or not job_id):
                raise ContractError("jobId must be a non-empty string")
            pending = self.ledger.pending_jobs(scope, job_id)
            if self.flush is None:
                return {"pendingJobIds": pending, "flushed": [], "remaining": pending,
                        "reason": "flush_not_configured"}
            flushed, failed = [], []
            for pending_id in pending:
                outcome = self.flush(pending_id, scope) or {}
                entry = {"jobId": pending_id, "status": outcome.get("status"),
                         "reason": outcome.get("reason")}
                (flushed if outcome.get("status") == "ready" else failed).append(entry)
            return {"pendingJobIds": pending, "flushed": flushed, "failed": failed,
                    "remaining": self.ledger.pending_jobs(scope, job_id), "reason": None}
        raise ContractError("Command is unsupported by the M0 Worker")

    @staticmethod
    def _reading_target(payload: dict) -> tuple[str, str, str | None]:
        kind = payload.get("kind")
        if kind not in {"candidate", "item", "job", "issue"}:
            raise ContractError("reading command requires kind candidate/item/job/issue")
        target = payload.get("target")
        if not isinstance(target, str) or not target:
            raise ContractError("reading command requires a non-empty target")
        note = payload.get("note")
        if note is not None and not isinstance(note, str):
            raise ContractError("reading note must be a string or null")
        return kind, target, note

    @staticmethod
    def _idempotency_key(command: dict) -> str:
        key = command.get("idempotencyKey")
        if not key or not key.strip():
            raise ContractError("Command requires a non-empty idempotencyKey")
        return key

    def _complete_write(self, scope: tuple[str, str], command: dict) -> dict:
        """Accept the receipts of a write the plugin performed inside Zotero."""
        payload = command["payload"]
        job_id = payload.get("jobId")
        if not isinstance(job_id, str) or not job_id:
            raise ContractError("write.complete requires a non-empty jobId")
        item = payload.get("item")
        if not isinstance(item, dict):
            raise ContractError("write.complete requires an item object")
        attachments = payload.get("attachments")
        if (not isinstance(attachments, list) or not attachments
                or any(not isinstance(entry, dict) for entry in attachments)):
            raise ContractError("write.complete requires an attachments array")
        job = self.ledger.get_job(job_id)
        if job is None:
            raise ContractError("write.complete targets an unknown Job")
        outcome = self.ledger.complete_write(
            job_id, item_key=item.get("itemKey"), item_id=item.get("itemId"),
            version=item.get("version"), item_type=item.get("itemType") or "journalArticle",
            title=item.get("title"), attachments=attachments)
        if outcome.get("status") == "ready":
            sidecar = self.root / "writes" / f"{job_id}.json"
            if sidecar.is_file():
                sidecar.unlink()
        return outcome

    def _select(self, scope: tuple[str, str], command: dict) -> dict:
        payload = command["payload"]
        candidate_ids = payload.get("candidateIds")
        action = payload.get("action")
        issue_id = payload.get("issueId")
        idem = self._idempotency_key(command)
        if (not isinstance(candidate_ids, list) or not candidate_ids
                or any(not isinstance(value, str) or not value for value in candidate_ids)
                or len(set(candidate_ids)) != len(candidate_ids)):
            raise ContractError("select.submit requires unique non-empty candidateIds")
        if action not in ("import_original", "build_bilingual"):
            raise ContractError("Unsupported select.submit action")
        if issue_id is not None and (not isinstance(issue_id, str) or not issue_id):
            raise ContractError("issueId must be a non-empty string")
        if not isinstance(payload.get("options", {}), dict):
            raise ContractError("select.submit options must be an object")
        job_ids = []
        for candidate_id in candidate_ids:
            job = self.ledger.find_job(scope, candidate_id, idem)
            if job:
                if job["kind"] != action:
                    raise ContractError("Select idempotency key was reused for a different action")
            else:
                candidate = self.ledger.select_candidate(candidate_id, issue_id, scope[0])
                if candidate is None or action not in candidate["actions"]:
                    raise ContractError("Selected candidate is unknown or the action is unavailable")
                timestamp = now()
                job = {
                    "jobId": f"job-{uuid4().hex}", "candidateId": candidate_id, "issueId": candidate["issueId"],
                    "kind": action, "state": "queued", "stage": "selected", "attempt": 0,
                    "idempotencyKey": idem, "progress": None, "error": None, "pendingWriteReason": None,
                    "artifacts": [], "resultItem": None, "cost": None, "createdAt": timestamp, "updatedAt": timestamp,
                }
                self.ledger.insert_job(job, scope)
                self.ledger.emit("job.updated", {**self.ledger.job_payload(job),
                                                "correlationId": command["correlationId"]})
            job_ids.append(job["jobId"])
        if len(job_ids) == 1:
            return {"jobId": job["jobId"], "state": job["state"]}
        return {"jobIds": job_ids}

    @staticmethod
    def _publish_if_changed(path: Path, value: dict) -> None:
        try:
            if read_json(path) == value:
                return
        except (FileNotFoundError, ContractError):
            pass
        atomic_json(path, value)

    def publish(self) -> None:
        # Serialize publication with writers so an older snapshot cannot overwrite a newer one.
        with self.ledger.transaction():
            for event in self.ledger.events_since(0):
                path = self.events_dir / f"{event['seq']}-{event['eventId']}.json"
                self._publish_if_changed(path, event)
            snapshot = self.ledger.snapshot()
            try:
                current = read_json(self.snapshot_path)
            except (FileNotFoundError, ContractError):
                current = None
            if not isinstance(current, dict) or {**current, "occurredAt": snapshot["occurredAt"]} != snapshot:
                atomic_json(self.snapshot_path, snapshot)
            for ack in self.ledger.acks():
                self._publish_if_changed(self.ack_dir / f"{ack['requestId']}.json", ack)
