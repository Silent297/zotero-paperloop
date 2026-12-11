"""Isolated ``zotero-smoke`` CLI for the Zotero 10 local API (PaperLoop M1).

The command is deliberately hostile to accidents:

* it refuses to run without an isolated profile, an expected Server-ID, an
  explicit authorization-prompt permission and ``--synthetic-only``;
* it never writes unless ``--execute`` is passed (the default is a dry-run
  plan that performs no network request at all);
* the JSON report contains status codes, object keys, versions and content
  hashes only. Local API keys, upload keys, authorization response bodies and
  item payloads are never serialized.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .zotero_local import (APP_NAME, DEFAULT_BASE_URL, AttachmentSpec, ExpectedTarget, IntentStore, LibraryWriter,
                           LocalApiClient, LoopbackTransport, ResultPackage, derive_key, now_iso,
                           verify_artifact, ZoteroFailure)

GATE_EXIT = 2
RUNTIME_EXIT = 1

DEFAULT_DATA_DIR = Path.home() / "Zotero"
DEFAULT_PROFILE_ROOT = Path.home() / "AppData" / "Roaming" / "Zotero" / "Zotero" / "Profiles"
_DATA_DIR_PREF = re.compile(r'user_pref\("extensions\.zotero\.dataDir",\s*"([^"]+)"\)')
_LOCAL_API_PREF = re.compile(r'user_pref\("extensions\.zotero\.httpServer\.localAPI\.enabled",\s*true\)')
_SECRET_PATTERNS = (re.compile(r"Zotero-API-Key\s*:", re.I), re.compile(r"uploadKey\"?\s*:", re.I),
                    re.compile(r"Authorization\s*:", re.I), re.compile(r"Bearer\s+[A-Za-z0-9]", re.I))


class GateError(Exception):
    """A safety gate refused the run before any request was made."""


def _under(path: Path, root: Path) -> bool:
    try:
        resolved, base = path.resolve(), root.resolve()
    except OSError:
        return False
    return resolved == base or base in resolved.parents


def check_isolated_profile(profile: Path) -> dict:
    """Prove that the profile is an isolated one and not the user's default profile."""
    if not profile.is_dir():
        raise GateError(f"--isolated-profile is not a directory: {profile}")
    if _under(profile, DEFAULT_PROFILE_ROOT) or _under(profile, DEFAULT_DATA_DIR):
        raise GateError("Refusing the default Zotero profile or data directory")
    user_js = profile / "user.js"
    if not user_js.is_file():
        raise GateError(f"Isolated profile has no user.js: {user_js}")
    text = user_js.read_text(encoding="utf-8", errors="replace")
    match = _DATA_DIR_PREF.search(text)
    if not match:
        raise GateError("user.js does not pin extensions.zotero.dataDir; isolation cannot be proven")
    data_dir = Path(match.group(1))
    if _under(data_dir, DEFAULT_DATA_DIR):
        raise GateError("user.js pins the default Zotero data directory")
    if not _LOCAL_API_PREF.search(text):
        raise GateError("user.js does not enable extensions.zotero.httpServer.localAPI.enabled")
    return {"profile": str(profile), "dataDir": str(data_dir), "userJs": str(user_js)}


def resolve_inputs(inputs: Path | None, validation_root: Path) -> Path:
    if inputs is not None:
        if not (inputs / "manifest.json").is_file():
            raise GateError(f"--inputs has no manifest.json: {inputs}")
        return inputs
    candidates = sorted(path for path in validation_root.glob("inputs-*") if (path / "manifest.json").is_file())
    if len(candidates) != 1:
        raise GateError(f"Pass --inputs explicitly; found {len(candidates)} prepared input directories")
    return candidates[0]


