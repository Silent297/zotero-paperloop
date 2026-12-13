"""M2-3 multi-source records: OpenAlex adapter, cross-source dedup, stale checks.

The v0.1 contract already anticipates this: ``SourceRef.name`` is a free string
and ``Identifiers`` carries doi / arxivId / openalexId. This module keeps the
existing arXiv path untouched and adds:

* a neutral ``PaperRecord`` plus ``from_arxiv_entry`` / ``from_openalex_work``;
* ``merge_records`` — one record per paper even when two sources report it,
  remembering every source it was seen in;
* ``candidates_from_records`` — contract-shaped candidates with the right
  ``candidateId`` and identifiers for the winning source;
* ``version_changed`` / ``mark_stale`` — a newer arXiv version invalidates an
  existing bilingual artifact instead of leaving it silently "ready".

Everything here is pure except ``mark_stale``; no network call is made unless the
caller fetches OpenAlex itself.
"""
from __future__ import annotations

import json
import http.client
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field, replace
from typing import Callable, Iterable

from .contracts import ContractError
from .ledger import Ledger, now
from .source_arxiv import ArxivEntry, Scorer, utc_now

SOURCE_PRIORITY = {"arxiv": 0, "openalex": 1}
_DOI_PREFIX = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:)", re.I)


def normalize_doi(value: str | None) -> str | None:
    if not value or not isinstance(value, str):
        return None
    cleaned = _DOI_PREFIX.sub("", value.strip()).strip().lower()
    return cleaned or None


def normalize_arxiv_id(value: str | None) -> str | None:
    if not value:
        return None
    return re.sub(r"v\d+$", "", value.strip())


def normalize_title(value: str | None) -> str:
    if not value:
        return ""
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


@dataclass(frozen=True)
class PaperRecord:
    source: str
    external_id: str
    title: str
    abstract: str = ""
    authors: tuple[str, ...] = ()
    published: str | None = None
    updated: str | None = None
    primary_category: str | None = None
    categories: tuple[str, ...] = ()
    url: str = ""
    pdf_url: str | None = None
    doi: str | None = None
    arxiv_id: str | None = None
    arxiv_version: str | None = None
    openalex_id: str | None = None
    also_seen_in: tuple[str, ...] = ()


@dataclass
class MergeReport:
    records: list[PaperRecord] = field(default_factory=list)
    merged: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"kept": len(self.records), "merged": self.merged,
                "sources": sorted({item.source for item in self.records})}


def from_arxiv_entry(entry: ArxivEntry) -> PaperRecord:
    return PaperRecord(
        source="arxiv", external_id=entry.arxiv_id, title=entry.title,
        abstract=entry.abstract, authors=tuple(entry.authors),
        published=entry.published, updated=entry.updated,
        primary_category=entry.primary_category, categories=tuple(entry.categories),
        url=entry.abs_url, pdf_url=entry.pdf_url, doi=normalize_doi(entry.doi),
        arxiv_id=normalize_arxiv_id(entry.arxiv_id), arxiv_version=entry.version,
        openalex_id=None)


