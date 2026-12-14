"""Auto-selection: which scored candidates the daily loop builds by itself."""
from __future__ import annotations

import unittest

from worker.paperloop_worker.auto_select import AutoSelectPolicy, choose


def candidate(candidate_id: str, total: int, *, gate: bool = True,
              actions: tuple[str, ...] = ("build_bilingual",)) -> dict:
    return {
        "candidateId": candidate_id,
        "actions": list(actions),
        "score": {"total": total, "gatePassed": gate},
    }


def issue(*candidates: dict) -> dict:
    return {"issueId": "issue-1", "localDate": "2026-12-14", "candidates": list(candidates)}


class ChooseTests(unittest.TestCase):
    def test_a_failed_profile_gate_is_never_selected(self):
        picks = choose(issue(candidate("arxiv:a", 90, gate=False), candidate("arxiv:b", 70)),
                       known_candidate_ids=set(), policy=AutoSelectPolicy(max_papers=5))
        self.assertEqual([entry["candidateId"] for entry in picks], ["arxiv:b"])

    def test_the_best_score_wins_and_the_cap_is_respected(self):
        picks = choose(issue(candidate("arxiv:a", 55), candidate("arxiv:b", 88),
                             candidate("arxiv:c", 71)),
                       known_candidate_ids=set(), policy=AutoSelectPolicy(max_papers=2))
        self.assertEqual([entry["candidateId"] for entry in picks], ["arxiv:b", "arxiv:c"])

    def test_a_candidate_that_already_has_a_job_is_skipped(self):
        picks = choose(issue(candidate("arxiv:a", 99), candidate("arxiv:b", 80)),
                       known_candidate_ids={"arxiv:a"}, policy=AutoSelectPolicy())
        self.assertEqual([entry["candidateId"] for entry in picks], ["arxiv:b"])

    def test_a_candidate_without_the_action_is_skipped(self):
        picks = choose(issue(candidate("arxiv:a", 99, actions=("import_original",))),
                       known_candidate_ids=set(), policy=AutoSelectPolicy())
        self.assertEqual(picks, [])

    def test_a_minimum_score_overrides_the_gate(self):
        picks = choose(issue(candidate("arxiv:a", 50), candidate("arxiv:b", 75)),
                       known_candidate_ids=set(),
                       policy=AutoSelectPolicy(max_papers=3, min_total=60))
        self.assertEqual([entry["candidateId"] for entry in picks], ["arxiv:b"])

    def test_zero_papers_selects_nothing(self):
        picks = choose(issue(candidate("arxiv:a", 99)), known_candidate_ids=set(),
                       policy=AutoSelectPolicy(max_papers=0))
        self.assertEqual(picks, [])


if __name__ == "__main__":
    unittest.main()
