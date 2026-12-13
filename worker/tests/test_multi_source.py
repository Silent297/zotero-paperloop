"""M2-3 tests: OpenAlex mapping, cross-source dedup and stale invalidation."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from worker.paperloop_worker.contracts import PROJECT_ROOT, Contract, read_json
from worker.paperloop_worker.ledger import Ledger
from worker.paperloop_worker.multi_source import (PaperRecord, apply_version_checks,
                                                  candidate_id_for, candidates_from_records,
                                                  from_arxiv_entry, from_openalex_work,
                                                  mark_stale, merge_records,
                                                  normalize_doi, normalize_title,
                                                  reconstruct_abstract, version_changed)
from worker.paperloop_worker.source_arxiv import ArxivEntry, source_only_score

FIXTURES = PROJECT_ROOT / "fixtures"


def arxiv_entry(**overrides) -> ArxivEntry:
    base = dict(arxiv_id="2612.17347", version="v1", title="MI-MMSearch: Multi-Image Benchmark",
                abstract="We introduce a benchmark.", authors=("A. Author", "B. Author"),
                published="2026-12-10T00:00:00Z", updated="2026-12-10T00:00:00Z",
                primary_category="cs.AI", categories=("cs.AI",),
                abs_url="https://arxiv.org/abs/2612.17347",
                pdf_url="https://arxiv.org/pdf/2612.17347", doi=None)
    base.update(overrides)
    return ArxivEntry(**base)


def openalex_work(**overrides) -> dict:
    work = {
        "id": "https://openalex.org/W1234567890",
        "doi": "https://doi.org/10.1234/ABC.5678",
        "title": "MI-MMSearch: Multi-Image Benchmark",
        "publication_date": "2026-12-10",
        "updated_date": "2026-12-11T00:00:00.000000",
        "authorships": [{"author": {"display_name": "A. Author"}},
                        {"author": {"display_name": "B. Author"}}],
        "abstract_inverted_index": {"We": [0], "introduce": [1], "a": [2], "benchmark.": [3]},
        "primary_location": {"landing_page_url": "https://example.org/paper",
                             "pdf_url": "https://example.org/paper.pdf"},
        "primary_topic": {"field": {"display_name": "Computer Science"}},
    }
    work.update(overrides)
    return work


class RecordTests(unittest.TestCase):
    def test_openalex_work_maps_to_a_neutral_record(self):
        record = from_openalex_work(openalex_work())
        self.assertEqual(record.source, "openalex")
        self.assertEqual(record.openalex_id, "W1234567890")
        self.assertEqual(record.doi, "10.1234/abc.5678")
        self.assertEqual(record.abstract, "We introduce a benchmark.")
        self.assertEqual(record.authors, ("A. Author", "B. Author"))
        self.assertEqual(record.url, "https://example.org/paper")

    def test_openalex_ids_arxiv_is_mapped_for_cross_source_matching(self):
        record = from_openalex_work(openalex_work(
            doi="https://doi.org/10.48550/arxiv.2612.17347",
            ids={"arxiv": "https://arxiv.org/abs/2612.17347v2"}))
        self.assertEqual(record.arxiv_id, "2612.17347")
        self.assertEqual(record.arxiv_version, "v2")

    def test_openalex_arxiv_doi_fallback_when_ids_are_missing(self):
        record = from_openalex_work(openalex_work(
            doi="https://doi.org/10.48550/arxiv.2612.17336", ids={}))
        self.assertEqual(record.arxiv_id, "2612.17336")
        self.assertIsNone(record.arxiv_version)

    def test_abstract_inverted_index_is_rebuilt_in_order(self):
        self.assertEqual(reconstruct_abstract({"b": [1], "a": [0], "c": [2]}), "a b c")
        self.assertEqual(reconstruct_abstract(None), "")

    def test_identity_normalization(self):
        self.assertEqual(normalize_doi("https://doi.org/10.1000/XYZ"), "10.1000/xyz")
        self.assertEqual(normalize_doi("doi:10.1000/XYZ"), "10.1000/xyz")
        self.assertEqual(normalize_title("  Multi-Image:  Benchmark! "), "multi image benchmark")


class FetchTests(unittest.TestCase):
    def test_parse_skips_entries_without_an_id(self):
        from worker.paperloop_worker.multi_source import parse_openalex_response

        records = parse_openalex_response({"results": [openalex_work(), {"title": "no id"}]})
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].openalex_id, "W1234567890")

    def test_fetch_uses_the_injected_opener_and_never_the_network(self):
        import json as jsonlib

        from worker.paperloop_worker.multi_source import fetch_openalex

        seen: list[str] = []

        def opener(url: str, _timeout: int) -> bytes:
            seen.append(url)
            return jsonlib.dumps({"results": [openalex_work()]}).encode("utf-8")

        records = fetch_openalex("2026-12-12", opener=opener, category="cs.AI")
        self.assertEqual(len(records), 1)
        self.assertIn("from_publication_date:2026-12-12", seen[0])
        self.assertIn("primary_topic.subfield.id:1702", seen[0])
        with self.assertRaises(ValueError):
            fetch_openalex("12/12/2026", opener=opener, category="cs.AI")

    def test_fetch_never_runs_unfiltered(self):
        import json as jsonlib

        from worker.paperloop_worker.multi_source import fetch_openalex

        def opener(_url: str, _timeout: int) -> bytes:
            return jsonlib.dumps({"results": [openalex_work()]}).encode("utf-8")

        with self.assertRaises(ValueError):
            fetch_openalex("2026-12-12", opener=opener)

    def test_topic_filter_maps_categories_and_falls_back_to_computer_science(self):
        from worker.paperloop_worker.multi_source import openalex_topic_filter

        self.assertEqual(openalex_topic_filter("cs.AI"), "primary_topic.subfield.id:1702")
        self.assertEqual(openalex_topic_filter("cs.CV"), "primary_topic.subfield.id:1707")
        self.assertEqual(openalex_topic_filter("cs.ZZ"), "primary_topic.field.id:17")
        self.assertEqual(openalex_topic_filter("stat.ML"), "primary_topic.field.id:17")
        self.assertEqual(openalex_topic_filter("cs.AI", "primary_topic.field.id:17"),
                         "primary_topic.field.id:17")
        with self.assertRaises(ValueError):
            openalex_topic_filter(None)
        with self.assertRaises(ValueError):
            openalex_topic_filter("  ")

    def test_topic_filter_covers_every_profile_category(self):
        from worker.paperloop_worker.multi_source import openalex_topic_filter

        self.assertEqual(openalex_topic_filter(categories=["cs.AI", "cs.CV"]),
                         "primary_topic.subfield.id:1702|1707")
        self.assertEqual(openalex_topic_filter(categories=["cs.CV", "cs.AI", "cs.AI"]),
                         "primary_topic.subfield.id:1702|1707")
        self.assertEqual(openalex_topic_filter(categories=["cs.AI", "cs.ZZ"]),
                         "primary_topic.field.id:17")
        self.assertEqual(openalex_topic_filter("cs.AI", categories=["cs.CV"]),
                         "primary_topic.subfield.id:1707")
        with self.assertRaises(ValueError):
            openalex_topic_filter(categories=[])

    def test_targeted_fetch_queries_arxiv_dois_and_dedupes(self):
        import json as jsonlib

        from worker.paperloop_worker.multi_source import fetch_openalex_for_arxiv

        seen: list[str] = []

        def opener(url: str, _timeout: int) -> bytes:
            seen.append(url)
            return jsonlib.dumps({"results": [
                {"id": "https://openalex.org/W1", "title": "One",
                 "ids": {"arxiv": "https://arxiv.org/abs/2612.17347"}},
                {"id": "https://openalex.org/W1", "title": "One duplicate"},
            ]}).encode("utf-8")

        records = fetch_openalex_for_arxiv(["2612.17347", "2612.17347v2", "2612.17336"],
                                           opener=opener, batch_size=2)
        self.assertEqual(len(seen), 1)
        self.assertIn("2612.17347", seen[0])
        self.assertIn("2612.17336", seen[0])
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].openalex_id, "W1")
        self.assertEqual(records[0].arxiv_id, "2612.17347")

    def test_targeted_fetch_without_ids_never_calls_the_network(self):
        from worker.paperloop_worker.multi_source import fetch_openalex_for_arxiv

        def opener(_url: str, _timeout: int) -> bytes:
            raise AssertionError("the network must not be used")

        self.assertEqual(fetch_openalex_for_arxiv([], opener=opener), [])

    def test_read_url_retries_an_incomplete_response(self):
        import http.client
        from unittest.mock import patch

        from worker.paperloop_worker.multi_source import _read_url

        calls = []

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b"{}"

        def fake(_request, timeout):
            calls.append(timeout)
            if len(calls) == 1:
                raise http.client.IncompleteRead(b"partial")
            return Response()

        with patch("worker.paperloop_worker.multi_source.urllib.request.urlopen",
                   side_effect=fake):
            self.assertEqual(_read_url("https://example.invalid", 5), b"{}")
        self.assertEqual(len(calls), 2)


class MergeTests(unittest.TestCase):
    def test_same_doi_from_two_sources_keeps_one_record(self):
        report = merge_records([from_arxiv_entry(arxiv_entry(doi="https://doi.org/10.1234/abc.5678")),
                                from_openalex_work(openalex_work())])
        self.assertEqual(len(report.records), 1)
        merged = report.records[0]
        self.assertEqual(merged.source, "arxiv")  # arXiv wins the identity
        self.assertEqual(merged.openalex_id, "W1234567890")
        self.assertEqual(merged.also_seen_in, ("openalex",))
        self.assertEqual(report.to_dict()["merged"][0]["matchedOn"], "doi")

    def test_title_fallback_matches_when_no_identifier_is_shared(self):
        report = merge_records([from_arxiv_entry(arxiv_entry()),
                                from_openalex_work(openalex_work(doi=None))])
        self.assertEqual(len(report.records), 1)
        self.assertEqual(report.to_dict()["merged"][0]["matchedOn"], "title")

    def test_different_papers_stay_separate(self):
        report = merge_records([from_arxiv_entry(arxiv_entry()),
                                from_openalex_work(openalex_work(
                                    doi="10.9999/other", title="A completely different work"))])
        self.assertEqual(len(report.records), 2)
        self.assertEqual(report.merged, [])


class CandidateTests(unittest.TestCase):
    def test_candidates_carry_the_right_identity_per_source(self):
        records = merge_records([from_arxiv_entry(arxiv_entry())]).records
        records.append(from_openalex_work(openalex_work(doi="10.9999/other",
                                                        title="Another work")))
        candidates = candidates_from_records(records, issue_id="issue-1", profile_id="p",
                                             scorer=source_only_score)
        ids = [item["candidateId"] for item in candidates]
        self.assertEqual(ids, ["arxiv:2612.17347", "openalex:W1234567890"])
        self.assertEqual(candidates[1]["identifiers"]["openalexId"], "W1234567890")
        self.assertEqual(candidates[1]["source"]["name"], "openalex")
        self.assertIn("profile=p", candidates[0]["why"]["comment"])

    def test_candidate_matches_the_v01_contract(self):
        contract = Contract(PROJECT_ROOT / "contracts")
        records = merge_records([from_arxiv_entry(arxiv_entry())]).records
        candidate = candidates_from_records(records, issue_id="issue-1", profile_id="p",
                                            scorer=source_only_score)[0]
        contract.validate("Candidate", candidate)

    def test_candidate_id_never_collides_across_sources(self):
        arxiv = from_arxiv_entry(arxiv_entry())
        openalex = from_openalex_work(openalex_work(doi="10.9999/other", title="Other"))
        self.assertNotEqual(candidate_id_for(arxiv), candidate_id_for(openalex))


class IssueTests(unittest.TestCase):
    def test_issue_keeps_one_candidate_per_paper_and_lists_every_source(self):
        from worker.paperloop_worker.daily_issue import IssueProfile
        from worker.paperloop_worker.multi_source import build_multi_source_issue

        issue = build_multi_source_issue(
            [from_arxiv_entry(arxiv_entry(doi="https://doi.org/10.1234/abc.5678")),
             from_openalex_work(openalex_work())],
            local_date="2026-12-12", time_zone="Asia/Shanghai",
            profile=IssueProfile(profile_id="multi", max_candidates=20))
        self.assertEqual(len(issue["candidates"]), 1)
        self.assertEqual([item["name"] for item in issue["sources"]], ["arxiv", "openalex"])
        Contract(PROJECT_ROOT / "contracts").validate("DailyIssue", issue)

    def test_issue_is_deterministic_for_the_same_input(self):
        from worker.paperloop_worker.daily_issue import IssueProfile
        from worker.paperloop_worker.multi_source import build_multi_source_issue

        records = [from_arxiv_entry(arxiv_entry())]
        first = build_multi_source_issue(records, local_date="2026-12-12",
                                         time_zone="Asia/Shanghai",
                                         profile=IssueProfile(profile_id="multi"))
        second = build_multi_source_issue(records, local_date="2026-12-12",
                                          time_zone="Asia/Shanghai",
                                          profile=IssueProfile(profile_id="multi"))
        self.assertEqual(first["issueId"], second["issueId"])
        self.assertEqual(first["snapshotHash"], second["snapshotHash"])

    def test_candidate_cap_applies_after_deduplication(self):
        from worker.paperloop_worker.daily_issue import IssueProfile
        from worker.paperloop_worker.multi_source import build_multi_source_issue

        records = [from_arxiv_entry(arxiv_entry()),
                   from_openalex_work(openalex_work())] + [
            from_arxiv_entry(arxiv_entry(arxiv_id=f"2612.9999{index}",
                                         title=f"Another paper {index}"))
            for index in range(3)]
        issue = build_multi_source_issue(records, local_date="2026-12-12",
                                         time_zone="Asia/Shanghai",
                                         profile=IssueProfile(profile_id="multi", max_candidates=2))
        self.assertEqual(len(issue["candidates"]), 2)


class StaleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT / "worker/tests")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ledger = self.enterContext(Ledger(self.root / "ledger.sqlite3",
                                               Contract(PROJECT_ROOT / "contracts")))

    def test_version_or_update_bump_is_detected(self):
        current = from_arxiv_entry(arxiv_entry(version="v2", updated="2026-12-12T00:00:00Z"))
        self.assertTrue(version_changed("v1", "2026-12-10T00:00:00Z", current)["stale"])
        same = from_arxiv_entry(arxiv_entry())
        self.assertFalse(version_changed("v1", "2026-12-10T00:00:00Z", same)["stale"])

    def test_marking_stale_flips_the_artifact_and_stops_claiming_ready(self):
        ready = read_json(FIXTURES / "jobs/ready.json")
        self.ledger.seed_job(ready, ("synthetic-profile", "synthetic-zotero-instance"))
        result = mark_stale(self.ledger, ready["jobId"], ["version v1 -> v2"])
        self.assertEqual(len(result["changed"]), 1)
        stored = self.ledger.get_job(ready["jobId"])
        bilingual = next(item for item in stored["artifacts"] if item["role"] == "bilingual_pdf")
        self.assertEqual(bilingual["status"], "stale")
        self.assertEqual(bilingual["quality"]["staleReasons"], ["version v1 -> v2"])
        self.assertEqual(stored["state"], "degraded")

    def test_unknown_job_is_refused(self):
        with self.assertRaises(Exception):
            mark_stale(self.ledger, "job-missing", ["x"])

    def test_version_check_marks_a_ready_build_stale(self):
        ready = read_json(FIXTURES / "jobs/ready.json")
        bilingual = next(item for item in ready["artifacts"] if item["role"] == "bilingual_pdf")
        bilingual["quality"] = {**(bilingual.get("quality") or {}), "sourceVersion": "v1"}
        scope = ("synthetic-profile", "synthetic-zotero-instance")
        self.ledger.seed_job(ready, scope)
        current = from_arxiv_entry(arxiv_entry(arxiv_id="0000.00001", version="v2",
                                               updated="2026-12-12T00:00:00Z"))
        checked = apply_version_checks(self.ledger, [current], scope)
        self.assertEqual(len(checked), 1)
        self.assertTrue(checked[0]["stale"])
        self.assertEqual(checked[0]["reasons"], ["version v1 -> v2"])
        stored = self.ledger.get_job(ready["jobId"])
        self.assertEqual(stored["state"], "degraded")
        self.assertEqual(next(item for item in stored["artifacts"]
                              if item["role"] == "bilingual_pdf")["status"], "stale")

    def test_version_check_leaves_jobs_without_build_metadata_untouched(self):
        ready = read_json(FIXTURES / "jobs/ready.json")
        scope = ("synthetic-profile", "synthetic-zotero-instance")
        self.ledger.seed_job(ready, scope)
        current = from_arxiv_entry(arxiv_entry(arxiv_id="0000.00001", version="v2"))
        self.assertEqual(apply_version_checks(self.ledger, [current], scope), [])
        self.assertEqual(self.ledger.get_job(ready["jobId"])["state"], "ready")


if __name__ == "__main__":
    unittest.main()