def from_openalex_work(work: dict) -> PaperRecord:
    """Map one OpenAlex work JSON object; raises for a payload without an id."""
    if not isinstance(work, dict) or not work.get("id"):
        raise ContractError("OpenAlex work is missing its id")
    openalex_id = str(work["id"]).rsplit("/", 1)[-1]
    authors = []
    for authorship in work.get("authorships") or []:
        name = ((authorship or {}).get("author") or {}).get("display_name")
        if isinstance(name, str) and name.strip():
            authors.append(name.strip())
    location = (work.get("primary_location") or {})
    landing = (location.get("landing_page_url") or work.get("doi") or
               f"https://openalex.org/{openalex_id}")
    pdf_url = (location.get("pdf_url") or None)
    concept = ((work.get("primary_topic") or {}).get("field") or {}).get("display_name")
    # OpenAlex carries the arXiv identity in ids.arxiv (or the DataCite arXiv DOI).
    # Without it a cross-source merge can only fall back to a title match.
    ids = work.get("ids") or {}
    arxiv_id = None
    arxiv_version = None
    arxiv_raw = ids.get("arxiv")
    if isinstance(arxiv_raw, str) and arxiv_raw:
        match = re.search(r"arxiv\.org/abs/([^/?#]+)", arxiv_raw)
        if match:
            raw_id = match.group(1)
            arxiv_id = normalize_arxiv_id(raw_id)
            version_match = re.search(r"(v\d+)$", raw_id)
            arxiv_version = version_match.group(1) if version_match else None
    if not arxiv_id:
        doi_value = normalize_doi(work.get("doi"))
        if doi_value:
            match = re.match(r"10\.48550/arxiv\.(.+)$", doi_value)
            if match:
                arxiv_id = normalize_arxiv_id(match.group(1))
    return PaperRecord(
        source="openalex", external_id=openalex_id,
        title=(work.get("title") or work.get("display_name") or "").strip(),
        abstract=reconstruct_abstract(work.get("abstract_inverted_index")),
        authors=tuple(authors),
        published=work.get("publication_date"),
        updated=work.get("updated_date"),
        primary_category=concept,
        categories=(),
        url=str(landing), pdf_url=pdf_url, doi=normalize_doi(work.get("doi")),
        arxiv_id=arxiv_id, arxiv_version=arxiv_version, openalex_id=openalex_id)


def reconstruct_abstract(index: dict | None) -> str:
    """OpenAlex stores abstracts as an inverted index; rebuild the plain text."""
    if not isinstance(index, dict) or not index:
        return ""
    positions: list[tuple[int, str]] = []
    for word, places in index.items():
        for place in places or []:
            if isinstance(place, int):
                positions.append((place, word))
    return " ".join(word for _place, word in sorted(positions))


OPENALEX_URL = "https://api.openalex.org/works"

# OpenAlex topic identifiers used to keep a day fetch inside the requested area.
# Without a topic filter the API returns *every* work published that day: the
# live tick on 2026-12-13 returned astronomy observation records for cs.AI.
OPENALEX_CS_FIELD = "17"  # Computer Science
OPENALEX_SUBFIELD_BY_CATEGORY = {
    "cs.AI": "1702",  # Artificial Intelligence
    "cs.LG": "1702",  # Machine Learning sits under Artificial Intelligence
    "cs.CL": "1702",  # Computation and Language
    "cs.CV": "1707",  # Computer Vision and Pattern Recognition
    "cs.IR": "1710",  # Information Systems
    "cs.DB": "1710",
    "cs.DC": "1705",  # Computer Networks and Communications
    "cs.NI": "1705",
    "cs.SE": "1712",  # Software
    "cs.PL": "1712",
    "cs.HC": "1709",  # Human-Computer Interaction
    "cs.DS": "1703",  # Computational Theory and Mathematics
    "cs.AR": "1708",  # Hardware and Architecture
    "cs.GR": "1704",  # Computer Graphics and Computer-Aided Design
    "cs.MM": "1711",  # Signal Processing
}


def openalex_topic_filter(category: str | None = None, topic_filter: str | None = None,
                          categories: Iterable[str] | None = None) -> str:
    """Return the OpenAlex ``filter=`` fragment for the requested area.

    An explicit ``topic_filter`` always wins. ``categories`` (for example a
    profile's ``cs.AI`` + ``cs.CV``) is covered with an OR over mapped subfields;
    a single ``category`` uses its subfield. Anything unmapped falls back to the
    Computer Science field, which is broader but never the whole of OpenAlex. A
    fetch without any of them is refused so an unfiltered day can never silently
    pollute a daily issue again.
    """
    if topic_filter:
        return topic_filter.strip()
    wanted = [value.strip() for value in (categories or []) if value and value.strip()]
    if not wanted:
        if not category or not category.strip():
            raise ValueError("OpenAlex fetch requires a category, categories or an explicit topic_filter")
        wanted = [category.strip()]
    subfields = [OPENALEX_SUBFIELD_BY_CATEGORY[value] for value in wanted
                 if value in OPENALEX_SUBFIELD_BY_CATEGORY]
    if subfields and len(subfields) == len(wanted):
        unique = sorted(set(subfields))
        return "primary_topic.subfield.id:" + "|".join(unique)
    return f"primary_topic.field.id:{OPENALEX_CS_FIELD}"


