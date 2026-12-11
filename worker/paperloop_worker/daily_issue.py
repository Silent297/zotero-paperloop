"""Build and persist one immutable DailyIssue from an arXiv source snapshot.

Scoring is injected. The default ``source_only_score`` intentionally gates every
candidate out, so a source-only fetch can be inspected without pretending it is a
recommendation. A real scorer is required before candidates become selectable.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from .ledger import Ledger
from .source_arxiv import (ArxivEntry, Scorer, candidate_from_entry, issue_id_for,
                           issue_snapshot_hash, source_only_score, utc_now, validate_local_date)


@dataclass(frozen=True)
class IssueProfile:
    profile_id: str = "default"
    profile_version: str = "profile-v1"
    categories: tuple[str, ...] = ("cs.AI",)
    max_candidates: int = 20


def build_issue(
    entries: Iterable[ArxivEntry],
    *,
    local_date: str,
    time_zone: str,
    profile: IssueProfile,
    scorer: Scorer | None = None,
    now: str | None = None,
    source_status: str = "ok",
    warnings: Iterable[str] = (),
) -> dict:
    validate_local_date(local_date)
    if not profile.profile_id or not profile.profile_version:
        raise ValueError("profile id/version must be non-empty")
    if profile.max_candidates < 1:
        raise ValueError("max_candidates must be positive")
    if source_status not in {"ok", "degraded", "failed"}:
        raise ValueError("source_status must be ok/degraded/failed")

    computed_at = now or utc_now()
    unique: dict[str, ArxivEntry] = {}
    for entry in entries:
        unique.setdefault(f"arxiv:{entry.arxiv_id}", entry)
    ordered = sorted(unique.values(),
                     key=lambda entry: (entry.published or "", entry.arxiv_id),
                     reverse=True)[:profile.max_candidates]
    issue_id = issue_id_for(local_date, profile.profile_id, profile.profile_version, ordered)
    score_fn = scorer or source_only_score
    candidates = [candidate_from_entry(entry, issue_id=issue_id, profile_id=profile.profile_id,
                                       scorer=score_fn, computed_at=computed_at)
                  for entry in ordered]
    category_label = ",".join(profile.categories)
    issue = {
        "issueId": issue_id,
        "localDate": local_date,
        "timeZone": time_zone,
        "profileId": profile.profile_id,
        "profileVersion": profile.profile_version,
        "generatedAt": computed_at,
        "generator": {"name": "paperloop-source-arxiv", "version": "m2-source-v1", "model": None},
        "sources": [{
            "name": "arxiv",
            "sourceId": category_label,
            "url": f"https://arxiv.org/list/{category_label}/new",
            "status": source_status,
            "warnings": list(warnings),
        }],
        "candidates": candidates,
        "snapshotHash": issue_snapshot_hash(local_date, profile.profile_id,
                                            profile.profile_version, ordered),
        "warnings": list(warnings),
        "isStale": False,
    }
    return issue


def ensure_issue(ledger: Ledger, issue: dict) -> tuple[dict, bool]:
    """Persist once; a repeated tick returns the existing immutable issue."""
    existing = ledger.get_issue(issue["issueId"])
    if existing is not None:
        return existing, False
    ledger.seed_issue(issue)
    return issue, True
