"""M2-3 evidence: a real OpenAlex fetch, cross-source dedup and stale invalidation."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(next(
    parent for parent in Path(__file__).resolve().parents
    if (parent / "worker" / "paperloop_worker").is_dir())))

from worker.paperloop_worker.contracts import PROJECT_ROOT, Contract, read_json
from worker.paperloop_worker.ledger import Ledger
from worker.paperloop_worker.multi_source import (candidates_from_records, fetch_openalex,
                                                  from_arxiv_entry, from_openalex_work,
                                                  mark_stale, merge_records, version_changed)
from worker.paperloop_worker.source_arxiv import ArxivEntry, source_only_score

OUT = PROJECT_ROOT / "worker/validation/m2-multi-source"
FIXTURES = PROJECT_ROOT / "fixtures"

ARXIV = ArxivEntry(arxiv_id="2612.17347", version="v1",
                   title="MI-MMSearch: Multi-Image Vision Centric Benchmark",
                   abstract="We introduce MI-MMSearch, a benchmark of 339 questions.",
                   authors=("A. Author",), published="2026-12-10T00:00:00Z",
                   updated="2026-12-10T00:00:00Z", primary_category="cs.AI",
                   categories=("cs.AI",), abs_url="https://arxiv.org/abs/2612.17347",
                   pdf_url="https://arxiv.org/pdf/2612.17347",
                   doi="https://doi.org/10.1234/mmsearch.2026")

OPENALEX_WORK = {
    "id": "https://openalex.org/W4400000001",
    "doi": "https://doi.org/10.1234/MMSEARCH.2026",
    "title": "MI-MMSearch: Multi-Image Vision Centric Benchmark",
    "publication_date": "2026-12-10",
    "authorships": [{"author": {"display_name": "A. Author"}}],
    "abstract_inverted_index": {"We": [0], "introduce": [1], "a": [2], "benchmark.": [3]},
    "primary_location": {"landing_page_url": "https://openalex.org/W4400000001"},
}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "ledger.sqlite3").unlink(missing_ok=True)  # every run starts clean
    contract = Contract(PROJECT_ROOT / "contracts")
    report: dict = {"task": "M2-3"}

    # 1) Adapter against the real API; a network failure is reported, never faked.
    try:
        live = fetch_openalex("2026-12-10", per_page=5, category="cs.AI")
        report["openalexLive"] = {"ok": True, "records": len(live),
                                  "sample": [{"id": item.openalex_id, "doi": item.doi,
                                              "title": item.title[:80]} for item in live[:3]]}
    except Exception as exc:  # noqa: BLE001 - the evidence must record the failure
        report["openalexLive"] = {"ok": False, "error": type(exc).__name__, "detail": str(exc)[:200]}

    # 2) Cross-source dedup on a shared DOI.
    arxiv_record = from_arxiv_entry(ARXIV)
    openalex_record = from_openalex_work(OPENALEX_WORK)
    merged = merge_records([arxiv_record, openalex_record])
    report["merge"] = {"input": 2, **merged.to_dict(),
                       "record": {"source": merged.records[0].source,
                                  "arxivId": merged.records[0].arxiv_id,
                                  "doi": merged.records[0].doi,
                                  "openalexId": merged.records[0].openalex_id,
                                  "alsoSeenIn": list(merged.records[0].also_seen_in)}}

    # 3) Candidates for both sources must satisfy the v0.1 contract.
    separate = merge_records([arxiv_record,
                              from_openalex_work({**OPENALEX_WORK,
                                                  "id": "https://openalex.org/W4400000002",
                                                  "doi": "https://doi.org/10.9999/other",
                                                  "title": "A different work"})])
    candidates = candidates_from_records(separate.records, issue_id="issue-m2-3",
                                         profile_id="multi-source-demo",
                                         scorer=source_only_score)
    for candidate in candidates:
        contract.validate("Candidate", candidate)
    report["candidates"] = [{"candidateId": item["candidateId"],
                             "source": item["source"]["name"],
                             "identifiers": item["identifiers"],
                             "actions": item["actions"]} for item in candidates]

    # 4) A newer version invalidates a ready artifact.
    ledger = Ledger(OUT / "ledger.sqlite3", contract)
    ready = read_json(FIXTURES / "jobs/ready.json")
    if ledger.get_job(ready["jobId"]) is None:
        ledger.seed_job(ready, ("synthetic-profile", "synthetic-zotero-instance"))
    newer = from_arxiv_entry(ArxivEntry(**{**ARXIV.__dict__, "version": "v2",
                                           "updated": "2026-12-12T00:00:00Z"}))
    comparison = version_changed("v1", "2026-12-10T00:00:00Z", newer)
    mark = mark_stale(ledger, ready["jobId"], comparison["reasons"])
    stored = ledger.get_job(ready["jobId"])
    bilingual = next(item for item in stored["artifacts"] if item["role"] == "bilingual_pdf")
    report["stale"] = {"comparison": comparison, "marked": mark,
                       "artifactStatus": bilingual["status"],
                       "jobState": stored["state"],
                       "qualityReasons": (bilingual.get("quality") or {}).get("staleReasons")}

    target = OUT / "result.json"
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"report": str(target), "live": report["openalexLive"],
                      "merge": report["merge"], "candidates": len(candidates),
                      "stale": report["stale"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
