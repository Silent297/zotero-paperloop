"""Headless entry point for the PaperLoop v0.1 Worker."""

from __future__ import annotations

import argparse
import json
import signal
import sqlite3
import sys
import tempfile
import threading
from pathlib import Path

from .bridge import Bridge, read_events
from .contracts import PROJECT_ROOT, Contract, ContractError, read_json, validate_fixtures
from .daily_issue import IssueProfile, build_issue, ensure_issue
from .ledger import Ledger
from .preflight import check_environment
from .runtime import RuntimeBusy, WorkerRuntime
from .runtime_build import load_pipeline_builder
from .runtime_flush import load_pipeline_flush
from .scorer import load_profile, profile_scorer
from .auto_select import (AutoSelectPolicy, plan as auto_select_plan,
                          plan_issue as auto_select_issue)
from .source_arxiv import fetch_entries_for_day, parse_atom
from .scheduler import ScheduleConfig, Scheduler
from . import zotero_smoke
from .zotero_local import ZoteroFailure


def demo(project: Path, parent: Path, contract: Contract) -> dict:
    parent.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="demo-", dir=parent.resolve()))
    fixtures = project / "fixtures"
    command = read_json(fixtures / "commands/select.json")
    with Ledger(root / "ledger.sqlite3", contract) as ledger:
        ledger.seed_issue(read_json(fixtures / "issues/today.json"))
        bridge = Bridge(root, ledger)
        bridge.submit(command)
        first, = bridge.poll()
    with Ledger(root / "ledger.sqlite3", contract) as ledger:
        bridge = Bridge(root, ledger)
        duplicate, = bridge.poll()
        snapshot = read_json(bridge.snapshot_path)
        events = read_events(root, 0, contract)
    if (first["status"] != "completed" or duplicate != {**first, "duplicate": True}
            or len(snapshot["jobs"]) != 1 or sum(event["name"] == "job.updated" for event in events) != 1
            or snapshot["jobs"][0]["jobId"] != first["payload"]["jobId"]):
        raise RuntimeError("Demo did not produce one durable Job and its replayed ACK")
    return {"bridgeRoot": str(root), "firstAck": first, "duplicateAck": duplicate,
            "snapshotSeq": snapshot["seq"], "eventNames": [event["name"] for event in events]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=PROJECT_ROOT,
                        help="Root containing canonical contracts/ and fixtures/")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("validate-fixtures", help="Validate registered fixtures without modifying them")
    preflight = commands.add_parser("preflight", help="Check the Windows scaffold dependencies")
    preflight.add_argument("--skill-root", required=True, type=Path)
    trial = commands.add_parser("demo", help="Run a fresh, repeatable synthetic restart/replay demo")
    trial.add_argument("--root", type=Path, help="Parent directory for a new demo run")
    daily = commands.add_parser("daily-issue", help="Build one arXiv DailyIssue into a Bridge root")
    daily.add_argument("--root", required=True, type=Path)
    daily.add_argument("--xml", type=Path, help="Offline arXiv Atom fixture; omit to fetch arXiv")
    daily.add_argument("--category", default="cs.AI")
    daily.add_argument("--profile", type=Path, help="JSON profile for keyword-profile-v1 scoring")
    daily.add_argument("--date", dest="local_date", required=True,
                       help="YYYY-MM-DD local date (explicit to avoid host timezone ambiguity)")
    daily.add_argument("--time-zone", default="Asia/Shanghai")
    daily.add_argument("--profile-id", default="default")
    daily.add_argument("--profile-version", default="profile-v1")
    daily.add_argument("--max-candidates", type=int, default=20)
    daily.add_argument("--ledger", type=Path)
    for name in ("seed-issue", "poll", "events", "reading-state"):
        action = commands.add_parser(name)
        action.add_argument("--root", required=True, type=Path, help="File Bridge root")
        if name != "events":
            action.add_argument("--ledger", type=Path, help="Defaults to ledger.sqlite3 under the Bridge root")
        if name == "seed-issue":
            action.add_argument("file", type=Path)
        elif name == "events":
            action.add_argument("--since", default=0, type=int)
        elif name == "reading-state":
            action.add_argument("--profile-id", default="")
            action.add_argument("--server-id", default="")
            action.add_argument("--kind", required=True, choices=("candidate", "item", "job", "issue"))
            action.add_argument("--target", required=True)
    serve = commands.add_parser("serve",
                                help="Run the regular Worker loop; scheduling stays off unless --enable-schedule")
    serve.add_argument("--root", required=True, type=Path, help="File Bridge root")
    serve.add_argument("--ledger", type=Path, help="Defaults to ledger.sqlite3 under the Bridge root")
    serve.add_argument("--state", type=Path, help="Scheduler state JSON; defaults under the Bridge root")
    serve.add_argument("--lock", type=Path, help="Single-instance lock; defaults under the Bridge root")
    serve.add_argument("--status", type=Path, help="Runtime status JSON; defaults under the Bridge root")
    serve.add_argument("--log", type=Path, help="JSONL runtime log; defaults under the Bridge root")
    serve.add_argument("--interval", type=float, default=300.0, help="Seconds between cycles")
    serve.add_argument("--once", action="store_true", help="Run one cycle and exit")
    serve.add_argument("--max-ticks", type=int, help="Stop after this many cycles (tests)")
    serve.add_argument("--enable-schedule", action="store_true",
                       help="Explicitly enable daily issue creation (off by default)")
    serve.add_argument("--time-zone", default="Asia/Shanghai")
    serve.add_argument("--lookback-days", type=int, default=7)
    serve.add_argument("--category", default="cs.AI")
    serve.add_argument("--profile", type=Path, help="Scoring profile JSON")
    serve.add_argument("--max-candidates", type=int, default=20)
    serve.add_argument("--openalex", action="store_true",
                       help="Enrich each tick with OpenAlex (default: by the tick's arXiv ids)")
    serve.add_argument("--openalex-per-page", type=int, default=25)
    serve.add_argument("--openalex-json", type=Path,
                       help="Offline OpenAlex works payload; mutually exclusive with --openalex")
    serve.add_argument("--openalex-targeted", action="store_true",
                       help="Explicit targeted enrichment (the default when --openalex is set)")
    serve.add_argument("--openalex-day-dump", action="store_true",
                       help="Use the legacy day dump instead of targeted arXiv-id enrichment")
    serve.add_argument("--xml", type=Path, help="Offline arXiv Atom fixture; omit to fetch arXiv")
    serve.add_argument("--flush-pipeline", type=Path,
                       help="JSON pipeline config used to flush pending writes")
    serve.add_argument("--gateway-file", type=Path,
                       help="git-ignored gateway description; its key only enters the process env")
    serve.add_argument("--gateway-model", help="override the model named in the gateway file")
    serve.add_argument("--gateway-chunk", type=int,
                       help="translator paragraphs per request (default 8; qwen needs 1)")
    serve.add_argument("--zotero-db", type=Path,
                       help="isolated zotero.sqlite used to resolve numeric item ids after a write")
    serve.add_argument("--tick-date",
                       help="run the tick as if it were this local date (YYYY-MM-DD)")
    serve.add_argument("--build-max", type=int, default=1,
                       help="queued Jobs to build per cycle (0 disables the build step)")
    serve.add_argument("--max-build-tokens", type=int, default=200_000,
                       help="token budget for one build/round; also caps the gateway translator")
    serve.add_argument("--auto-select", action="store_true",
                       help="turn the best profile-gated candidates of a new issue into Jobs")
    serve.add_argument("--auto-select-max", type=int, default=1,
                       help="papers to auto-select per tick")
    serve.add_argument("--fallback-max", type=int, default=1,
                       help="after a paper-specific build failure try up to N next "
                            "profile-gated candidates from the same issue (needs --auto-select)")
    serve.add_argument("--auto-select-min-score", type=int,
                       help="override the profile gate with a minimum total score")
    serve.add_argument("--allow-ungated", action="store_true",
                       help="auto-select even when the profile gate failed")
    serve.add_argument("--resolve-ids", type=Path,
                       help="JSON map of item keys to isolated numeric IDs")
    serve.add_argument("--authorization-timeout", type=float, default=240.0)
    serve.add_argument("--profile-id", default="default")
    serve.add_argument("--server-id", default="")
    smoke = commands.add_parser("zotero-smoke",
                                help="Isolated Zotero 10 local API smoke run; dry-run unless --execute")
    zotero_smoke.add_arguments(smoke)
    args = parser.parse_args(argv)
    project = args.project_root.resolve()
    try:
        if args.command == "zotero-smoke":
            if not hasattr(args, "validation_root"):
                args.validation_root = project / "worker" / "validation" / "zotero"
            code, report = zotero_smoke.run(args)
            text = json.dumps(report, indent=2, ensure_ascii=True)
            if args.report:
                args.report.parent.mkdir(parents=True, exist_ok=True)
                args.report.write_text(text + "\n", encoding="utf-8")
            print(text)
            return code
        if args.command == "preflight":
            report = check_environment(args.skill_root.resolve())
            print(json.dumps(report, indent=2, ensure_ascii=True))
            return int(bool(report["missing"]))
        contract = Contract(project / "contracts")
        if args.command == "validate-fixtures":
            paths = validate_fixtures(contract, project / "fixtures")
            for path in paths:
                print(f"PASS {path}")
            print(f"PASS all {len(paths)} registered fixtures")
            return 0
        if args.command == "daily-issue":
            db_path = args.ledger or args.root / "ledger.sqlite3"
            db_path.parent.mkdir(parents=True, exist_ok=True)
            entries = (parse_atom(args.xml.read_bytes(), source_id=args.category)
                       if args.xml else fetch_entries_for_day(args.category, args.local_date,
                                                              max_results=args.max_candidates))
            profile = load_profile(args.profile) if args.profile else None
            issue_profile = IssueProfile(
                profile_id=profile.profile_id if profile else args.profile_id,
                profile_version=profile.profile_version if profile else args.profile_version,
                categories=profile.categories if profile else (args.category,),
                max_candidates=args.max_candidates,
            )
            issue = build_issue(
                entries,
                local_date=args.local_date,
                time_zone=args.time_zone,
                profile=issue_profile,
                scorer=profile_scorer(profile) if profile else None,
            )
            with Ledger(db_path, contract) as ledger:
                bridge = Bridge(args.root, ledger)
                persisted, created = ensure_issue(ledger, issue)
                bridge.publish()
            report = {"issueId": persisted["issueId"], "created": created,
                      "candidateCount": len(persisted["candidates"]),
                      "sourceStatus": persisted["sources"][0]["status"],
                      "ledger": str(db_path), "bridgeRoot": str(args.root)}
            print(json.dumps(report, indent=2, ensure_ascii=True))
            return 0
        if args.command == "serve":
            root = args.root.resolve()
            db_path = args.ledger or root / "ledger.sqlite3"
            db_path.parent.mkdir(parents=True, exist_ok=True)
            if args.max_build_tokens < 1:
                parser.error("--max-build-tokens must be positive")
            import os

            if args.gateway_file:
                from .http_translator import load_gateway_env

                os.environ.update(load_gateway_env(args.gateway_file, model=args.gateway_model,
                                                   chunk=args.gateway_chunk))
            # One build/round budget: the JobRunner and the translator both stop at
            # this number, so a huge paper cannot spend without bound in one call.
            os.environ["PAPERLOOP_TRANSLATOR_MAX_TOKENS"] = str(args.max_build_tokens)
            state_path = args.state or root / "scheduler-state.json"
            lock_path = args.lock or root / "worker.lock"
            status_path = args.status or root / "runtime-status.json"
            log_path = args.log or root / "runtime.log"
            with Ledger(db_path, contract) as ledger:
                flush = (load_pipeline_flush(args.flush_pipeline, ledger,
                                             resolve_ids=args.resolve_ids,
                                             authorization_timeout=args.authorization_timeout)
                         if args.flush_pipeline else None)
                builder = (load_pipeline_builder(args.flush_pipeline, ledger,
                                                 db_path=args.zotero_db,
                                                 bridge_root=root,
                                                 authorization_timeout=args.authorization_timeout,
                                                 max_tokens=args.max_build_tokens)
                           if args.flush_pipeline and args.build_max > 0 else None)
                planner = None
                fallback = None
                if args.auto_select:
                    policy = AutoSelectPolicy(
                        max_papers=args.auto_select_max,
                        min_total=args.auto_select_min_score,
                        require_gate=not args.allow_ungated)
                    scope = (args.profile_id, args.server_id)
                    planner = lambda tick: auto_select_plan(tick, ledger, scope, policy)
                    fallback_policy = AutoSelectPolicy(
                        max_papers=1,
                        min_total=args.auto_select_min_score,
                        require_gate=not args.allow_ungated)
                    fallback = lambda issue_id: auto_select_issue(
                        ledger, scope, issue_id, fallback_policy)
                bridge = Bridge(root, ledger, flush=flush)
                fixed = (parse_atom(args.xml.read_bytes(), source_id=args.category)
                         if args.xml else None)

                arxiv_by_day: dict[str, list] = {}

                def fetch(day: str):
                    if day not in arxiv_by_day:
                        # Fetch the day being ticked, not "whatever is newest now";
                        # otherwise a catch-up tick labels today's feed as that day.
                        arxiv_by_day[day] = (fixed if fixed is not None
                                             else fetch_entries_for_day(args.category, day,
                                                                        max_results=args.max_candidates))
                    return arxiv_by_day[day]

                profile = load_profile(args.profile) if args.profile else None
                issue_profile = IssueProfile(
                    profile_id=profile.profile_id if profile else args.profile_id,
                    profile_version=profile.profile_version if profile else "profile-v1",
                    categories=profile.categories if profile else (args.category,),
                    max_candidates=args.max_candidates,
                )
                extra_fetches = ()
                if args.openalex and args.openalex_json:
                    parser.error("--openalex and --openalex-json are mutually exclusive")
                if args.openalex_targeted and args.openalex_json:
                    parser.error("--openalex-targeted and --openalex-json are mutually exclusive")
                if args.openalex_day_dump and args.openalex_json:
                    parser.error("--openalex-day-dump and --openalex-json are mutually exclusive")
                if args.openalex_day_dump and not args.openalex:
                    parser.error("--openalex-day-dump requires --openalex")
                if args.openalex_json:
                    from .multi_source import parse_openalex_response

                    payload = json.loads(args.openalex_json.read_text(encoding="utf-8"))
                    extra_fetches = (("openalex", lambda _day: parse_openalex_response(payload)),)
                elif args.openalex and args.openalex_day_dump:
                    from .multi_source import fetch_openalex

                    # A profile can cover several arXiv categories; OpenAlex then
                    # needs the union of their topics instead of only --category.
                    openalex_categories = tuple(profile.categories) if profile else None
                    extra_fetches = (("openalex", lambda day: fetch_openalex(
                        day, per_page=args.openalex_per_page, category=args.category,
                        categories=openalex_categories)),)
                elif args.openalex or args.openalex_targeted:
                    from .multi_source import fetch_openalex_for_arxiv

                    def targeted(day: str):
                        return fetch_openalex_for_arxiv([entry.arxiv_id for entry in fetch(day)])

                    extra_fetches = (("openalex", targeted),)
                scheduler = Scheduler(
                    ledger,
                    ScheduleConfig(time_zone=args.time_zone, lookback_days=args.lookback_days,
                                   enabled=args.enable_schedule),
                    fetch=fetch, profile=issue_profile,
                    scorer=profile_scorer(profile) if profile else None,
                    state_path=state_path, flush=flush,
                    scope=(args.profile_id, args.server_id),
                    extra_fetches=extra_fetches)
                stop = threading.Event()
                previous = {}
                fixed_now = None
                if args.tick_date:
                    from datetime import datetime as _datetime
                    from zoneinfo import ZoneInfo as _ZoneInfo

                    fixed_now = _datetime.fromisoformat(
                        f"{args.tick_date}T09:00:00").replace(tzinfo=_ZoneInfo(args.time_zone))

                def _stop(_signum, _frame):
                    stop.set()

                for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
                    signum = getattr(signal, name, None)
                    if signum is None:
                        continue
                    try:
                        previous[signum] = signal.signal(signum, _stop)
                    except (OSError, ValueError):
                        pass
                try:
                    runtime = WorkerRuntime(scheduler, bridge, lock_path=lock_path,
                                            status_path=status_path, log_path=log_path,
                                            interval=args.interval, stop_event=stop,
                                            max_ticks=1 if args.once else args.max_ticks,
                                            build=builder, max_builds=args.build_max,
                                            auto_select=planner,
                                            fallback_select=fallback,
                                            max_fallbacks=(args.fallback_max
                                                           if args.auto_select else 0),
                                            now=(lambda: fixed_now) if args.tick_date else None)
                    report = runtime.run()
                finally:
                    for signum, handler in previous.items():
                        try:
                            signal.signal(signum, handler)
                        except (OSError, ValueError):
                            pass
                report["bridgeRoot"] = str(root)
                report["ledger"] = str(db_path)
                print(json.dumps(report, indent=2, ensure_ascii=True))
                return 0
        if args.command == "demo":
            report = demo(project, args.root or project / "worker/validation/demo", contract)
        elif args.command == "events":
            if args.since < 0:
                parser.error("--since must be non-negative")
            report = read_events(args.root, args.since, contract)
        else:
            db_path = args.ledger or args.root / "ledger.sqlite3"
            if args.command == "reading-state":
                if not db_path.is_file():
                    raise FileNotFoundError(f"Ledger does not exist: {db_path}")
                with Ledger(db_path, contract) as ledger:
                    state = ledger.reading_state(args.kind, args.target, (args.profile_id, args.server_id))
                report = {"kind": args.kind, "target": args.target, "state": state}
            else:
                db_path.parent.mkdir(parents=True, exist_ok=True)
                with Ledger(db_path, contract) as ledger:
                    bridge = Bridge(args.root, ledger)
                    if args.command == "seed-issue":
                        issue = read_json(args.file)
                        ledger.seed_issue(issue)
                        bridge.publish()
                        report = {"issueId": issue["issueId"]}
                    else:
                        report = bridge.poll()
        print(json.dumps(report, indent=2, ensure_ascii=True))
        return int(args.command == "poll" and any(ack["status"] in {"rejected", "failed"} for ack in report))
    except zotero_smoke.GateError as exc:
        print(f"GateError: {exc}", file=sys.stderr)
        return zotero_smoke.GATE_EXIT
    except RuntimeBusy as exc:
        print(f"RuntimeBusy: {exc}", file=sys.stderr)
        return 3
    except (ContractError, OSError, sqlite3.Error, RuntimeError, ValueError, ZoteroFailure) as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