def parse_openalex_response(payload: dict) -> list[PaperRecord]:
    """Map a ``/works`` response; anything without an id is skipped, not guessed."""
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise ContractError("OpenAlex response has no results array")
    records = []
    for work in payload["results"]:
        try:
            records.append(from_openalex_work(work))
        except ContractError:
            continue
    return records


def _read_url(target: str, timeout: int, attempts: int = 3) -> bytes:
    """Read one OpenAlex URL, retrying truncated chunked responses.

    The live API occasionally closes a chunked response early; a single
    ``IncompleteRead`` must not fail an otherwise healthy tick.
    """
    last: Exception | None = None
    for attempt in range(attempts):
        request = urllib.request.Request(target, headers={"User-Agent": "PaperLoop/0.1"})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read()
        except (urllib.error.URLError, http.client.IncompleteRead, TimeoutError,
                ConnectionError) as exc:
            last = exc
            if attempt + 1 < attempts:
                time.sleep(1.0 + attempt)
    assert last is not None
    raise last


def fetch_openalex(local_date: str, *, per_page: int = 25, timeout: int = 30,
                   opener: Callable[[str, int], bytes] | None = None,
                   category: str | None = None,
                   topic_filter: str | None = None,
                   categories: Iterable[str] | None = None) -> list[PaperRecord]:
    """Fetch one day of OpenAlex works inside the requested topic.

    ``opener`` is injectable so tests stay offline. A ``category`` (arXiv style,
    e.g. ``cs.AI``), a list of ``categories`` (for example a profile's areas) or an
    explicit ``topic_filter`` is required: an unfiltered day would return every
    work published that day.
    """
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", local_date or ""):
        raise ValueError("local_date must be YYYY-MM-DD")
    topic = openalex_topic_filter(category, topic_filter, categories)
    url = (f"{OPENALEX_URL}?filter=from_publication_date:{local_date},"
           f"to_publication_date:{local_date},{topic}"
           f"&per-page={per_page}&sort=publication_date")
    if opener is None:
        opener = _read_url
    return parse_openalex_response(json.loads(opener(url, timeout).decode("utf-8")))


def fetch_openalex_for_arxiv(arxiv_ids: Iterable[str], *, timeout: int = 30,
                             opener: Callable[[str, int], bytes] | None = None,
                             batch_size: int = 20) -> list[PaperRecord]:
    """Fetch the OpenAlex records that correspond to the given arXiv ids.

    A day dump is far too shallow to reach the arXiv papers of that day (25 of
    ~1,500 works), so this asks OpenAlex for the DataCite arXiv DOIs in batches.
    ``opener`` is injectable so tests stay offline.
    """
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    ids: list[str] = []
    seen: set[str] = set()
    for value in arxiv_ids:
        normalized = normalize_arxiv_id(value)
        if normalized and normalized not in seen:
            seen.add(normalized)
            ids.append(normalized)
    if not ids:
        return []
    if opener is None:
        opener = _read_url
    records: list[PaperRecord] = []
    for start in range(0, len(ids), batch_size):
        chunk = ids[start:start + batch_size]
        # One filter key with an OR over bare values; repeating the key per value
        # makes OpenAlex reject the query as an OR between different filters.
        filters = "ids.arxiv:" + "|".join(chunk)
        query = urllib.parse.urlencode({"filter": filters, "per-page": max(len(chunk) * 2, 25)})
        payload = json.loads(opener(f"{OPENALEX_URL}?{query}", timeout).decode("utf-8"))
        records.extend(parse_openalex_response(payload))
    unique: dict[str, PaperRecord] = {}
    for record in records:
        if record.openalex_id:
            unique.setdefault(record.openalex_id, record)
    return list(unique.values())


