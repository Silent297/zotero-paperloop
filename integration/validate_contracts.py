"""Build the synthetic ready snapshot and validate every registered M0 fixture.

Run from the project root with Python + jsonschema:
    python integration/validate_contracts.py
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import jsonschema

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures"
SCHEMA = json.loads((ROOT / "contracts/v0.1/paperloop.schema.json").read_text(encoding="utf-8"))
MANIFEST = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))


def load(relative: str):
    return json.loads((FIXTURES / relative).read_text(encoding="utf-8"))


def build_ready_snapshot() -> None:
    snapshot = {
        "contractVersion": "0.1",
        "producer": "paperloop-worker/0.0.0-synthetic",
        "occurredAt": "2026-12-10T08:30:00+08:00",
        "seq": 2,
        "issues": [load("issues/today.json")],
        "jobs": [load("jobs/ready.json")],
        "health": {
            "workerVersion": "0.0.0-synthetic",
            "contractVersion": "0.1",
            "zoteroReachable": True,
            "authState": "authorized",
            "serverId": "synthetic-zotero-instance",
        },
    }
    target = FIXTURES / "snapshots/ready.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    build_ready_snapshot()
    failures = []
    for entry in MANIFEST["fixtures"]:
        data = load(entry["path"])
        validator = jsonschema.Draft202012Validator(
            {"$schema": SCHEMA["$schema"], "$defs": SCHEMA["$defs"], "$ref": f"#/$defs/{entry['definition']}"}
        )
        errors = sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path))
        if errors:
            for error in errors:
                location = "/".join(str(x) for x in error.absolute_path)
                failures.append(f"{entry['path']} [{location}]: {error.message}")
        else:
            print(f"PASS {entry['scenario']}: {entry['path']}")
    if failures:
        print("\n".join(failures))
        return 1
    print(f"All {len(MANIFEST['fixtures'])} fixtures passed contract v0.1.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
