"""Offline tests for the M2 arXiv source and immutable DailyIssue builder."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
import urllib.parse
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from worker.paperloop_worker.__main__ import main
from worker.paperloop_worker.contracts import PROJECT_ROOT, Contract
from worker.paperloop_worker.daily_issue import IssueProfile, build_issue, ensure_issue
from worker.paperloop_worker.ledger import Ledger
import urllib.error

from worker.paperloop_worker.source_arxiv import (
    ArxivUnavailable,
    fetch_entries_for_day,
    parse_atom,
)

XML = Path(__file__).parent / "data/arxiv_sample.xml"


def gate_score(entry, computed_at: str) -> dict:
    return {
        "total": 80,
        "grade": "A",
        "dimensions": {"topic": 30, "method": 15, "source": 15,
                       "network": 5, "application": 8, "archive": 7},
        "weights": {"topic": 35, "method": 20, "source": 15,
                    "network": 10, "application": 10, "archive": 10},
        "gatePassed": True,
        "gateReason": None,
        "scorerVersion": "test-gate-v1",
        "computedAt": computed_at,
    }


class DailyIssueTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.contract = Contract(PROJECT_ROOT / "contracts")
        self.ledger = self.enterContext(Ledger(self.root / "ledger.sqlite3", self.contract))
        self.entries = parse_atom(XML.read_bytes(), source_id="cs.AI")

    def profile(self) -> IssueProfile:
        return IssueProfile(profile_id="synthetic-profile", profile_version="profile-v1",
                            categories=("cs.AI",), max_candidates=20)

    def test_parse_normalizes_atom_fields_and_versions(self):
        self.assertEqual(len(self.entries), 2)
        first = self.entries[0]
        self.assertEqual((first.arxiv_id, first.version), ("2501.00001", "2"))
        self.assertEqual(first.title, "A Test Paper with a Wrapped Title")
        self.assertEqual(first.authors, ("Alice Example", "Bob Example"))
        self.assertEqual(first.primary_category, "cs.AI")
        self.assertEqual(first.doi, "10.1234/example.one")
        self.assertEqual(first.published[:10], "2026-01-02")
        self.assertTrue(first.pdf_url.endswith("2501.00001v2"))

    def test_build_issue_is_contract_valid_and_gated_by_injected_scorer(self):
        issue = build_issue(self.entries, local_date="2026-01-03", time_zone="Asia/Shanghai",
                            profile=self.profile(), scorer=gate_score,
                            now="2026-01-03T00:00:00+00:00")
        self.contract.validate("DailyIssue", issue)
        self.assertEqual(len(issue["candidates"]), 2)
        candidate = issue["candidates"][0]
        self.contract.validate("Candidate", candidate)
        self.assertIn("build_bilingual", candidate["actions"])
        self.assertEqual(candidate["score"]["scorerVersion"], "test-gate-v1")
        self.assertEqual(candidate["candidateId"], "arxiv:2501.00001")
        self.assertEqual(candidate["issueId"], issue["issueId"])

    def test_source_only_scorer_never_claims_quality(self):
        issue = build_issue(self.entries, local_date="2026-01-03", time_zone="Asia/Shanghai",
                            profile=self.profile(), now="2026-01-03T00:00:00+00:00")
        self.assertEqual(issue["candidates"][0]["actions"], ["ignore", "later"])
        self.assertFalse(issue["candidates"][0]["score"]["gatePassed"])
        self.assertEqual(issue["candidates"][0]["score"]["scorerVersion"], "source-only-v1")

    def test_duplicate_arxiv_entries_are_collapsed(self):
        issue = build_issue([*self.entries, self.entries[0]], local_date="2026-01-03",
                            time_zone="Asia/Shanghai", profile=self.profile(), scorer=gate_score,
                            now="2026-01-03T00:00:00+00:00")
        self.assertEqual([candidate["candidateId"] for candidate in issue["candidates"]],
                         ["arxiv:2501.00001", "arxiv:2501.00002"])

    def test_empty_day_is_a_valid_issue(self):
        issue = build_issue([], local_date="2026-01-04", time_zone="UTC",
                            profile=self.profile(), now="2026-01-04T00:00:00+00:00")
        self.contract.validate("DailyIssue", issue)
        self.assertEqual(issue["candidates"], [])
        self.assertEqual(issue["localDate"], "2026-01-04")

    def test_failed_source_keeps_explicit_status_and_warning(self):
        issue = build_issue([], local_date="2026-01-05", time_zone="UTC",
                            profile=self.profile(), source_status="failed",
                            warnings=["SOURCE_UNAVAILABLE"], now="2026-01-05T00:00:00+00:00")
        self.assertEqual(issue["sources"][0]["status"], "failed")
        self.assertEqual(issue["warnings"], ["SOURCE_UNAVAILABLE"])

    def test_ensure_issue_is_idempotent_and_keeps_the_first_snapshot(self):
        first = build_issue(self.entries, local_date="2026-01-03", time_zone="Asia/Shanghai",
                            profile=self.profile(), scorer=gate_score,
                            now="2026-01-03T00:00:00+00:00")
        stored, created = ensure_issue(self.ledger, first)
        self.assertTrue(created)
        second = {**first, "generatedAt": "2026-01-03T01:00:00+00:00"}
        stored_again, created_again = ensure_issue(self.ledger, second)
        self.assertFalse(created_again)
        self.assertEqual(stored_again["generatedAt"], "2026-01-03T00:00:00+00:00")
        self.assertEqual(stored_again["issueId"], first["issueId"])
        self.assertEqual(self.ledger.db.execute("SELECT COUNT(*) FROM issues").fetchone()[0], 1)
        self.assertEqual(sum(event["name"] == "issue.updated" for event in self.ledger.events_since(0)), 1)

    def test_cli_publishes_one_issue_and_replays_without_duplication(self):
        args = ["daily-issue", "--root", str(self.root), "--xml", str(XML), "--date", "2026-01-03"]
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(args), 0)
            self.assertEqual(main(args), 0)
        snapshot = json.loads((self.root / "snapshots/latest.json").read_text(encoding="utf-8"))
        self.assertEqual(len(snapshot["issues"]), 1)
        self.assertEqual(len(snapshot["issues"][0]["candidates"]), 2)

    def test_malformed_xml_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_atom(b"<feed><entry></feed>")


class DayFetchTests(unittest.TestCase):
    """A tick must fetch the day it claims, not the newest page of the feed."""

    def test_fetch_for_day_queries_that_exact_day(self):
        with patch("worker.paperloop_worker.source_arxiv.urllib.request.urlopen",
                   return_value=io.BytesIO(XML.read_bytes())) as opened:
            entries = fetch_entries_for_day("cs.AI", "2026-12-10", max_results=5)
        query = urllib.parse.unquote_plus(opened.call_args.args[0].full_url)
        self.assertIn("cat:cs.AI AND submittedDate:[202612100000 TO 202612102359]", query)
        self.assertTrue(entries)

    def test_fetch_for_day_rejects_a_bad_date(self):
        with self.assertRaises(ValueError):
            fetch_entries_for_day("cs.AI", "2026-12")
        with self.assertRaises(ValueError):
            fetch_entries_for_day("cs.AI", "2026-12-10", max_results=0)



class DayFetchRetryTests(unittest.TestCase):
    """arXiv rate-limits and drops connections; a tick must survive both."""

    def test_a_rate_limited_response_is_retried(self):
        calls = {"n": 0}

        def opener(request, timeout=0):
            calls["n"] += 1
            if calls["n"] < 3:
                raise urllib.error.HTTPError(request.full_url, 503, "Rate exceeded",
                                             {}, io.BytesIO(b"Rate exceeded."))
            return io.BytesIO(XML.read_bytes())

        with patch("worker.paperloop_worker.source_arxiv.urllib.request.urlopen",
                   side_effect=opener):
            entries = fetch_entries_for_day("cs.AI", "2026-12-10", max_results=5,
                                            sleep=lambda _seconds: None, min_interval=0)
        self.assertEqual(calls["n"], 3)
        self.assertTrue(entries)

    def test_a_retry_after_header_is_respected(self):
        slept: list[float] = []

        def opener(request, timeout=0):
            if not slept:
                headers = {"Retry-After": "7"}
                raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests",
                                             headers, io.BytesIO(b"slow down"))
            return io.BytesIO(XML.read_bytes())

        with patch("worker.paperloop_worker.source_arxiv.urllib.request.urlopen",
                   side_effect=opener):
            fetch_entries_for_day("cs.AI", "2026-12-10", max_results=5,
                                  sleep=slept.append, min_interval=0)
        self.assertEqual(slept, [7.0])

    def test_a_persistent_outage_raises_after_every_attempt(self):
        def opener(request, timeout=0):
            raise urllib.error.HTTPError(request.full_url, 503, "Rate exceeded",
                                         {}, io.BytesIO(b"Rate exceeded."))

        with patch("worker.paperloop_worker.source_arxiv.urllib.request.urlopen",
                   side_effect=opener):
            with self.assertRaises(ArxivUnavailable) as caught:
                fetch_entries_for_day("cs.AI", "2026-12-10", max_results=5, attempts=3,
                                      sleep=lambda _seconds: None, min_interval=0)
        self.assertIn("HTTP 503", str(caught.exception))

if __name__ == "__main__":
    unittest.main()
