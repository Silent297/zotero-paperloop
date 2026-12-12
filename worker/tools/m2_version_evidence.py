"""M2 version/multi-source evidence: stale invalidation and regular serve wiring."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(next(
    parent for parent in Path(__file__).resolve().parents
    if (parent / "worker" / "paperloop_worker").is_dir())))

from worker.paperloop_worker.contracts import PROJECT_ROOT, Contract, read_json
from worker.paperloop_worker.daily_issue import IssueProfile
from worker.paperloop_worker.ledger import Ledger
from worker.paperloop_worker.multi_source import PaperRecord
from worker.paperloop_worker.scheduler import ScheduleConfig, Scheduler
from worker.paperloop_worker.source_arxiv import ArxivEntry

RUN = PROJECT_ROOT / "worker/validation/m2-version"
TZ = "Asia/Shanghai"
SCOPE = ("version-evidence", "SERVER-VERSION")


def stamp(offset: int = 0) -> str:
    from datetime import timedelta

    return (datetime(2026, 12, 12, 10, 0, tzinfo=ZoneInfo("UTC"))
            + timedelta(seconds=offset)).isoformat(timespec="microseconds")


def stale_evidence() -> dict:
    root = RUN / "stale"
    root.mkdir(parents=True, exist_ok=True)
    ledger = Ledger(root / "ledger.sqlite3", Contract(PROJECT_ROOT / "contracts"))
    ready = read_json(PROJECT_ROOT / "fixtures/jobs/ready.json")
    bilingual = next(item for item in ready["artifacts"] if item["role"] == "bilingual_pdf")
    bilingual["quality"] = {**(bilingual.get("quality") or {}), "sourceVersion": "v1"}
    ledger.seed_job(ready, SCOPE)

    def fetch(_day: str):
        return [ArxivEntry(arxiv_id="0000.00001", version="v2", title="New version",
                           abstract="s", authors=("A",), published="2026-12-12T00:00:00Z",
                           updated="2026-12-12T00:00:00Z", primary_category="cs.AI",
                           categories=("cs.AI",), abs_url="https://arxiv.org/abs/0000.00001",
                           pdf_url=None, doi=None)]

    def openalex(_day: str):
        return [PaperRecord(source="openalex", external_id="W-VERSION",
                            title="New version", doi="10.1000/version", url="https://openalex.org/W-VERSION")]

    scheduler = Scheduler(
        ledger, ScheduleConfig(time_zone=TZ, enabled=True),
        fetch=fetch, profile=IssueProfile(profile_id="version-evidence"),
        state_path=root / "state.json", scope=SCOPE,
        extra_fetches=(("openalex", openalex),))
    result = scheduler.tick(now=datetime(2026, 12, 12, 10, tzinfo=ZoneInfo(TZ)))
    issue = ledger.get_issue(result["created"][0]) if result["created"] else None
    stored = ledger.get_job(ready["jobId"])
    report = {
        "created": result["created"],
        "issueSources": sorted(source["name"] for source in (issue or {}).get("sources", [])),
        "stale": result["stale"],
        "jobState": stored["state"],
        "bilingualStatus": next(item["status"] for item in stored["artifacts"]
                                if item["role"] == "bilingual_pdf"),
    }
    ledger.db.close()
    return report


def cli_multi_source_evidence() -> dict:
    root = RUN / "cli"
    root.mkdir(parents=True, exist_ok=True)
    payload = {"results": [{
        "id": "https://openalex.org/W-CLI", "title": "CLI OpenAlex record",
        "doi": "10.1000/cli", "publication_date": "2026-12-12",
        "authorships": [{"author": {"display_name": "A"}}],
        "primary_location": {"landing_page_url": "https://openalex.org/W-CLI"},
        "primary_topic": {"field": {"display_name": "Computer Science"}},
    }]}
    payload_path = root / "openalex.json"
    payload_path.write_text(json.dumps(payload), encoding="utf-8")
    xml = PROJECT_ROOT / "worker/tests/data/arxiv_sample.xml"
    command = [sys.executable, "-B", "-m", "worker.paperloop_worker", "serve",
               "--root", str(root / "bridge"), "--once", "--enable-schedule",
               "--xml", str(xml), "--openalex-json", str(payload_path),
               "--time-zone", TZ, "--max-candidates", "5"]
    run = subprocess.run(command, cwd=PROJECT_ROOT, capture_output=True, text=True, timeout=120)
    report = json.loads(run.stdout) if run.returncode == 0 else {}
    ledger = Ledger(root / "bridge" / "ledger.sqlite3", Contract(PROJECT_ROOT / "contracts"))
    issue_id = (report.get("lastResult", {}).get("tick", {}).get("created") or [None])[0]
    issue = ledger.get_issue(issue_id) if issue_id else None
    ledger.db.close()
    return {"exit": run.returncode, "issueId": issue_id,
            "issueSources": sorted(source["name"] for source in (issue or {}).get("sources", [])),
            "tickStatus": report.get("lastResult", {}).get("tick", {}).get("status"),
            "stderr": run.stderr[-300:] if run.returncode else ""}


def main() -> int:
    shutil.rmtree(RUN, ignore_errors=True)
    RUN.mkdir(parents=True, exist_ok=True)
    report = {
        "task": "M2 regular version checks and multi-source serve",
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "stale": stale_evidence(),
        "cliMultiSource": cli_multi_source_evidence(),
        "notes": [
            "Synthetic records and an offline OpenAlex payload; no network or Zotero contact.",
            "The stale path reads quality.sourceVersion recorded by the build adapter.",
        ],
    }
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    (RUN / "result.json").write_text(text, encoding="utf-8")
    (PROJECT_ROOT / "integration/evidence/m2-version-result.json").write_text(text, encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
