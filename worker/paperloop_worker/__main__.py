"""Headless entry point for the PaperLoop v0.1 Worker."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import tempfile
from pathlib import Path

from .bridge import Bridge, read_events
from .contracts import PROJECT_ROOT, Contract, ContractError, read_json, validate_fixtures
from .ledger import Ledger
from .preflight import check_environment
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
    except (ContractError, OSError, sqlite3.Error, RuntimeError, ZoteroFailure) as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
