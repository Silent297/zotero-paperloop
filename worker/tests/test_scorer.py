"""Tests for the deterministic M2 keyword profile scorer."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from worker.paperloop_worker.contracts import PROJECT_ROOT
from worker.paperloop_worker.daily_issue import IssueProfile, build_issue
from worker.paperloop_worker.scorer import Profile, load_profile, profile_scorer, score_entry
from worker.paperloop_worker.source_arxiv import parse_atom

XML = Path(__file__).parent / "data/arxiv_sample.xml"
NOW = "2026-01-03T00:00:00+00:00"


class ScorerTests(unittest.TestCase):
    def setUp(self):
        self.entries = parse_atom(XML.read_bytes(), source_id="cs.AI")
        self.profile = Profile(
            profile_id="synthetic-profile",
            profile_version="profile-v1",
            topics=("test", "paper", "abstract"),
            methods=("wrapped",),
            applications=("test", "paper"),
            categories=("cs.AI",),
        )

    def test_matching_profile_gates_candidate(self):
        score = score_entry(self.entries[0], self.profile, NOW)
        self.assertTrue(score["gatePassed"])
        self.assertEqual(score["scorerVersion"], "keyword-profile-v1")
        self.assertGreaterEqual(score["dimensions"]["topic"], 15)
        self.assertGreaterEqual(score["total"], 55)

    def test_non_matching_profile_does_not_fake_quality(self):
        profile = Profile(profile_id="empty", profile_version="v1",
                          topics=("quantum-entanglement-not-present",), categories=("cs.AI",))
        score = score_entry(self.entries[0], profile, NOW)
        self.assertFalse(score["gatePassed"])
        self.assertIn("topic", score["gateReason"])

    def test_profile_loader_and_issue_actions(self):
        with tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests") as temp:
            path = Path(temp) / "profile.json"
            path.write_text(json.dumps({
                "profileId": "synthetic-profile",
                "profileVersion": "profile-v1",
                "topics": ["test", "paper", "abstract"],
                "methods": ["wrapped"],
                "applications": ["test", "paper"],
                "categories": ["cs.AI"],
                "minTotal": 55,
                "minTopic": 15,
            }), encoding="utf-8")
            profile = load_profile(path)
        issue = build_issue(self.entries, local_date="2026-01-03", time_zone="Asia/Shanghai",
                            profile=IssueProfile(profile_id=profile.profile_id,
                                                 profile_version=profile.profile_version,
                                                 categories=profile.categories),
                            scorer=profile_scorer(profile), now=NOW)
        self.assertIn("build_bilingual", issue["candidates"][0]["actions"])
        self.assertTrue(issue["candidates"][0]["score"]["gatePassed"])


if __name__ == "__main__":
    unittest.main()
