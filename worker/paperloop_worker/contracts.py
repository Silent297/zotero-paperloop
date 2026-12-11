"""Load the canonical v0.1 JSON Schema and validate wire models."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path, PurePosixPath, PureWindowsPath

from jsonschema import Draft202012Validator, FormatChecker

from . import __version__

VERSION = "0.1"
PRODUCER = f"paperloop-worker/{__version__}"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")
_RESERVED = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", re.I)


class ContractError(ValueError):
    """Invalid data was rejected before executing an operation."""


def file_id(value: object) -> bool:
    return isinstance(value, str) and bool(_SAFE_ID.fullmatch(value)) and not _RESERVED.match(value)


def _strict_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ContractError("JSON contains a repeated property")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ContractError(f"JSON contains an invalid numeric constant ({value})")


def _parse_float(value: str) -> float:
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ContractError("JSON number is outside the supported finite range")
    return parsed


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_strict_object,
                          parse_constant=_reject_constant, parse_float=_parse_float)
    except (ValueError, RecursionError) as exc:
        # Input may carry private values. Expose locations and fixed diagnostics only.
        if isinstance(exc, json.JSONDecodeError):
            raise ContractError(f"Malformed JSON at line {exc.lineno}, column {exc.colno}") from exc
        if isinstance(exc, ContractError):
            raise
        raise ContractError("Malformed UTF-8 JSON") from exc


def json_text(value: object) -> str:
    return json.dumps(value, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(",", ":"))


def validate_artifact_path(value: str | None) -> None:
    if value is None:
        return
    path = PurePosixPath(value)
    windows = PureWindowsPath(value)
    if (not path.parts or path.is_absolute() or windows.anchor or "\\" in value
            or any(part in (".", "..", "") for part in value.split("/"))
            or any(part[-1] in " ." or _RESERVED.match(part) or re.search(r'[\x00-\x1f<>:"|?*]', part)
                   for part in path.parts)):
        raise ContractError("Artifact.pathRef must be a controlled relative path")


class Contract:
    def __init__(self, root: Path):
        self.schema = read_json(root / f"v{VERSION}" / "paperloop.schema.json")
        Draft202012Validator.check_schema(self.schema)
        self.validators = {}

    def validate(self, name: str, data: object) -> None:
        if name in {"Command", "Ack", "Event", "Snapshot"}:
            if isinstance(data, dict) and data.get("contractVersion") != VERSION:
                raise ContractError(f"Unsupported contractVersion, expected {VERSION}")
        if name not in self.schema["$defs"]:
            raise ContractError("Unknown schema definition")
        if name not in self.validators:
            self.validators[name] = Draft202012Validator(
                {"$schema": self.schema["$schema"], "$defs": self.schema["$defs"], "$ref": f"#/$defs/{name}"},
                format_checker=FormatChecker(),
            )
        error = next(self.validators[name].iter_errors(data), None)
        if error is not None:
            pointer = "/".join(str(x) for x in error.path)
            raise ContractError(f"{name} /{pointer} failed {error.validator} validation")
        if name == "Job":
            for artifact in data["artifacts"]:
                validate_artifact_path(artifact["pathRef"])
        elif name == "Artifact":
            validate_artifact_path(data["pathRef"])
        elif name == "Snapshot":
            for job in data["jobs"]:
                for artifact in job["artifacts"]:
                    validate_artifact_path(artifact["pathRef"])


def validate_fixtures(contract: Contract, fixtures: Path) -> list[str]:
    manifest = read_json(fixtures / "manifest.json")
    if manifest["contractVersion"] != VERSION:
        raise ContractError(f"Unsupported fixture contractVersion, expected {VERSION}")
    paths = []
    for entry in manifest["fixtures"]:
        relative = entry["path"]
        contract.validate(entry["definition"], read_json(fixtures / relative))
        paths.append(relative)
    return paths
