"""M2-1 daily scheduler: idempotent ticks, catch-up after downtime, pending flush.

The scheduler is **off by default**: ``ScheduleConfig.enabled`` must be set
explicitly, because the plan forbids enabling the daily timer without a separate
authorisation. Nothing here invents work — a tick only asks the injected source
for one day, persists the issue through the existing immutable builder, and
reports what it did.

A flush is only claimed when a flush callback is configured. Without one the
command reports ``flush_not_configured`` and the pending jobs stay pending, so a
caller can never mistake "listed" for "written".
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Iterable
from zoneinfo import ZoneInfo

from .daily_issue import IssueProfile, build_issue, ensure_issue
from .ledger import Ledger
from .source_arxiv import ArxivEntry, Scorer

Fetcher = Callable[[str], Iterable[ArxivEntry]]
Flusher = Callable[[str, tuple[str, str]], dict]
Clock = Callable[[], datetime]


@dataclass(frozen=True)
class ScheduleConfig:
    time_zone: str = "Asia/Shanghai"
    lookback_days: int = 7
    enabled: bool = False


def local_today(time_zone: str, now: datetime | None = None) -> date:
    return (now or datetime.now(ZoneInfo(time_zone))).astimezone(ZoneInfo(time_zone)).date()


class Scheduler:
    """One tick = at most one issue per missing day, then one flush pass."""

    def __init__(self, ledger: Ledger, config: ScheduleConfig, *, fetch: Fetcher,
                 profile: IssueProfile, scorer: Scorer | None = None,
                 state_path: Path | None = None, flush: Flusher | None = None,
                 clock: Clock | None = None, scope: tuple[str, str] = ("", ""),
                 extra_fetches: tuple[tuple[str, Fetcher], ...] = ()):
        if config.lookback_days < 0:
            raise ValueError("lookback_days must not be negative")
        self.ledger = ledger
        self.config = config
        self.fetch = fetch
        self.profile = profile
        self.scorer = scorer
        self.state_path = state_path
        self.flush = flush
        self.clock = clock or (lambda: datetime.now(ZoneInfo(config.time_zone)))
        self.scope = scope
        # Additional sources for the same day; duplicates are merged before the
        # candidate cap so one paper never occupies two slots.
        self.extra_fetches = tuple(extra_fetches)

    # ---- state ----------------------------------------------------------
    def load_state(self) -> dict:
        if self.state_path is None or not self.state_path.is_file():
            return {}
        try:
            payload = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return payload if isinstance(payload, dict) else {}

    def save_state(self, state: dict) -> None:
        if self.state_path is None:
            return
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n",
                                   encoding="utf-8")

    # ---- tick -----------------------------------------------------------
    def missing_days(self, today: date, state: dict) -> list[date]:
        raw = state.get("lastTickLocalDate")
        try:
            last = date.fromisoformat(raw) if isinstance(raw, str) else None
        except ValueError:
            last = None
        if last is None:
            return [today]
        start = last + timedelta(days=1)
        if start > today:
            return []
        days = [start + timedelta(days=offset) for offset in range((today - start).days + 1)]
        if self.config.lookback_days:
            days = days[-self.config.lookback_days:]
        else:
            days = []
        return days

    def tick(self, *, now: datetime | None = None, force: bool = False) -> dict:
        today = local_today(self.config.time_zone, now)
        result: dict = {"status": "ok", "localDate": today.isoformat(),
                        "enabled": self.config.enabled, "created": [], "replayed": [],
                        "caughtUpDays": 0, "stale": [], "flush": None}
        if not self.config.enabled and not force:
            result["status"] = "disabled"
            return result

        state = self.load_state()
        days = self.missing_days(today, state)
        if not days:
            # Already ticked today: re-run the same day so the idempotency is
            # observable (ensure_issue returns created=False) instead of silent.
            days = [today]
        result["caughtUpDays"] = max(0, len(days) - 1)
        done = dict(state.get("lastIssueIds") or {})
        for day in days:
            stamp = day.isoformat()
            if stamp in done:
                # Already produced on an earlier tick: report it, do not refetch.
                result["replayed"].append(done[stamp])
                continue
            try:
                fetched = list(self.fetch(stamp))
            except Exception as exc:  # noqa: BLE001 - a source outage must not kill the loop
                # Do not record the day as done: the next cycle has to retry it.
                result.setdefault("fetchFailed", []).append(
                    {"day": stamp, "error": str(exc)[:300]})
                if not result["created"] and not result["replayed"]:
                    result["status"] = "fetch_failed"
                continue
            if self.extra_fetches:
                from .multi_source import build_multi_source_issue, from_arxiv_entry

                records = [from_arxiv_entry(entry) for entry in fetched]
                for _name, extra in self.extra_fetches:
                    records.extend(extra(stamp))
                issue = build_multi_source_issue(
                    records, local_date=stamp, time_zone=self.config.time_zone,
                    profile=self.profile, scorer=self.scorer,
                    now=(now or self.clock()).astimezone(ZoneInfo("UTC")).isoformat())
            else:
                from .multi_source import from_arxiv_entry

                records = [from_arxiv_entry(entry) for entry in fetched]
                issue = build_issue(fetched, local_date=stamp,
                                    time_zone=self.config.time_zone, profile=self.profile,
                                    scorer=self.scorer,
                                    now=(now or self.clock()).astimezone(ZoneInfo("UTC")).isoformat())
            stored, created = ensure_issue(self.ledger, issue)
            done[stamp] = stored["issueId"]
            (result["created"] if created else result["replayed"]).append(stored["issueId"])
            result["stale"].extend(self.check_versions(records))

        state.update({"lastTickLocalDate": today.isoformat(),
                      "lastTickAt": (now or self.clock()).astimezone(ZoneInfo("UTC")).isoformat(),
                      "timeZone": self.config.time_zone,
                      "profileId": self.profile.profile_id, "lastIssueIds": done})
        self.save_state(state)
        result["flush"] = self.flush_pending()
        return result

    def check_versions(self, records) -> list[dict]:
        """Compare fresh records with ready builds; stale builds stop claiming ready."""
        from .multi_source import apply_version_checks

        return apply_version_checks(self.ledger, records, self.scope)

    # ---- pending writes -------------------------------------------------
    def flush_pending(self) -> dict:
        pending = self.ledger.pending_jobs(self.scope)
        if self.flush is None:
            return {"status": "flush_not_configured", "pendingJobIds": pending,
                    "flushed": [], "remaining": pending}
        flushed, failed = [], []
        for job_id in pending:
            outcome = self.flush(job_id, self.scope) or {}
            entry = {"jobId": job_id, "status": outcome.get("status"),
                     "reason": outcome.get("reason")}
            if outcome.get("status") == "ready":
                flushed.append(entry)
            else:
                failed.append(entry)
        remaining = self.ledger.pending_jobs(self.scope)
        return {"status": "ok" if not failed else "partial",
                "pendingJobIds": pending, "flushed": flushed, "failed": failed,
                "remaining": remaining}