def _identity_keys(record: PaperRecord) -> list[tuple[str, str]]:
    keys: list[tuple[str, str]] = []
    if record.doi:
        keys.append(("doi", record.doi))
    if record.arxiv_id:
        keys.append(("arxiv", record.arxiv_id))
    if record.openalex_id:
        keys.append(("openalex", record.openalex_id))
    title = normalize_title(record.title)
    if title:
        keys.append(("title", title))
    return keys


def merge_records(records: Iterable[PaperRecord]) -> MergeReport:
    """Collapse duplicates; the higher-priority source keeps the identity.

    Identity is DOI first, then arXiv id, then OpenAlex id, then a normalized
    title. A cross-source match is recorded in ``also_seen_in`` so the merge stays
    auditable instead of silently dropping a source.
    """
    report = MergeReport()
    index: dict[tuple[str, str], int] = {}
    for record in records:
        keys = _identity_keys(record)
        hit = next((index[key] for key in keys if key in index), None)
        if hit is None:
            report.records.append(record)
            for key in keys:
                index.setdefault(key, len(report.records) - 1)
            continue
        kept = report.records[hit]
        winner, loser = ((record, kept)
                         if SOURCE_PRIORITY.get(record.source, 99) < SOURCE_PRIORITY.get(kept.source, 99)
                         else (kept, record))
        seen = tuple(sorted({*winner.also_seen_in, *kept.also_seen_in, loser.source,
                             kept.source, winner.source} - {winner.source}))
        merged = replace(
            winner, also_seen_in=seen,
            doi=winner.doi or loser.doi or kept.doi,
            arxiv_id=winner.arxiv_id or loser.arxiv_id or kept.arxiv_id,
            openalex_id=winner.openalex_id or loser.openalex_id or kept.openalex_id,
            arxiv_version=winner.arxiv_version or loser.arxiv_version or kept.arxiv_version,
            abstract=winner.abstract or loser.abstract or kept.abstract,
            pdf_url=winner.pdf_url or loser.pdf_url or kept.pdf_url,
            published=winner.published or loser.published or kept.published,
            updated=winner.updated or loser.updated or kept.updated)
        report.records[hit] = merged
        report.merged.append({"kept": merged.external_id, "source": merged.source,
                              "droppedSource": loser.source,
                              "droppedId": loser.external_id,
                              "matchedOn": next(key[0] for key in keys if key in index)})
        for key in _identity_keys(merged):
            index.setdefault(key, hit)
    return report


def candidate_id_for(record: PaperRecord) -> str:
    if record.source == "arxiv" and record.arxiv_id:
        return f"arxiv:{record.arxiv_id}"
    if record.openalex_id:
        return f"openalex:{record.openalex_id}"
    return f"{record.source}:{record.external_id}"


def candidates_from_records(records: Iterable[PaperRecord], *, issue_id: str, profile_id: str,
                            scorer: Scorer, computed_at: str | None = None) -> list[dict]:
    """Contract-shaped candidates; scoring still comes from the injected scorer."""
    stamp = computed_at or utc_now()
    candidates = []
    for record in records:
        entry = ArxivEntry(
            arxiv_id=record.arxiv_id or record.external_id,
            version=record.arxiv_version, title=record.title,
            abstract=record.abstract, authors=tuple(record.authors),
            published=record.published, updated=record.updated,
            primary_category=record.primary_category, categories=tuple(record.categories),
            abs_url=record.url, pdf_url=record.pdf_url, doi=record.doi)
        score = scorer(entry, stamp)
        actions = (["import_original", "build_bilingual", "ignore", "later"]
                   if score.get("gatePassed") else ["ignore", "later"])
        candidates.append({
            "candidateId": candidate_id_for(record),
            "issueId": issue_id,
            "identifiers": {"doi": record.doi, "arxivId": record.arxiv_id,
                            "arxivVersion": record.arxiv_version, "pmid": None,
                            "openalexId": record.openalex_id},
            "source": {"name": record.source,
                       "sourceId": record.primary_category or "unknown",
                       "url": record.url or "", "status": "ok", "warnings": []},
            "title": record.title,
            "titleZh": None,
            "creators": list(record.authors),
            "creatorsTotal": len(record.authors),
            "venue": "arXiv" if record.source == "arxiv" else "OpenAlex",
            "publishedAt": (record.published or "")[:10] or None,
            "abstractSnippet": record.abstract[:500] or None,
            "evidenceLevel": "abstract" if record.abstract else "metadata",
            "score": score,
            "why": {"oneLine": f"{record.source} 新论文；评分由外部 scorer 提供",
                    "method": "metadata only; no full-text analysis",
                    "result": "not analyzed",
                    "comment": f"multi-source ingestion; profile={profile_id}; "
                               + (f"also seen in {', '.join(record.also_seen_in)}"
                                  if record.also_seen_in else "single source"),
                    "matchedProfile": [], "matchedLibraryRefs": []},
            "texAvailability": "unknown",
            "duplicate": {"status": "none", "matches": [], "confidence": 0},
            "userState": {"state": "new", "updatedAt": stamp, "jobId": None},
            "actions": actions,
            "costEstimate": None,
        })
    return candidates


