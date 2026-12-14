"""Durable Worker state and its publication journal."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from . import __version__
from .contracts import Contract, ContractError, PRODUCER, VERSION, json_text

_SCOPE = ("", "")
_MIGRATION_1 = (
    "CREATE TABLE issues (id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, data TEXT NOT NULL)",
    """CREATE TABLE jobs (id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, server_id TEXT NOT NULL,
        candidate_id TEXT NOT NULL, idem TEXT NOT NULL, state TEXT NOT NULL, data TEXT NOT NULL,
        UNIQUE (profile_id, server_id, candidate_id, idem))""",
    """CREATE TABLE artifacts (id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id),
        position INTEGER NOT NULL, data TEXT NOT NULL)""",
    "CREATE INDEX artifacts_job ON artifacts (job_id, position)",
    """CREATE TABLE feedback (profile_id TEXT NOT NULL, server_id TEXT NOT NULL, id TEXT NOT NULL,
        idem TEXT NOT NULL, target_kind TEXT NOT NULL, target_id TEXT NOT NULL, client_time TEXT NOT NULL,
        data TEXT NOT NULL, PRIMARY KEY (profile_id, server_id, id), UNIQUE (profile_id, server_id, idem))""",
    "CREATE INDEX feedback_target ON feedback (profile_id, server_id, target_kind, target_id, client_time, id)",
    """CREATE TABLE reading_state (profile_id TEXT NOT NULL, server_id TEXT NOT NULL,
        target_kind TEXT NOT NULL, target_id TEXT NOT NULL, state TEXT NOT NULL,
        PRIMARY KEY (profile_id, server_id, target_kind, target_id))""",
    "CREATE TABLE requests (id TEXT PRIMARY KEY, ack TEXT NOT NULL, seen_again INTEGER NOT NULL DEFAULT 0)",
    """CREATE TABLE events (seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL,
        name TEXT NOT NULL, occurred_at TEXT NOT NULL, payload TEXT NOT NULL)""",
)

# M2-2: lease + durable cancel intent. A running Job without a live lease is a
# crash, not work in progress, so recovery needs both facts to be durable.
_MIGRATION_2 = (
    """CREATE TABLE leases (job_id TEXT PRIMARY KEY REFERENCES jobs(id), owner TEXT NOT NULL,
        expires_at TEXT NOT NULL, updated_at TEXT NOT NULL)""",
    """CREATE TABLE cancels (job_id TEXT PRIMARY KEY REFERENCES jobs(id),
        requested_at TEXT NOT NULL, requested_by TEXT)""",
    "CREATE INDEX leases_expiry ON leases (expires_at)",
)

# M2-2c: a Job's resume point. Losing a process must not replay paid stages.
_MIGRATION_3 = (
    """CREATE TABLE checkpoints (job_id TEXT PRIMARY KEY REFERENCES jobs(id),
        next_stage TEXT NOT NULL, data TEXT NOT NULL, updated_at TEXT NOT NULL)""",
)
# M2-4: the user's reading queue is deliberately not the Job queue, and only an
# explicit call may mark a feedback as applied to the scoring profile.
_MIGRATION_4 = (
    """CREATE TABLE reading_queue (position INTEGER PRIMARY KEY AUTOINCREMENT,
        target_kind TEXT NOT NULL, target_id TEXT NOT NULL, added_at TEXT NOT NULL,
        note TEXT, UNIQUE (target_kind, target_id))""",
    """CREATE TABLE profile_applied (feedback_id TEXT PRIMARY KEY, applied_at TEXT NOT NULL,
        applied_by TEXT NOT NULL, profile_version_before TEXT NOT NULL,
        profile_version_after TEXT NOT NULL)""",
)
SCHEMA_VERSION = 4


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


class LeaseLost(RuntimeError):
    """The caller no longer owns a live lease and must not persist a transition."""

    def __init__(self, job_id: str, owner: str | None = None):
        self.job_id = job_id
        self.owner = owner
        detail = f" by {owner}" if owner else ""
        super().__init__(f"lease lost for {job_id}{detail}")


class Ledger:
    def __init__(self, path: Path, contract: Contract):
        self.contract = contract
        self.db = sqlite3.connect(path, timeout=10, isolation_level=None)
        try:
            self.db.execute("PRAGMA foreign_keys = ON")
            with self.transaction():
                version = self.db.execute("PRAGMA user_version").fetchone()[0]
                if version == 0:
                    for statement in _MIGRATION_1:
                        self.db.execute(statement)
                    self.db.execute("PRAGMA user_version = 1")
                    version = 1
                if version == 1:
                    for statement in _MIGRATION_2:
                        self.db.execute(statement)
                    self.db.execute("PRAGMA user_version = 2")
                    version = 2
                if version == 2:
                    for statement in _MIGRATION_3:
                        self.db.execute(statement)
                    self.db.execute("PRAGMA user_version = 3")
                    version = 3
                if version == 3:
                    for statement in _MIGRATION_4:
                        self.db.execute(statement)
                    self.db.execute("PRAGMA user_version = 4")
                    version = 4
                if version != SCHEMA_VERSION:
                    raise RuntimeError(f"Unsupported SQLite ledger version {version}")
        except BaseException:
            self.db.close()
            raise

    def __enter__(self) -> Ledger:
        return self

    def __exit__(self, *exc_info) -> None:
        self.db.close()

    @contextmanager
    def transaction(self):
        # Re-entrant: a command dispatch already opened a transaction, and its
        # helpers (retry, cancel, checkpoints) must join it instead of failing.
        if self.db.in_transaction:
            yield
            return
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def get_issue(self, issue_id: str) -> dict | None:
        row = self.db.execute("SELECT data FROM issues WHERE id = ?", (issue_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def seed_issue(self, issue: dict) -> None:
        """Install an immutable DailyIssue from a trusted producer."""
        self.contract.validate("DailyIssue", issue)
        if any(candidate["issueId"] != issue["issueId"] for candidate in issue["candidates"]):
            raise ContractError("Candidate issueId must match its DailyIssue")
        data = json_text(issue)
        with self.transaction():
            row = self.db.execute("SELECT data FROM issues WHERE id = ?", (issue["issueId"],)).fetchone()
            if row:
                if row[0] != data:
                    raise ContractError("DailyIssue already exists with different contents")
                return
            self.db.execute("INSERT INTO issues VALUES (?, ?, ?)", (issue["issueId"], issue["profileId"], data))
            self.emit("issue.updated", {"issueId": issue["issueId"]})

    def select_candidate(self, candidate_id: str, issue_id: str | None, profile_id: str) -> dict | None:
        rows = self.db.execute("SELECT data FROM issues WHERE (? = '' OR profile_id = ?)", (profile_id, profile_id))
        issues = [json.loads(row[0]) for row in rows]
        for issue in sorted(issues, key=lambda item: (item["localDate"], item["issueId"]), reverse=True):
            if issue_id is not None and issue_id != issue["issueId"]:
                continue
            for candidate in issue["candidates"]:
                if candidate["candidateId"] == candidate_id:
                    return candidate
        return None

    def candidates_with_jobs(self, scope: tuple[str, str]) -> set[str]:
        """Candidate ids that already have a Job in this scope, in any state."""
        return {row[0] for row in self.db.execute(
            """SELECT candidate_id FROM jobs
               WHERE (? = '' OR profile_id = ?) AND (? = '' OR server_id = ?)""",
            (scope[0], scope[0], scope[1], scope[1]))}

    def find_job(self, scope: tuple[str, str], candidate_id: str, idem: str) -> dict | None:
        row = self.db.execute("""SELECT id, data FROM jobs WHERE profile_id = ? AND server_id = ?
                              AND candidate_id = ? AND idem = ?""", (*scope, candidate_id, idem)).fetchone()
        return self._job(*row) if row else None

    def get_job(self, job_id: str) -> dict | None:
        row = self.db.execute("SELECT id, data FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return self._job(*row) if row else None

    def all_jobs(self, scope: tuple[str, str] | None = None) -> list[dict]:
        """Read every Job with artifacts; used by the daily version check."""
        if scope and any(scope):
            rows = self.db.execute(
                "SELECT id, data FROM jobs WHERE profile_id = ? AND server_id = ? ORDER BY id",
                scope).fetchall()
        else:
            rows = self.db.execute("SELECT id, data FROM jobs ORDER BY id").fetchall()
        return [self._job(*row) for row in rows]

    def _job(self, job_id: str, encoded: str) -> dict:
        job = json.loads(encoded)
        job["artifacts"] = [json.loads(row[0]) for row in self.db.execute(
            "SELECT data FROM artifacts WHERE job_id = ? ORDER BY position", (job_id,)
        )]
        return job

    def _validate_job(self, job: dict) -> None:
        """Apply the contract and the cross-field invariants used by insert and update."""
        self.contract.validate("Job", job)
        artifacts = job["artifacts"]
        if any(artifact["jobId"] != job["jobId"] for artifact in artifacts):
            raise ContractError("Artifact jobId must match its Job")
        if job["state"] == "pending_write" and (job["stage"] != "pending_write" or not job.get("pendingWriteReason")):
            raise ContractError("A pending_write Job requires its stage and a pendingWriteReason")
        if job["state"] == "ready":
            result = job["resultItem"]
            if (job["stage"] != "ready" or not result or not result["exists"] or result["deleted"]
                    or result["itemId"] is None or not result["itemKey"]):
                raise ContractError("A ready Job requires a live resultItem with its Zotero IDs")
            if job["kind"] == "build_bilingual" and not any(
                artifact["role"] == "bilingual_pdf" and artifact["status"] == "ready" and artifact.get("quality")
                for artifact in artifacts
            ):
                raise ContractError("A ready bilingual Job requires a verified bilingual artifact")

    def _write_job(self, job: dict) -> None:
        """Replace one Job row and its artifact set inside the active transaction."""
        data = {key: value for key, value in job.items() if key != "artifacts"}
        changed = self.db.execute("UPDATE jobs SET state = ?, data = ? WHERE id = ?",
                                  (job["state"], json_text(data), job["jobId"]))
        if changed.rowcount != 1:
            raise RuntimeError(f"Job disappeared during update: {job['jobId']}")
        self.db.execute("DELETE FROM artifacts WHERE job_id = ?", (job["jobId"],))
        self.db.executemany("INSERT INTO artifacts VALUES (?, ?, ?, ?)", (
            (artifact["artifactId"], job["jobId"], position, json_text(artifact))
            for position, artifact in enumerate(job["artifacts"])
        ))

    def insert_job(self, job: dict, scope: tuple[str, str]) -> None:
        """Insert a validated Job and artifact records in the active transaction."""
        self._validate_job(job)
        data = {key: value for key, value in job.items() if key != "artifacts"}
        self.db.execute("INSERT INTO jobs VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (job["jobId"], *scope, job["candidateId"], job["idempotencyKey"], job["state"], json_text(data)))
        self.db.executemany("INSERT INTO artifacts VALUES (?, ?, ?, ?)", (
            (artifact["artifactId"], job["jobId"], position, json_text(artifact))
            for position, artifact in enumerate(job["artifacts"])
        ))

    def _require_lease(self, job_id: str, owner: str | None, at: str | None = None) -> None:
        """Fence a transition: an expired or replaced owner may not write state."""
        if owner is None:
            return
        stamp = at or now()
        row = self.db.execute("SELECT owner, expires_at FROM leases WHERE job_id = ?",
                              (job_id,)).fetchone()
        if row is None or row[0] != owner or row[1] <= stamp:
            raise LeaseLost(job_id, owner)

    def update_job(self, job: dict, *, lease_owner: str | None = None,
                   at: str | None = None) -> None:
        """Persist one Job transition and its artifacts, then emit the matching event.

        With ``lease_owner`` the transition is fenced: an owner whose lease expired
        (or was taken by another owner) cannot overwrite the new owner's state.
        """
        self._validate_job(job)
        with self.transaction():
            if self.get_job(job["jobId"]) is None:
                raise RuntimeError(f"Job does not exist: {job['jobId']}")
            if lease_owner is not None:
                self._require_lease(job["jobId"], lease_owner, at)
            self._write_job(job)
            self.emit("write.pending" if job["state"] == "pending_write" else "job.updated",
                      self.job_payload(job))

    def claim_next_job(self, *, job_id: str | None = None, stage: str = "confirming_paper") -> dict | None:
        """Atomically move one queued Job to running; returns the claimed Job or None."""
        with self.transaction():
            row = self.db.execute(
                "SELECT id, data FROM jobs WHERE state = 'queued' AND (? IS NULL OR id = ?) "
                "ORDER BY id LIMIT 1", (job_id, job_id),
            ).fetchone()
            if row is None:
                return None
            job = self._job(*row)
            checkpoint = self.checkpoint(job["jobId"])
            if checkpoint and checkpoint.get("nextStage"):
                stage = checkpoint["nextStage"]
            job.update(state="running", stage=stage, attempt=int(job["attempt"]) + 1,
                       error=None, pendingWriteReason=None, updatedAt=now())
            self._validate_job(job)
            self._write_job(job)
            self.emit("job.updated", self.job_payload(job))
            return job

    # ---- M2-4 reading queue and explicit profile application -------------
    def enqueue_reading(self, target_kind: str, target_id: str, *,
                        note: str | None = None, at: str | None = None) -> dict:
        if target_kind not in {"candidate", "item", "job", "issue"}:
            raise ContractError("reading queue accepts candidate/item/job/issue")
        stamp = at or now()
        with self.transaction():
            row = self.db.execute(
                "SELECT position FROM reading_queue WHERE target_kind = ? AND target_id = ?",
                (target_kind, target_id)).fetchone()
            if row:
                return {"position": row[0], "added": False}
            cursor = self.db.execute(
                "INSERT INTO reading_queue (target_kind, target_id, added_at, note) VALUES (?, ?, ?, ?)",
                (target_kind, target_id, stamp, note))
            return {"position": cursor.lastrowid, "added": True}

    def dequeue_reading(self, target_kind: str, target_id: str) -> bool:
        with self.transaction():
            return self.db.execute(
                "DELETE FROM reading_queue WHERE target_kind = ? AND target_id = ?",
                (target_kind, target_id)).rowcount == 1

    def reading_queue(self) -> list[dict]:
        return [{"position": row[0], "targetKind": row[1], "targetId": row[2],
                 "addedAt": row[3], "note": row[4]}
                for row in self.db.execute(
                    "SELECT position, target_kind, target_id, added_at, note "
                    "FROM reading_queue ORDER BY position")]

    def record_profile_application(self, feedback_id: str, *, applied_by: str,
                                  before: str, after: str, at: str | None = None) -> bool:
        """Record an explicit profile application; a repeat application is refused."""
        stamp = at or now()
        with self.transaction():
            if self.db.execute("SELECT 1 FROM profile_applied WHERE feedback_id = ?",
                               (feedback_id,)).fetchone():
                return False
            self.db.execute("INSERT INTO profile_applied VALUES (?, ?, ?, ?, ?)",
                            (feedback_id, stamp, applied_by, before, after))
            return True

    def profile_applications(self) -> list[dict]:
        return [{"feedbackId": row[0], "appliedAt": row[1], "appliedBy": row[2],
                 "profileVersionBefore": row[3], "profileVersionAfter": row[4]}
                for row in self.db.execute(
                    "SELECT feedback_id, applied_at, applied_by, profile_version_before, "
                    "profile_version_after FROM profile_applied ORDER BY applied_at")]

    def feedback(self, feedback_id: str) -> dict | None:
        row = self.db.execute("SELECT data FROM feedback WHERE id = ?", (feedback_id,)).fetchone()
        return json.loads(row[0]) if row else None

    # ---- M2-2c checkpoints and retry ------------------------------------
    def save_checkpoint(self, job_id: str, next_stage: str, data: dict | None = None,
                        *, at: str | None = None, lease_owner: str | None = None) -> None:
        if not next_stage:
            raise ValueError("next_stage must be non-empty")
        stamp = at or now()
        encoded = json_text(data or {})
        with self.transaction():
            self._require_lease(job_id, lease_owner, stamp)
            self.db.execute(
                "INSERT INTO checkpoints VALUES (?, ?, ?, ?) ON CONFLICT(job_id) DO UPDATE SET "
                "next_stage = excluded.next_stage, data = excluded.data, updated_at = excluded.updated_at",
                (job_id, next_stage, encoded, stamp))
            # No public event: a checkpoint is an internal resume pointer and the v0.1
            # event enum has no name for it. The Job's own transitions stay visible.

    def checkpoint(self, job_id: str) -> dict | None:
        row = self.db.execute("SELECT next_stage, data, updated_at FROM checkpoints WHERE job_id = ?",
                              (job_id,)).fetchone()
        if row is None:
            return None
        return {"nextStage": row[0], "data": json.loads(row[1]), "updatedAt": row[2]}

    def clear_checkpoint(self, job_id: str, *, lease_owner: str | None = None,
                         at: str | None = None) -> None:
        with self.transaction():
            self._require_lease(job_id, lease_owner, at)
            self.db.execute("DELETE FROM checkpoints WHERE job_id = ?", (job_id,))

    def retry(self, job_id: str, *, max_attempts: int = 3, at: str | None = None) -> dict:
        """Re-queue a failed Job at its checkpoint; refuse once attempts are spent."""
        if max_attempts < 1:
            raise ValueError("max_attempts must be positive")
        stamp = at or now()
        with self.transaction():
            job = self.get_job(job_id)
            if job is None:
                return {"status": "refused", "reason": "unknown_job"}
            if job["state"] not in {"failed", "pending_write"}:
                return {"status": "refused", "reason": f"state_{job['state']}"}
            if int(job["attempt"]) >= max_attempts:
                return {"status": "refused", "reason": "attempts_exhausted",
                        "attempt": job["attempt"], "maxAttempts": max_attempts}
            checkpoint = self.checkpoint(job_id) or {}
            target = checkpoint.get("nextStage") or "confirming_paper"
            if job["stage"] == "writing" or target == "writing":
                # The build already finished; retrying must not replay it (the
                # build stage has no "writing" handler) - only the write is missing.
                job.update(state="pending_write", stage="pending_write", error=None,
                           pendingWriteReason="other", updatedAt=stamp)
            else:
                job.update(state="queued", stage=target,
                           error=None, pendingWriteReason=None, updatedAt=stamp)
            self._validate_job(job)
            self._write_job(job)
            self.emit("job.updated", {**self.job_payload(job), "retried": True})
            return {"status": "queued", "jobId": job_id, "stage": job["stage"],
                    "attempt": job["attempt"]}

    # ---- M2-2 leases -----------------------------------------------------
    def acquire_lease(self, job_id: str, owner: str, ttl_seconds: float, *,
                      at: str | None = None) -> bool:
        """Take the lease of a running Job that has none or an expired one."""
        if not owner or ttl_seconds <= 0:
            raise ValueError("owner must be non-empty and ttl_seconds positive")
        stamp = at or now()
        expires = (datetime.fromisoformat(stamp) + timedelta(seconds=ttl_seconds)).isoformat(
            timespec="microseconds")
        with self.transaction():
            job = self.get_job(job_id)
            if job is None or job["state"] != "running":
                return False
            row = self.db.execute("SELECT owner, expires_at FROM leases WHERE job_id = ?",
                                  (job_id,)).fetchone()
            if row and row[0] != owner and row[1] > stamp:
                return False
            self.db.execute(
                "INSERT INTO leases VALUES (?, ?, ?, ?) ON CONFLICT(job_id) DO UPDATE SET "
                "owner = excluded.owner, expires_at = excluded.expires_at, updated_at = excluded.updated_at",
                (job_id, owner, expires, stamp))
            return True

    def heartbeat(self, job_id: str, owner: str, ttl_seconds: float, *,
                  at: str | None = None) -> bool:
        """Extend a lease only while this owner still holds it and it has not expired."""
        stamp = at or now()
        expires = (datetime.fromisoformat(stamp) + timedelta(seconds=ttl_seconds)).isoformat(
            timespec="microseconds")
        with self.transaction():
            changed = self.db.execute(
                "UPDATE leases SET expires_at = ?, updated_at = ? WHERE job_id = ? AND owner = ? "
                "AND expires_at > ?", (expires, stamp, job_id, owner, stamp)).rowcount
            return changed == 1

    def release_lease(self, job_id: str, owner: str | None = None) -> None:
        with self.transaction():
            if owner is None:
                self.db.execute("DELETE FROM leases WHERE job_id = ?", (job_id,))
            else:
                self.db.execute("DELETE FROM leases WHERE job_id = ? AND owner = ?", (job_id, owner))

    def lease(self, job_id: str) -> dict | None:
        row = self.db.execute("SELECT owner, expires_at, updated_at FROM leases WHERE job_id = ?",
                              (job_id,)).fetchone()
        return {"owner": row[0], "expiresAt": row[1], "updatedAt": row[2]} if row else None

    def reclaim_expired(self, *, at: str | None = None) -> list[str]:
        """Queue Jobs whose lease lapsed (a crash), preserving attempts.

        A crash during ``writing`` already has verified artifacts, so it goes back
        to ``pending_write`` instead of replaying the build; a crash in any other
        stage is re-queued at the first stage.
        """
        stamp = at or now()
        reclaimed: list[str] = []
        with self.transaction():
            rows = self.db.execute(
                """SELECT j.id, j.state FROM jobs j LEFT JOIN leases l ON l.job_id = j.id
                   WHERE j.state IN ('running', 'writing')
                     AND (l.job_id IS NULL OR l.expires_at <= ?)
                   ORDER BY j.id""", (stamp,)).fetchall()
            for job_id, state in rows:
                job = self.get_job(job_id)
                previous = job["stage"]
                # A crash is not a stage failure, so the Job is re-queued clean and the
                # reason goes into the event instead of inventing an error code that the
                # v0.1 ErrorInfo enum does not define.
                if state == "writing":
                    job.update(state="pending_write", stage="pending_write",
                               error=None, pendingWriteReason="other", updatedAt=stamp)
                else:
                    job.update(state="queued", stage="confirming_paper",
                               error=None, pendingWriteReason=None, updatedAt=stamp)
                self._validate_job(job)
                self._write_job(job)
                self.db.execute("DELETE FROM leases WHERE job_id = ?", (job_id,))
                self.emit("job.updated", {**self.job_payload(job), "reclaimed": True,
                                          "reason": "lease_expired", "previousStage": previous})
                reclaimed.append(job_id)
        return reclaimed

    # ---- M2-2 cancel intent ---------------------------------------------
    def request_cancel(self, job_id: str, *, by: str | None = None,
                       at: str | None = None) -> bool:
        """Record a durable cancel request; the runner applies it at a stage boundary."""
        stamp = at or now()
        with self.transaction():
            if self.get_job(job_id) is None:
                return False
            self.db.execute("INSERT OR IGNORE INTO cancels VALUES (?, ?, ?)", (job_id, stamp, by))
            return True

    def cancel_requested(self, job_id: str) -> bool:
        return self.db.execute("SELECT 1 FROM cancels WHERE job_id = ?", (job_id,)).fetchone() is not None

    def clear_cancel(self, job_id: str) -> None:
        with self.transaction():
            self.db.execute("DELETE FROM cancels WHERE job_id = ?", (job_id,))

    def claim_pending_write(self, job_id: str, scope: tuple[str, str], *, retry_failed: bool = False) -> dict | None:
        """Claim a write without resetting its original build or widening its scope."""
        with self.transaction():
            row = self.db.execute(
                "SELECT id, data FROM jobs WHERE id = ? AND profile_id = ? AND server_id = ?",
                (job_id, *scope),
            ).fetchone()
            if row is None:
                return None
            job = self._job(*row)
            if job["state"] != "pending_write" and not (
                retry_failed and job["state"] == "failed" and job["stage"] == "writing"
            ):
                return None
            job.update(state="writing", stage="writing", error=None,
                       pendingWriteReason=None, updatedAt=now())
            self._validate_job(job)
            self._write_job(job)
            self.emit("job.updated", self.job_payload(job))
            return job

    def complete_write(self, job_id: str, *, item_key: str, item_id: int,
                       attachments: list[dict], version: int | None = None,
                       item_type: str = "journalArticle", title: str | None = None,
                       at: str | None = None) -> dict:
        """Finish a pending_write Job that the plugin wrote inside Zotero.

        This is the in-process write path: no local-API key and therefore no
        authorization dialog. The plugin reports the live item ids it created, and
        the Job becomes ready exactly as it would after a successful HTTP write.
        """
        stamp = at or now()
        with self.transaction():
            row = self.db.execute("SELECT profile_id, server_id FROM jobs WHERE id = ?",
                                  (job_id,)).fetchone()
            if row is None:
                return {"status": "refused", "reason": "unknown_job"}
            _, server_id = row
            job = self.get_job(job_id)
            if job is None:
                return {"status": "refused", "reason": "unknown_job"}
            if job["state"] != "pending_write":
                return {"status": "refused", "reason": f"state_{job['state']}"}
            artifacts = {entry["role"]: entry for entry in job.get("artifacts") or []}
            receipts: dict[str, dict] = {}
            for entry in attachments:
                role = entry.get("role")
                if role not in artifacts:
                    raise ContractError(f"write.complete names an unknown artifact role: {role}")
                key, numeric = entry.get("itemKey"), entry.get("itemId")
                if not isinstance(key, str) or not key or type(numeric) is not int:
                    raise ContractError(f"write.complete needs itemKey/itemId for {role}")
                artifacts[role]["attachmentKey"] = key
                artifacts[role]["attachmentId"] = numeric
                receipts[role] = {"itemKey": key, "itemId": numeric}
            missing = [role for role in artifacts if role not in receipts]
            if missing:
                raise ContractError(f"write.complete is missing artifact roles: {missing}")
            if not isinstance(item_key, str) or not item_key or type(item_id) is not int:
                raise ContractError("write.complete needs a parent itemKey/itemId")
            item = {"serverId": server_id, "libraryId": 0, "itemId": item_id,
                    "itemKey": item_key, "itemType": item_type,
                    "title": title or job.get("candidateId"), "version": version,
                    "exists": True, "deleted": False}
            if item["version"] is None:
                item.pop("version")
            job["resultItem"] = item
            job.update(state="ready", stage="ready", pendingWriteReason=None,
                       error=None, updatedAt=stamp)
            self._validate_job(job)
            self._write_job(job)
            self.emit("job.updated", self.job_payload(job))
        return {"status": "ready", "jobId": job_id, "attachments": receipts}

    def seed_job(self, job: dict, scope: tuple[str, str] = _SCOPE) -> None:
        """Restore a trusted checkpoint or seed a synthetic fixture for a headless test."""
        with self.transaction():
            existing = self.db.execute("SELECT profile_id, server_id FROM jobs WHERE id = ?", (job["jobId"],)).fetchone()
            if existing:
                if existing != scope or self.get_job(job["jobId"]) != job:
                    raise ContractError("Job already exists with different contents or scope")
                return
            self.insert_job(job, scope)
            self.emit("write.pending" if job["state"] == "pending_write" else "job.updated", self.job_payload(job))

    @staticmethod
    def job_payload(job: dict) -> dict:
        return {"jobId": job["jobId"], "state": job["state"], "stage": job["stage"], "attempt": job["attempt"]}

    def pending_jobs(self, scope: tuple[str, str], job_id: str | None = None) -> list[str]:
        return [row[0] for row in self.db.execute(
            """SELECT id FROM jobs WHERE state = 'pending_write'
               AND (? = '' OR profile_id = ?) AND (? = '' OR server_id = ?)
               AND (? IS NULL OR id = ?) ORDER BY id""",
            (scope[0], scope[0], scope[1], scope[1], job_id, job_id),
        )]

    def queued_jobs(self, scope: tuple[str, str], limit: int = 1) -> list[str]:
        """Jobs waiting for the Worker to build them, oldest first."""
        return [row[0] for row in self.db.execute(
            """SELECT id FROM jobs WHERE state = 'queued'
               AND (? = '' OR profile_id = ?) AND (? = '' OR server_id = ?)
               ORDER BY rowid LIMIT ?""",
            (scope[0], scope[0], scope[1], scope[1], max(1, limit)),
        )]

    def record_feedback(self, feedback: dict, scope: tuple[str, str]) -> str:
        self.contract.validate("Feedback", feedback)
        target = feedback["target"]
        if feedback["kind"] == "read_state" and not feedback.get("readState"):
            raise ContractError("read_state feedback requires readState")
        previous = self.db.execute(
            "SELECT data FROM feedback WHERE profile_id = ? AND server_id = ? AND (id = ? OR idem = ?)",
            (*scope, feedback["feedbackId"], feedback["idempotencyKey"]),
        ).fetchall()
        if previous:
            prior = json.loads(previous[0][0])
            compare = ("target", "kind", "readState", "rating", "reason")
            if len(previous) != 1 or any(prior.get(field) != feedback.get(field) for field in compare):
                raise ContractError("Feedback idempotency key was reused with different contents")
            return prior["feedbackId"]
        try:
            client_time = datetime.fromisoformat(feedback["clientTime"].upper())
            if client_time.utcoffset() is None:
                raise ValueError("missing offset")
            time = client_time.astimezone(timezone.utc).isoformat(timespec="microseconds")
        except (ValueError, OverflowError) as exc:
            raise ContractError("Feedback.clientTime must be a valid timestamp with offset") from exc
        target_key = (*scope, target["kind"], target["id"])
        self.db.execute("INSERT INTO feedback VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (*scope, feedback["feedbackId"], feedback["idempotencyKey"], *target_key[2:], time, json_text(feedback)))
        if feedback["kind"] in {"open_original", "open_bilingual", "read_state"}:
            state = "unread"
            for (data,) in self.db.execute(
                """SELECT data FROM feedback WHERE profile_id = ? AND server_id = ? AND target_kind = ?
                   AND target_id = ? ORDER BY client_time, id""", target_key,
            ):
                entry = json.loads(data)
                if entry["kind"] == "read_state":
                    state = entry["readState"]
                elif entry["kind"] in {"open_original", "open_bilingual"} and state == "unread":
                    state = "opened"
            self.db.execute("INSERT OR REPLACE INTO reading_state VALUES (?, ?, ?, ?, ?)", (*target_key, state))
        return feedback["feedbackId"]

    def reading_state(self, kind: str, target_id: str, scope: tuple[str, str] = _SCOPE) -> str:
        row = self.db.execute("""SELECT state FROM reading_state WHERE profile_id = ? AND server_id = ?
                              AND target_kind = ? AND target_id = ?""", (*scope, kind, target_id)).fetchone()
        return row[0] if row else "unread"

    def emit(self, name: str, payload: dict) -> None:
        self.db.execute("INSERT INTO events (id, name, occurred_at, payload) VALUES (?, ?, ?, ?)",
                        (f"evt-{uuid4().hex}", name, now(), json_text(payload)))

    def events_since(self, since: int) -> list[dict]:
        events = []
        for seq, event_id, name, occurred_at, payload in self.db.execute(
            "SELECT seq, id, name, occurred_at, payload FROM events WHERE seq > ? ORDER BY seq", (since,)
        ):
            event = {"contractVersion": VERSION, "eventId": event_id, "seq": seq, "producer": PRODUCER,
                     "occurredAt": occurred_at, "name": name, "payload": json.loads(payload)}
            self.contract.validate("Event", event)
            events.append(event)
        return events

    def snapshot(self) -> dict:
        seq = self.db.execute("SELECT COALESCE(MAX(seq), 0) FROM events").fetchone()[0]
        machine = []
        for row in self.db.execute("SELECT id, state, data FROM jobs ORDER BY id"):
            data = json.loads(row[2])
            machine.append({"jobId": row[0], "state": row[1], "stage": data.get("stage"),
                            "kind": data.get("kind"), "candidateId": data.get("candidateId")})
        result = {
            "contractVersion": VERSION, "producer": PRODUCER, "occurredAt": now(), "seq": seq,
            "issues": [json.loads(row[0]) for row in self.db.execute("SELECT data FROM issues ORDER BY id")],
            "jobs": [self._job(*row) for row in self.db.execute("SELECT id, data FROM jobs ORDER BY id")],
            "queues": {"machine": machine, "reading": self.reading_queue()},
            "health": {"workerVersion": __version__, "contractVersion": VERSION, "zoteroReachable": False,
                       "authState": "unknown", "serverId": None},
        }
        self.contract.validate("Snapshot", result)
        return result

    def get_ack(self, request_id: str) -> dict | None:
        row = self.db.execute("SELECT ack FROM requests WHERE id = ?", (request_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def save_ack(self, request_id: str, ack: dict) -> None:
        self.db.execute("INSERT INTO requests (id, ack) VALUES (?, ?)", (request_id, json_text(ack)))

    def mark_duplicate(self, request_id: str) -> None:
        self.db.execute("UPDATE requests SET seen_again = 1 WHERE id = ?", (request_id,))

    def acks(self) -> list[dict]:
        return [{**json.loads(ack), "duplicate": bool(seen_again)}
                for ack, seen_again in self.db.execute("SELECT ack, seen_again FROM requests ORDER BY id")]
