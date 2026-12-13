"""T0277: a tick must fetch the day it ticks.

The old ``fetch`` ignored its ``day`` argument and pulled the newest page of the
feed, so a catch-up or weekday tick stamped today's submissions with another
date. This tool runs the real scheduler against the real arXiv API for two
consecutive real weekdays and records what each tick actually saw.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(next(
    parent for parent in Path(__file__).resolve().parents
    if (parent / "worker" / "paperloop_worker").is_dir())))

from worker.paperloop_worker.contracts import PROJECT_ROOT, Contract
from worker.paperloop_worker.daily_issue import IssueProfile
from worker.paperloop_worker.ledger import Ledger
from worker.paperloop_worker.scheduler import ScheduleConfig, Scheduler
from worker.paperloop_worker.source_arxiv import fetch_entries_for_day

WORK = PROJECT_ROOT / "worker/validation/m2-weekday-tick"
TZ = ZoneInfo("Asia/Shanghai")
SCOPE = ("weekday-demo", "GQ8niRhtqV07")
CATEGORY = "cs.AI"
MAX = 200


def span(entries) -> dict:
    stamps = sorted(entry.published for entry in entries if entry.published)
    return {"count": len(entries), "earliest": stamps[0] if stamps else None,
            "latest": stamps[-1] if stamps else None,
            "ids": [entry.arxiv_id for entry in entries[:3]]}


def main() -> int:
    WORK.mkdir(parents=True, exist_ok=True)
    state_path = WORK / "state.json"
    if state_path.exists():
        state_path.unlink()
    contract = Contract(PROJECT_ROOT / "contracts")
    ledger = Ledger(WORK / "ledger.sqlite3", contract)
    seen: dict[str, dict] = {}

    def fetch(day: str):
        entries = fetch_entries_for_day(CATEGORY, day, max_results=MAX, timeout=60)
        seen[day] = span(entries)
        return entries

    scheduler = Scheduler(
        ledger,
        ScheduleConfig(enabled=True, time_zone="Asia/Shanghai", lookback_days=7),
        fetch=fetch,
        profile=IssueProfile(profile_id="weekday-profile", profile_version="profile-v1",
                             categories=(CATEGORY,), max_candidates=MAX),
        scorer=None, state_path=state_path, scope=SCOPE)

    first = scheduler.tick(now=datetime(2026, 12, 10, 9, 0, tzinfo=TZ))   # Thursday
    replay = scheduler.tick(now=datetime(2026, 12, 10, 18, 0, tzinfo=TZ))
    second = scheduler.tick(now=datetime(2026, 12, 11, 9, 0, tzinfo=TZ))  # Friday

    def issue_of(result: dict) -> dict:
        ids = (result.get("created") or []) + (result.get("replayed") or [])
        rows = [ledger_find(issue_id) for issue_id in ids]
        return next((row for row in rows if row), {})

    def ledger_find(issue_id: str) -> dict:
        issue = ledger.get_issue(issue_id) or {}
        return {"issueId": issue_id, "localDate": issue.get("localDate"),
                "candidates": len(issue.get("candidates") or [])}

    payload = {
        "task": "T0277 weekday tick",
        "generatedAt": datetime.now(TZ).isoformat(timespec="seconds"),
        "operator": "dsh:lead (main agent, serial, no subagents)",
        "query": "cat:cs.AI AND submittedDate:[<day>0000 TO <day>2359]",
        "category": CATEGORY, "maxResults": MAX,
        "ticks": {"2026-12-10": first, "2026-12-10-replay": replay,
                  "2026-12-11": second},
        "issueSummary": {"first": issue_of(first), "replay": issue_of(replay),
                         "second": issue_of(second)},
        "feedSpan": seen,
        "zoteroContact": False,
    }
    (WORK / "result.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"first": {k: first.get(k) for k in ("status", "localDate", "created")},
                      "replay": {k: replay.get(k) for k in ("status", "localDate", "created",
                                                           "replayed", "caughtUpDays")},
                      "second": {k: second.get(k) for k in ("status", "localDate", "created")},
                      "feedSpan": seen}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