def _entry_from_record(record: PaperRecord) -> ArxivEntry:
    return ArxivEntry(
        arxiv_id=record.arxiv_id or record.external_id, version=record.arxiv_version,
        title=record.title, abstract=record.abstract, authors=tuple(record.authors),
        published=record.published, updated=record.updated,
        primary_category=record.primary_category, categories=tuple(record.categories),
        abs_url=record.url, pdf_url=record.pdf_url, doi=record.doi)


def build_multi_source_issue(records: Iterable[PaperRecord], *, local_date: str, time_zone: str,
                             profile, scorer: Scorer | None = None, now: str | None = None,
                             source_status: str = "ok",
                             warnings: Iterable[str] = ()) -> dict:
    """Build one immutable DailyIssue from records of several sources.

    De-duplication happens before the candidate cap, so a paper reported by two
    sources cannot occupy two slots, and every source that reported it is kept in
    ``also_seen_in`` / the issue ``sources`` list.
    """
    from .daily_issue import IssueProfile  # noqa: F401  (documented profile type)
    from .source_arxiv import (issue_id_for, issue_snapshot_hash, source_only_score,
                               utc_now, validate_local_date)

    if not profile.profile_id or not profile.profile_version:
        raise ValueError("profile id/version must be non-empty")
    if profile.max_candidates < 1:
        raise ValueError("profile.max_candidates must be positive")
    if source_status not in {"ok", "degraded", "failed"}:
        raise ValueError("source_status must be ok/degraded/failed")
    validate_local_date(local_date)

    merged = merge_records(records)
    ordered = sorted(merged.records,
                     key=lambda item: (item.published or "", item.external_id),
                     reverse=True)[:profile.max_candidates]
    entries = [_entry_from_record(item) for item in ordered]
    issue_id = issue_id_for(local_date, profile.profile_id, profile.profile_version, entries)
    stamp = now or utc_now()
    candidates = candidates_from_records(ordered, issue_id=issue_id,
                                         profile_id=profile.profile_id,
                                         scorer=scorer or source_only_score, computed_at=stamp)
    # Every source that contributed stays listed, including sources whose record
    # was merged into a higher-priority identity.
    names = sorted({item.source for item in merged.records}
                   | {seen for item in merged.records for seen in item.also_seen_in})
    return {
        "issueId": issue_id,
        "localDate": local_date,
        "timeZone": time_zone,
        "profileId": profile.profile_id,
        "profileVersion": profile.profile_version,
        "generatedAt": stamp,
        "generator": {"name": "paperloop-multi-source", "version": "m2-source-v2", "model": None},
        "sources": [{"name": name,
                     "sourceId": "arxiv-list" if name == "arxiv" else "openalex-works",
                     "url": ("https://arxiv.org/list/cs.AI/new" if name == "arxiv"
                             else "https://api.openalex.org/works"),
                     "status": source_status, "warnings": list(warnings)} for name in names],
        "candidates": candidates,
        "snapshotHash": issue_snapshot_hash(local_date, profile.profile_id,
                                            profile.profile_version, entries),
        "warnings": list(warnings),
        "isStale": False,
    }


