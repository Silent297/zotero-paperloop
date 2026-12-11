"""Deterministic keyword profile scorer (M2-0.3b).

This is deliberately small and inspectable, not a learned model. It exists so a
candidate can become selectable without inventing quality: every score is
recomputable from the profile and the arXiv metadata. The six dimensions keep the
contract's weights; missing signals stay at zero.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .source_arxiv import ArxivEntry


@dataclass(frozen=True)
class Profile:
    profile_id: str
    profile_version: str
    topics: tuple[str, ...] = ()
    methods: tuple[str, ...] = ()
    applications: tuple[str, ...] = ()
    categories: tuple[str, ...] = ("cs.AI",)
    min_total: int = 55
    min_topic: int = 15

    def __post_init__(self):
        if not self.profile_id or not self.profile_version:
            raise ValueError("profile id/version must be non-empty")
        if not 0 <= self.min_total <= 100 or not 0 <= self.min_topic <= 35:
            raise ValueError("profile thresholds are out of range")


def load_profile(path: Path) -> Profile:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("profile JSON must be an object")
    return Profile(
        profile_id=str(data["profileId"]),
        profile_version=str(data["profileVersion"]),
        topics=tuple(str(value) for value in data.get("topics", [])),
        methods=tuple(str(value) for value in data.get("methods", [])),
        applications=tuple(str(value) for value in data.get("applications", [])),
        categories=tuple(str(value) for value in data.get("categories", ["cs.AI"])),
        min_total=int(data.get("minTotal", 55)),
        min_topic=int(data.get("minTopic", 15)),
    )


def _hits(text: str, terms: tuple[str, ...]) -> int:
    lowered = text.lower()
    return sum(1 for term in terms if term.strip() and term.lower() in lowered)


def _age_days(published: str | None, computed_at: str) -> int | None:
    if not published:
        return None
    try:
        when = datetime.fromisoformat(published.replace("Z", "+00:00"))
        now = datetime.fromisoformat(computed_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return max(0, (now - when).days)


def score_entry(entry: ArxivEntry, profile: Profile, computed_at: str) -> dict:
    text = f"{entry.title} {entry.abstract}"
    topic_hits = _hits(text, profile.topics)
    method_hits = _hits(text, profile.methods)
    application_hits = _hits(text, profile.applications)
    topic = min(35, 7 * topic_hits)
    method = min(20, 5 * method_hits)
    source = 15 if entry.primary_category in profile.categories else 0
    application = min(10, 5 * application_hits)
    age = _age_days(entry.published, computed_at)
    archive = 10 if age is not None and age <= 14 else 6 if age is not None and age <= 60 else 2 if age is not None else 0
    dimensions = {"topic": topic, "method": method, "source": source, "network": 0,
                  "application": application, "archive": archive}
    total = sum(dimensions.values())
    reasons = []
    if topic < profile.min_topic:
        reasons.append(f"topic {topic} < {profile.min_topic}")
    if source == 0:
        reasons.append("primary category outside profile")
    if total < profile.min_total:
        reasons.append(f"total {total} < {profile.min_total}")
    gate_passed = not reasons
    grade = "A" if total >= 80 else "B" if total >= 65 else "C" if total >= 55 else "D"
    return {
        "total": total,
        "grade": grade,
        "dimensions": dimensions,
        "weights": {"topic": 35, "method": 20, "source": 15, "network": 10,
                    "application": 10, "archive": 10},
        "gatePassed": gate_passed,
        "gateReason": "; ".join(reasons) if reasons else None,
        "scorerVersion": "keyword-profile-v1",
        "computedAt": computed_at,
    }


def profile_scorer(profile: Profile):
    def score(entry: ArxivEntry, computed_at: str) -> dict:
        return score_entry(entry, profile, computed_at)
    return score