def load_manifest(inputs: Path, *, synthetic_only: bool) -> dict:
    try:
        manifest = json.loads((inputs / "manifest.json").read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        raise GateError(f"manifest.json is unreadable: {type(exc).__name__}") from exc
    if not isinstance(manifest, dict) or not isinstance(manifest.get("artifacts"), list):
        raise GateError("manifest.json does not describe artifacts")
    if synthetic_only and manifest.get("purpose") != "synthetic-isolated-test":
        raise GateError("manifest purpose is not synthetic-isolated-test; refusing a real paper")
    return manifest


def build_package(inputs: Path, manifest: dict, *, job_id: str, collection_keys: tuple[str, ...],
                  page_counter=None) -> tuple[ResultPackage, list[dict]]:
    """Build the result package and verify every artifact against the manifest."""
    artifacts: list[dict] = []
    specs: list[AttachmentSpec] = []
    for entry in manifest["artifacts"]:
        role = entry.get("role")
        path_ref = entry.get("pathRef")
        if not isinstance(role, str) or not isinstance(path_ref, str):
            raise GateError("manifest artifact is missing role or pathRef")
        verified = verify_artifact(inputs, path_ref, role, expect_pdf=True, page_counter=page_counter)
        if entry.get("sha256") and entry["sha256"] != verified.sha256:
            raise GateError(f"{role} sha256 differs from the manifest")
        if entry.get("md5") and entry["md5"] != verified.md5:
            raise GateError(f"{role} md5 differs from the manifest")
        if entry.get("bytes") is not None and int(entry["bytes"]) != verified.bytes:
            raise GateError(f"{role} size differs from the manifest")
        if entry.get("pages") is not None and verified.pages is not None and int(entry["pages"]) != verified.pages:
            raise GateError(f"{role} page count differs from the manifest")
        artifacts.append(verified.to_dict())
        specs.append(AttachmentSpec(role, path_ref, entry.get("title"), entry.get("pages")))
    title = manifest.get("title")
    if not isinstance(title, str) or not title:
        raise GateError("manifest has no title")
    package = ResultPackage(
        job_id=job_id, canonical_id=f"paperloop-smoke:{title}", title=title, artifact_root=inputs,
        creators=(), item_type="journalArticle", doi=None, arxiv_id=None, venue="PaperLoop isolated smoke",
        date=None, collections=tuple(collection_keys), tags=("paperloop-smoke",),
        note_path_ref=manifest.get("notePathRef"), attachments=tuple(specs))
    return package, artifacts


def build_plan(package: ResultPackage, target: ExpectedTarget) -> dict:
    """Deterministic, offline description of what an execute run would do."""
    prefix = f"/api/users/{target.library_id}"
    return {
        "writes": False,
        "parentKey": derive_key("paperloop", package.canonical_id, "parent"),
        "noteKey": derive_key("paperloop", package.canonical_id, "note") if package.note_path_ref else None,
        "attachmentKeys": {spec.role: derive_key("paperloop", package.canonical_id, spec.role)
                           for spec in package.attachments},
        "order": ["probe", "authorize", "reconcile", "parent+note", "attachment:original_pdf",
                  "attachment:bilingual_pdf", "readback"],
        "endpoints": [f"GET {prefix}/items?limit=1", f"POST {prefix}/items", f"PATCH {prefix}/items/<parentKey>",
                      f"POST {prefix}/items/<attachmentKey>/file", "POST /api/local/uploads/<uploadKey>",
                      f"POST {prefix}/items/<attachmentKey>/file (upload=<uploadKey>)",
                      f"GET {prefix}/items/<parentKey>/children"],
        "preconditions": ["instance identity header on every write", "local write key header on every write",
                          "If-Unmodified-Since-Version for library and object CAS",
                          "If-None-Match: * for a new file, If-Match: <md5> for a replacement"],
    }


def assert_redacted(report: dict) -> None:
    """Structural guarantee: no header name, key or upload key can reach the report."""
    text = json.dumps(report, ensure_ascii=True, sort_keys=True)
    for pattern in _SECRET_PATTERNS:
        if pattern.search(text):
            raise GateError(f"report would leak {pattern.pattern}")


def run(args) -> tuple[int, dict]:
    """Execute the smoke command and return ``(exit code, redacted report)``."""
    if not args.allow_authorization_prompt:
        raise GateError("--allow-authorization-prompt is required; the run may show one Zotero dialog")
    if not args.synthetic_only:
        raise GateError("--synthetic-only is required; this command never touches a real paper")
    if args.authorization_timeout_seconds <= 0:
        raise GateError("--authorization-timeout-seconds must be positive")
    if not args.expect_server_id or not args.expect_server_id.strip():
        raise GateError("--expect-server-id must be a non-empty instance id")
    profile = check_isolated_profile(args.isolated_profile)
    inputs = resolve_inputs(args.inputs, args.validation_root)
    manifest = load_manifest(inputs, synthetic_only=True)
    page_counter = _page_counter() if not args.skip_page_check else None
    package, artifacts = build_package(inputs, manifest, job_id=args.job_id,
                                       collection_keys=tuple(args.collection_key or ()),
                                       page_counter=page_counter)
    target = ExpectedTarget(server_id=args.expect_server_id, library_id=args.library_id,
                            collection_keys=tuple(args.collection_key or ()))
    intent_path = args.intent or inputs.parent / f"intent-{inputs.name}.json"
    report = {
        "tool": "zotero-smoke", "workerVersion": _version(), "generatedAt": now_iso(),
        "mode": "execute" if args.execute else "dry-run",
        "gates": {"isolatedProfile": profile, "expectServerId": args.expect_server_id,
                  "allowAuthorizationPrompt": True, "syntheticOnly": True,
                  "authorizationTimeoutSeconds": args.authorization_timeout_seconds,
                  "execute": bool(args.execute)},
        "target": target.to_dict(),
        "inputs": {"root": str(inputs), "manifestPurpose": manifest.get("purpose"), "title": manifest.get("title"),
                   "notePathRef": manifest.get("notePathRef"), "artifacts": artifacts},
        "package": package.to_dict(),
        "plan": build_plan(package, target),
        "intentPath": str(intent_path),
        "probe": None, "outcome": None, "reconcile": None, "cleanup": None, "warnings": [],
    }
    if not args.execute:
        if args.probe:
            client = LocalApiClient(
                LoopbackTransport(authorization_timeout=args.authorization_timeout_seconds),
                base_url=args.base_url, app_name=APP_NAME, library_id=args.library_id)
            try:
                identity = client.probe()
                report["probe"] = {**identity.to_dict(), "matchesExpected": identity.server_id == target.server_id}
                if identity.server_id != target.server_id:
                    report["warnings"].append("SERVER_CHANGED: observed instance differs from --expect-server-id")
            except ZoteroFailure as failure:
                report["probe"] = {"error": failure.error_info("zotero-smoke"),
                                   "classification": failure.classification}
            report["probe"]["steps"] = list(client.steps)
        report["cleanup"] = {"intentFile": str(intent_path),
                             "note": "dry-run performed no write; nothing to roll back"}
        assert_redacted(report)
        return 0, report

    client = LocalApiClient(
        LoopbackTransport(authorization_timeout=args.authorization_timeout_seconds),
        base_url=args.base_url, app_name=APP_NAME, library_id=args.library_id)
    writer = LibraryWriter(client, IntentStore(intent_path),
                           allow_authorization_prompt=args.allow_authorization_prompt,
                           max_attempts=args.max_attempts,
                           verify_storage_bytes=not args.skip_storage_readback,
                           page_counter=page_counter, correlation_id="zotero-smoke")
    outcome = writer.flush_pending(args.job_id, package, target)
    report["outcome"] = outcome.to_dict()
    state = writer.reconcile(target, package.canonical_id, [spec.role for spec in package.attachments])
    report["reconcile"] = state.to_dict()
    report["cleanup"] = {
        "intentFile": str(intent_path),
        "parentKey": (outcome.parent or {}).get("itemKey"),
        "noteKey": outcome.note_key,
        "attachmentKeys": [entry.get("attachmentKey") for entry in outcome.attachments],
        "revoke": "Zotero Settings > Advanced > Clear Write Authorizations (isolated instance only)",
        "rollback": "Trash the listed keys in the isolated library, then close the isolated Zotero instance",
    }
    assert_redacted(report)
    return 0 if outcome.status == "ready" else RUNTIME_EXIT, report


def _page_counter():
    try:
        from pypdf import PdfReader  # optional; only the smoke CLI counts pages
    except ImportError:
        return None

    def counter(data: bytes) -> int:
        import io

        return len(PdfReader(io.BytesIO(data)).pages)

    return counter


def _version() -> str:
    from . import __version__

    return __version__


def add_arguments(parser) -> None:
    parser.add_argument("--isolated-profile", required=True, type=Path,
                        help="Isolated Zotero profile directory; the default profile is refused")
    parser.add_argument("--expect-server-id", required=True,
                        help="Zotero-Server-ID the run is allowed to talk to")
    parser.add_argument("--allow-authorization-prompt", action="store_true",
                        help="Required: permit at most one Zotero write-authorization dialog")
    parser.add_argument("--authorization-timeout-seconds", type=float, default=15.0,
                        help="Separate wait deadline for POST /api/local/authorize (default: 15s)")
    parser.add_argument("--synthetic-only", action="store_true",
                        help="Required: refuse any input that is not a synthetic fixture")
    parser.add_argument("--execute", action="store_true", help="Perform writes; default is a dry-run plan")
    parser.add_argument("--probe", action="store_true", help="In dry-run, also read GET /api/ (never writes)")
    parser.add_argument("--inputs", type=Path, help="Prepared inputs directory containing manifest.json")
    parser.add_argument("--intent", type=Path, help="Write-intent file path (default next to the inputs)")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--library-id", type=int, default=0)
    parser.add_argument("--collection-key", action="append", default=[])
    parser.add_argument("--job-id", default="job-zotero-smoke")
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--skip-storage-readback", action="store_true",
                        help="Do not read stored attachment bytes back from the isolated data directory")
    parser.add_argument("--skip-page-check", action="store_true", help="Do not verify PDF page counts")
    parser.add_argument("--report", type=Path, help="Also write the redacted JSON report to this path")