# ---- M2-3b stale -----------------------------------------------------------

def version_changed(built_version: str | None, built_updated: str | None,
                    current: PaperRecord) -> dict:
    """Compare a build's recorded version/updated stamp with the current record."""
    reasons = []
    if current.arxiv_version and built_version and current.arxiv_version != built_version:
        reasons.append(f"version {built_version} -> {current.arxiv_version}")
    if current.updated and built_updated and current.updated > built_updated:
        reasons.append(f"updated {built_updated} -> {current.updated}")
    return {"stale": bool(reasons), "reasons": reasons}


def mark_stale(ledger: Ledger, job_id: str, reasons: list[str]) -> dict:
    """Mark the bilingual artifact stale; the Job keeps its history but not its claim."""
    job = ledger.get_job(job_id)
    if job is None:
        raise ContractError(f"unknown job: {job_id}")
    changed = []
    for artifact in job["artifacts"]:
        if artifact["role"] == "bilingual_pdf" and artifact["status"] == "ready":
            artifact["status"] = "stale"
            quantity = artifact.get("quality") or {}
            artifact["quality"] = {**quantity, "staleReasons": list(reasons)}
            changed.append(artifact["artifactId"])
    if not changed:
        return {"jobId": job_id, "changed": [], "reason": "no_ready_bilingual_artifact"}
    # A stale deliverable must stop claiming `ready`; the contract has no `stale`
    # Job state, so `degraded` is used and the precision lives on the artifact.
    if job["state"] == "ready":
        job["state"] = "degraded"
        job["stage"] = "ready"
    job["updatedAt"] = now()
    ledger.update_job(job)
    return {"jobId": job_id, "changed": changed, "reasons": list(reasons)}


def apply_version_checks(ledger: Ledger, records: Iterable[PaperRecord],
                         scope: tuple[str, str] = ("", "")) -> list[dict]:
    """Compare fetched records with ready bilingual artifacts and mark stale ones.

    A Job is only checked when its artifact recorded ``quality.sourceVersion`` or
    ``quality.sourceUpdated`` at build time. Jobs without that metadata are left
    untouched rather than guessed at.
    """
    by_arxiv: dict[str, PaperRecord] = {}
    by_openalex: dict[str, PaperRecord] = {}
    for record in records:
        if record.arxiv_id:
            by_arxiv[normalize_arxiv_id(record.arxiv_id)] = record
        if record.openalex_id:
            by_openalex[record.openalex_id] = record

    checked: list[dict] = []
    for job in ledger.all_jobs(scope):
        if job["state"] not in {"ready", "degraded"}:
            continue
        candidate_id = job.get("candidateId") or ""
        if candidate_id.startswith("arxiv:"):
            record = by_arxiv.get(normalize_arxiv_id(candidate_id[len("arxiv:"):]))
        elif candidate_id.startswith("openalex:"):
            record = by_openalex.get(candidate_id[len("openalex:"):])
        else:
            record = None
        if record is None:
            continue
        bilingual = next((artifact for artifact in job.get("artifacts", [])
                          if artifact.get("role") == "bilingual_pdf"
                          and artifact.get("status") == "ready"), None)
        if bilingual is None:
            continue
        quality = bilingual.get("quality") or {}
        built_version = quality.get("sourceVersion")
        built_updated = quality.get("sourceUpdated")
        if not built_version and not built_updated:
            continue
        comparison = version_changed(built_version, built_updated, record)
        entry = {"jobId": job["jobId"], "candidateId": candidate_id,
                 "stale": comparison["stale"], "reasons": comparison["reasons"]}
        if comparison["stale"]:
            entry["marked"] = mark_stale(ledger, job["jobId"], comparison["reasons"])
        checked.append(entry)
    return checked
