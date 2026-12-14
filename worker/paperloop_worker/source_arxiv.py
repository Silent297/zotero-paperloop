"""Minimal arXiv Atom source adapter for the M2 daily issue.

Only metadata is parsed. The module never downloads PDFs, calls an LLM, or
pretends that a candidate has been scored: scoring is injected by the caller.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Callable, Sequence

ATOM = "http://www.w3.org/2005/Atom"
ARXIV = "http://arxiv.org/schemas/atom"
DEFAULT_API = "https://export.arxiv.org/api/query"
USER_AGENT = "PaperLoop/0.1 (M2 source adapter; contact: local-only)"


@dataclass(frozen=True)
class ArxivEntry:
    arxiv_id: str
    version: str | None
    title: str
    abstract: str
    authors: tuple[str, ...]
    published: str | None
    updated: str | None
    primary_category: str | None
    categories: tuple[str, ...]
    abs_url: str
    pdf_url: str | None
    doi: str | None


Scorer = Callable[[ArxivEntry, str], dict]


def _text(node: ET.Element | None) -> str:
    return " ".join((node.text or "").split()) if node is not None else ""


def _arxiv_identity(raw_id: str) -> tuple[str, str | None]:
    value = raw_id.rsplit("/abs/", 1)[-1].strip()
    match = re.match(r"^(.*?)(v\d+)$", value)
    if match:
        return match.group(1), match.group(2)[1:]
    return value, None


def parse_atom(xml_bytes: bytes, *, source_id: str | None = None) -> list[ArxivEntry]:
    """Parse an arXiv Atom feed; malformed XML raises ValueError, empty feed is valid."""
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise ValueError(f"invalid arXiv Atom XML: {exc}") from exc
    entries: list[ArxivEntry] = []
    for node in root.findall(f"{{{ATOM}}}entry"):
        raw_id = _text(node.find(f"{{{ATOM}}}id"))
        if not raw_id:
            continue
        arxiv_id, version = _arxiv_identity(raw_id)
        title = _text(node.find(f"{{{ATOM}}}title"))
        if not arxiv_id or not title:
            continue
        authors = tuple(_text(author.find(f"{{{ATOM}}}name"))
                        for author in node.findall(f"{{{ATOM}}}author"))
        categories = tuple(category.get("term", "") for category in node.findall(f"{{{ATOM}}}category")
                           if category.get("term"))
        primary = node.find(f"{{{ARXIV}}}primary_category")
        primary_category = primary.get("term") if primary is not None else None
        links = {link.get("title", ""): link.get("href", "") for link in node.findall(f"{{{ATOM}}}link")}
        abs_url = links.get("alternate") or f"https://arxiv.org/abs/{arxiv_id}{'v' + version if version else ''}"
        pdf_url = links.get("pdf") or None
        entries.append(ArxivEntry(
            arxiv_id=arxiv_id,
            version=version,
            title=title,
            abstract=_text(node.find(f"{{{ATOM}}}summary")),
            authors=tuple(name for name in authors if name),
            published=_text(node.find(f"{{{ATOM}}}published")) or None,
            updated=_text(node.find(f"{{{ATOM}}}updated")) or None,
            primary_category=primary_category or (categories[0] if categories else source_id),
            categories=categories,
            abs_url=abs_url,
            pdf_url=pdf_url,
            doi=_text(node.find(f"{{{ARXIV}}}doi")) or None,
        ))
    return entries


class ArxivUnavailable(RuntimeError):
    """The feed stayed unreadable after every retry (rate limit, 5xx, network)."""


RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
DEFAULT_ATTEMPTS = 4
DEFAULT_BACKOFF = (5.0, 15.0, 45.0)
# arXiv asks callers to space requests out; a daily tick makes at most a handful.
MIN_REQUEST_INTERVAL = 3.5
_last_request_at = 0.0


def _retry_after_seconds(value: str | None) -> float | None:
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        return max(0.0, parsedate_to_datetime(value).timestamp() - time.time())
    except (TypeError, ValueError):
        return None


def _read_atom(query: str, *, timeout: int, api_url: str, attempts: int,
               backoff: Sequence[float], sleep: Callable[[float], None],
               min_interval: float) -> bytes:
    """GET one query, retrying rate limits and transient network failures."""
    global _last_request_at
    request = urllib.request.Request(f"{api_url}?{query}", headers={"User-Agent": USER_AGENT})
    last_error = ""
    for attempt in range(attempts):
        if min_interval > 0:
            wait = min_interval - (time.monotonic() - _last_request_at)
            if wait > 0:
                sleep(wait)
        _last_request_at = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            body = ""
            try:
                body = exc.read()[:200].decode("utf-8", errors="replace").strip()
            except Exception:  # noqa: BLE001 - the body is diagnostic only
                body = ""
            last_error = f"HTTP {exc.code} {body}".strip()
            retryable = exc.code in RETRY_STATUSES or (exc.code == 403 and "rate" in body.lower())
            delay = _retry_after_seconds(exc.headers.get("Retry-After") if exc.headers else None)
        except (urllib.error.URLError, TimeoutError, ConnectionError,
                http.client.IncompleteRead) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            retryable = True
            delay = None
        if not retryable or attempt + 1 >= attempts:
            break
        sleep(delay if delay is not None else backoff[min(attempt, len(backoff) - 1)])
    raise ArxivUnavailable(f"arXiv feed unavailable after {attempts} attempts: {last_error}")


def fetch_entries(category: str, *, max_results: int = 50, timeout: int = 30,
                  api_url: str = DEFAULT_API, attempts: int = DEFAULT_ATTEMPTS,
                  backoff: Sequence[float] = DEFAULT_BACKOFF,
                  sleep: Callable[[float], None] = time.sleep,
                  min_interval: float = MIN_REQUEST_INTERVAL) -> list[ArxivEntry]:
    """Fetch the newest entries for one arXiv category (network; not used by unit tests)."""
    if max_results < 1 or max_results > 200:
        raise ValueError("max_results must be between 1 and 200")
    query = urllib.parse.urlencode({
        "search_query": f"cat:{category}",
        "start": 0,
        "max_results": max_results,
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    })
    raw = _read_atom(query, timeout=timeout, api_url=api_url, attempts=attempts,
                     backoff=backoff, sleep=sleep, min_interval=min_interval)
    return parse_atom(raw, source_id=category)


def fetch_entries_for_day(category: str, day: str, *, max_results: int = 50, timeout: int = 30,
                          api_url: str = DEFAULT_API, attempts: int = DEFAULT_ATTEMPTS,
                          backoff: Sequence[float] = DEFAULT_BACKOFF,
                          sleep: Callable[[float], None] = time.sleep,
                          min_interval: float = MIN_REQUEST_INTERVAL) -> list[ArxivEntry]:
    """Fetch one category's submissions for a specific day (``YYYY-MM-DD``).

    A daily tick has to fetch the day it is ticking, not "whatever is newest
    right now": without that, a catch-up tick for last Thursday silently labels
    today's feed as Thursday's issue. arXiv filters ``submittedDate`` in UTC, so
    a local-day tick is bounded to within a few hours of the local midnight.
    """
    if max_results < 1 or max_results > 200:
        raise ValueError("max_results must be between 1 and 200")
    stamp = day.replace("-", "")
    if len(stamp) != 8 or not stamp.isdigit():
        raise ValueError("day must be YYYY-MM-DD")
    query = urllib.parse.urlencode({
        "search_query": f"cat:{category} AND submittedDate:[{stamp}0000 TO {stamp}2359]",
        "start": 0,
        "max_results": max_results,
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    })
    raw = _read_atom(query, timeout=timeout, api_url=api_url, attempts=attempts,
                     backoff=backoff, sleep=sleep, min_interval=min_interval)
    return parse_atom(raw, source_id=category)


def source_only_score(entry: ArxivEntry, computed_at: str) -> dict:
    """A deliberately unscored candidate: valid contract shape, no fake quality claim."""
    dimensions = {name: 0 for name in ("topic", "method", "source", "network", "application", "archive")}
    return {
        "total": 0,
        "grade": "D",
        "dimensions": dimensions,
        "weights": {"topic": 35, "method": 20, "source": 15, "network": 10,
                    "application": 10, "archive": 10},
        "gatePassed": False,
        "gateReason": "source-only ingestion; scoring not applied",
        "scorerVersion": "source-only-v1",
        "computedAt": computed_at,
    }


def candidate_from_entry(entry: ArxivEntry, *, issue_id: str, profile_id: str,
                         scorer: Scorer, computed_at: str) -> dict:
    score = scorer(entry, computed_at)
    actions = (["import_original", "build_bilingual", "ignore", "later"]
               if score.get("gatePassed") else ["ignore", "later"])
    published_at = entry.published[:10] if entry.published else None
    title = entry.title
    return {
        "candidateId": f"arxiv:{entry.arxiv_id}",
        "issueId": issue_id,
        "identifiers": {
            "doi": entry.doi,
            "arxivId": entry.arxiv_id,
            "arxivVersion": entry.version,
            "pmid": None,
            "openalexId": None,
        },
        "source": {
            "name": "arxiv",
            "sourceId": entry.primary_category or "unknown",
            "url": entry.abs_url,
            "status": "ok",
            "warnings": [],
        },
        "title": title,
        "titleZh": None,
        "creators": list(entry.authors),
        "creatorsTotal": len(entry.authors),
        "venue": "arXiv",
        "publishedAt": published_at,
        "abstractSnippet": entry.abstract[:500] or None,
        "evidenceLevel": "abstract" if entry.abstract else "metadata",
        "score": score,
        "why": {
            "oneLine": f"arXiv {entry.primary_category or 'unknown'} 新论文；评分由外部 scorer 提供",
            "method": "metadata only; no full-text analysis",
            "result": "not analyzed",
            "comment": f"source-only ingestion; profile={profile_id}",
            "matchedProfile": [],
            "matchedLibraryRefs": [],
        },
        "texAvailability": "unknown",
        "duplicate": {"status": "none", "matches": [], "confidence": 0},
        "userState": {"state": "new", "updatedAt": computed_at, "jobId": None},
        "actions": actions,
        "costEstimate": None,
    }


def issue_snapshot_hash(local_date: str, profile_id: str, profile_version: str,
                        entries: list[ArxivEntry]) -> str:
    payload = {
        "localDate": local_date,
        "profileId": profile_id,
        "profileVersion": profile_version,
        "entries": [
            {"arxivId": entry.arxiv_id, "version": entry.version, "title": entry.title}
            for entry in sorted(entries, key=lambda item: item.arxiv_id)
        ],
    }
    encoded = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def issue_id_for(local_date: str, profile_id: str, profile_version: str,
                 entries: list[ArxivEntry]) -> str:
    digest = issue_snapshot_hash(local_date, profile_id, profile_version, entries)[:8]
    safe_profile = re.sub(r"[^A-Za-z0-9_.-]+", "-", profile_id).strip("-") or "default"
    return f"issue-{local_date}-{safe_profile}-{digest}"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def validate_local_date(value: str) -> str:
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"localDate must be YYYY-MM-DD: {exc}") from exc
    return value
