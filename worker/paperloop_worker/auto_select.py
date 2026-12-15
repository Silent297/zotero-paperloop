"""Pick which scored candidates the daily loop should build without a human.

The issue already carries a `keyword-profile-v1` score per candidate, so the only
decisions left are policy: how many papers, whether a failed profile gate counts,
and which candidates must never be built twice. This module keeps that decision
pure so it can be tested without a ledger, Zotero or arXiv.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AutoSelectPolicy:
    """How many and which candidates a tick should turn into Jobs."""

    max_papers: int = 1
    min_total: int | None = None
    require_gate: bool = True
    action: str = "build_bilingual"

    def __post_init__(self) -> None:
        if self.max_papers < 0:
            raise ValueError("max_papers must not be negative")
        if self.min_total is not None and self.min_total < 0:
            raise ValueError("min_total must not be negative")


def _score(entry: dict) -> int:
    value = (entry.get("score") or {}).get("total")
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def choose(issue: dict, *, known_candidate_ids: set[str],
           policy: AutoSelectPolicy) -> list[dict]:
    """Candidates to build now: profile-gated, not already jobbed, best score first.

    ``known_candidate_ids`` covers every candidate that already has *any* Job in this
    ledger, so a paper is never built twice by the daily loop (including cancelled or
    failed attempts that the operator already saw).
    """
    picks: list[dict] = []
    for entry in issue.get("candidates") or []:
        candidate_id = entry.get("candidateId")
        if not isinstance(candidate_id, str) or not candidate_id:
            continue
        if candidate_id in known_candidate_ids:
            continue
        score = entry.get("score") or {}
        if policy.require_gate and score.get("gatePassed") is not True:
            continue
        if policy.min_total is not None and _score(entry) < policy.min_total:
            continue
        if policy.action not in (entry.get("actions") or []):
            continue
        picks.append(entry)
    picks.sort(key=lambda entry: (-_score(entry), str(entry.get("candidateId"))))
    return picks[: policy.max_papers]


def plan(tick: dict, ledger, scope: tuple[str, str],
         policy: AutoSelectPolicy) -> list[dict]:
    """Turn the tick's freshly created issues into ``{candidateId, issueId}`` picks.

    Only issues created by *this* tick are considered: a replayed day was already
    offered once, and re-planning it would resurrect Jobs the operator may have
    cancelled on purpose.
    """
    known = set(ledger.candidates_with_jobs(scope))
    planned: list[dict] = []
    for issue_id in tick.get("created") or []:
        issue = ledger.get_issue(issue_id)
        if not issue:
            continue
        for entry in choose(issue, known_candidate_ids=known, policy=policy):
            planned.append({"candidateId": entry["candidateId"], "issueId": issue_id})
            known.add(entry["candidateId"])
            if len(planned) >= policy.max_papers:
                return planned
    return planned


def plan_issue(ledger, scope: tuple[str, str], issue_id: str,
               policy: AutoSelectPolicy) -> list[dict]:
    """Best eligible candidates for one existing issue.

    This is the fallback path after a paper-specific build failure: the failed
    candidate already owns a Job (in any state), so ``choose`` skips it and returns
    the next profile-gated candidate instead of retrying the same broken paper.
    """
    issue = ledger.get_issue(issue_id)
    if not issue:
        return []
    known = set(ledger.candidates_with_jobs(scope))
    return [{"candidateId": entry["candidateId"], "issueId": issue_id}
            for entry in choose(issue, known_candidate_ids=known, policy=policy)]
