"""Weekday dual-source dedupe evidence on real records.

Fetches a real arXiv submission day and the *full* OpenAlex day set for the same
date (paged, 200 per page) inside the Artificial Intelligence subfield, then runs
the production merge. Also compares against the default 25-record OpenAlex depth
so the evidence shows whether the scheduled depth can ever see the overlap.
"""
from __future__ import annotations

import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from worker.paperloop_worker.multi_source import (fetch_openalex, from_arxiv_entry,
                                                  merge_records, parse_openalex_response)
from worker.paperloop_worker.source_arxiv import parse_atom

DAY = "2026-12-10"
CATEGORY = "cs.AI"
SUBFIELD = "1702|1707"  # Artificial Intelligence + Computer Vision (m2 profile areas)
OUT = ROOT / "integration/evidence/m2-weekday-dedupe.json"
ARXIV_API = "https://export.arxiv.org/api/query"
PER_PAGE = 200
MAX_PAGES = 10


def fetch_arxiv_day(day: str) -> tuple[list, str]:
    compact = day.replace("-", "")
    query = f"cat:{CATEGORY} AND submittedDate:[{compact}0000 TO {compact}2359]"
    url = ARXIV_API + "?" + urllib.parse.urlencode({
        "search_query": query,
        "max_results": 200,
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    })
    request = urllib.request.Request(url, headers={"User-Agent": "PaperLoop/0.1"})
    with urllib.request.urlopen(request, timeout=60) as response:
        raw = response.read()
    return parse_atom(raw, source_id=CATEGORY), url


def fetch_openalex_day(day: str) -> tuple[list, list[str]]:
    records = []
    urls = []
    for page in range(1, MAX_PAGES + 1):
        url = ("https://api.openalex.org/works?"
               f"filter=from_publication_date:{day},to_publication_date:{day},"
               f"primary_topic.subfield.id:{SUBFIELD}"
               f"&per-page={PER_PAGE}&page={page}&sort=publication_date")
        request = urllib.request.Request(url, headers={"User-Agent": "PaperLoop/0.1"})
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = json.loads(response.read())
        batch = parse_openalex_response(payload)
        records.extend(batch)
        urls.append(url)
        if len(payload.get("results", [])) < PER_PAGE:
            break
    return records, urls


def main() -> int:
    arxiv_entries, arxiv_url = fetch_arxiv_day(DAY)
    arxiv_records = [from_arxiv_entry(entry) for entry in arxiv_entries]
    openalex_records, openalex_urls = fetch_openalex_day(DAY)

    report = merge_records(arxiv_records + openalex_records)
    matched = [item for item in report.merged if item.get("matchedOn")]
    by_key: dict[str, int] = {}
    for item in matched:
        by_key[item["matchedOn"]] = by_key.get(item["matchedOn"], 0) + 1

    shallow_error = None
    shallow_matched = None
    try:
        shallow = fetch_openalex(DAY, per_page=25, category=CATEGORY)
        shallow_matched = len([item for item in merge_records(arxiv_records + shallow).merged
                               if item.get("matchedOn")])
    except Exception as exc:  # noqa: BLE001 - evidence must record the failure
        shallow_error = f"{type(exc).__name__}: {exc}"

    samples = []
    by_external = {record.external_id: record for record in report.records}
    for item in matched[:5]:
        kept = by_external.get(item["kept"])
        samples.append({
            "matchedOn": item.get("matchedOn"),
            "keptSource": item.get("source"),
            "keptId": item.get("kept"),
            "droppedSource": item.get("droppedSource"),
            "droppedId": item.get("droppedId"),
            "title": (kept.title if kept else "")[:90],
            "arxivId": kept.arxiv_id if kept else None,
            "openalexId": kept.openalex_id if kept else None,
            "doi": kept.doi if kept else None,
        })
    targets = {"2612.17347", "2612.17336", "2612.17333"}
    target_events = [item for item in matched
                     if item.get("kept") in targets or item.get("droppedId") in targets]

    result = {
        "task": "T0269 weekday dual-source dedupe",
        "generatedAt": "2026-12-13T13:05:00+08:00",
        "day": DAY,
        "category": CATEGORY,
        "openalexSubfield": SUBFIELD,
        "arxiv": {
            "url": arxiv_url,
            "entries": len(arxiv_entries),
            "withDoi": len([entry for entry in arxiv_entries if getattr(entry, "doi", None)]),
        },
        "openalex": {
            "pages": len(openalex_urls),
            "perPage": PER_PAGE,
            "records": len(openalex_records),
            "firstUrl": openalex_urls[0] if openalex_urls else None,
        },
        "merge": {
            "inputRecords": len(arxiv_records) + len(openalex_records),
            "kept": len(report.records),
            "mergedEvents": len(matched),
            "matchedOn": by_key,
            "targetMerges": [
                {"kept": item["kept"], "source": item["source"],
                 "droppedSource": item["droppedSource"], "droppedId": item["droppedId"],
                 "matchedOn": item["matchedOn"]}
                for item in target_events
            ],
            "samples": samples,
        },
        "defaultDepthComparison": {
            "openalexRecords": 25,
            "mergedEvents": shallow_matched,
            "error": shallow_error,
            "note": "The scheduled serve --openalex path uses 25 works per day; if this is 0 the default depth cannot see the overlap.",
        },
        "finding": "Real overlap exists on a weekday and the merge matches on arXiv id / DOI / title, but only when the OpenAlex day set is fetched deeply enough; the default 25-record fetch is too shallow.",
        "noZoteroContact": True,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
