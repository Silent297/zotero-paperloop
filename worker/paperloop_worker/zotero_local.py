"""Auditable Zotero 10 local API client and LibraryWriter (PaperLoop M1).

Baseline: the Zotero 10.0.10 desktop local API on ``http://127.0.0.1:23119/api/``
(write authorization through ``POST /api/local/authorize``, ``Zotero-Server-ID``
instance identity, local per-instance object versions used as CAS preconditions
and the three-phase local file upload).

Only the Python standard library is used here so the module can be embedded in
the headless Worker without pulling the contract loader or the ledger in.

Secrets discipline: local API keys and upload keys never appear in step logs,
exceptions, the persisted write intent or any report. Keys live only in
:class:`KeyStore` (memory) and are attached to a request as headers.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import secrets
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Mapping, Sequence
from urllib.parse import quote, urlencode, urlsplit

DEFAULT_BASE_URL = "http://127.0.0.1:23119"
APP_NAME = "PaperLoop Worker"
API_VERSION = "3"

SERVER_ID_HEADER = "zotero-server-id"
API_KEY_HEADER = "zotero-api-key"
API_VERSION_HEADER = "zotero-api-version"
SCHEMA_VERSION_HEADER = "zotero-schema-version"
LAST_MODIFIED_HEADER = "last-modified-version"
WRITE_TOKEN_HEADER = "zotero-write-token"
RETRY_AFTER_HEADER = "retry-after"

UPLOAD_PATH_PREFIX = "/api/local/uploads/"
KEY_ALPHABET = "23456789ABCDEFGHIJKLMNPQRSTUVWXYZ"
KEY_PATTERN = re.compile(r"^[23456789ABCDEFGHIJKLMNPQRSTUVWXYZ]{8}$")
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "[::1]"})

# Stable error codes from contracts/v0.1/state-machine.md.
ERROR_CODES = frozenset({
    "ZOTERO_OFFLINE", "AUTH_REQUIRED", "AUTH_DENIED", "WRITE_LOCKED", "WRITE_CONFLICT",
    "SERVER_CHANGED", "UPLOAD_INTERRUPTED", "CONTRACT_MISMATCH", "PAPER_MISMATCH", "INTERNAL_ERROR",
})

# Job.pendingWriteReason enum from contracts/v0.1/paperloop.schema.json.
PENDING_REASONS = {
    "ZOTERO_OFFLINE": "zotero_not_running",
    "AUTH_REQUIRED": "not_authorized",
    "AUTH_DENIED": "not_authorized",
    "WRITE_LOCKED": "library_locked_409",
    "WRITE_CONFLICT": "version_conflict_412",
    "SERVER_CHANGED": "server_id_changed",
    "UPLOAD_INTERRUPTED": "other",
    "CONTRACT_MISMATCH": "other",
    "PAPER_MISMATCH": "other",
    "INTERNAL_ERROR": "other",
}

# Codes that leave the Job waiting in pending_write instead of failing it.
PENDING_WRITE_CODES = frozenset({
    "ZOTERO_OFFLINE", "AUTH_REQUIRED", "AUTH_DENIED", "WRITE_LOCKED", "WRITE_CONFLICT", "SERVER_CHANGED",
    "UPLOAD_INTERRUPTED",
})

# A single-use key is consumed by the first request that gets past authorization.
NON_CONSUMING_STATUSES = frozenset({401, 403, 428})
SUCCESS_STATUSES = frozenset({200, 201, 204})


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def derive_key(*parts: str) -> str:
    """Derive a deterministic 8-character Zotero object key from stable inputs.

    Deterministic keys make a replayed result package address the same objects
    instead of creating a second parent, note or attachment.
    """
    digest = hashlib.sha256("\x1f".join(parts).encode("utf-8")).digest()
    return "".join(KEY_ALPHABET[byte % len(KEY_ALPHABET)] for byte in digest[:8])


def redact_path(path: str) -> str:
    """Remove an upload key from a path before it is recorded in a step log."""
    marker = UPLOAD_PATH_PREFIX
    if path.startswith(marker):
        return marker + "<redacted>"
    return path


class ZoteroFailure(Exception):
    """Classified local API failure. Never carries headers, keys or response bodies."""

    def __init__(self, code: str, message: str, *, retryable: bool = False, stage: str | None = None,
                 status: int | None = None, classification: str | None = None, detail: str | None = None,
                 retry_after: float | None = None):
        if code not in ERROR_CODES:
            raise ValueError(f"Unsupported error code: {code}")
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.stage = stage
        self.status = status
        self.classification = classification
        self.detail = detail
        self.retry_after = retry_after

    def error_info(self, correlation_id: str) -> dict:
        """Contract v0.1 ErrorInfo shape."""
        detail = self.detail
        if self.status is not None:
            detail = f"http={self.status} {self.classification or ''}".strip() + (f"; {detail}" if detail else "")
        return {"code": self.code, "message": self.message, "retryable": self.retryable,
                "stage": self.stage, "detail": detail or None, "correlationId": correlation_id}

    @property
    def pending_reason(self) -> str | None:
        return PENDING_REASONS.get(self.code)

    def __repr__(self) -> str:
        return (f"ZoteroFailure(code={self.code!r}, status={self.status!r}, "
                f"classification={self.classification!r}, stage={self.stage!r})")


class TransportError(Exception):
    """The local API could not be reached or the request was refused locally."""


@dataclass(frozen=True)
class HttpRequest:
    method: str
    url: str
    headers: Mapping[str, str] = field(default_factory=dict)
    body: bytes | None = None


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str] = field(default_factory=dict)
    body: bytes = b""

    def header(self, name: str) -> str | None:
        return self.headers.get(name.lower())

    def json(self) -> object | None:
        if not self.body:
            return None
        try:
            return json.loads(self.body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None


class LoopbackTransport:
    """Plain HTTP transport restricted to loopback; proxies and redirects are never used."""

    def __init__(self, timeout: float = 15.0, *, authorization_timeout: float | None = None):
        self.timeout = timeout
        self.authorization_timeout = timeout if authorization_timeout is None else authorization_timeout

    def send(self, request: HttpRequest) -> HttpResponse:
        return self._send(request, self.timeout)

    def send_authorization(self, request: HttpRequest) -> HttpResponse:
        """Use a separate deadline while the user responds to Zotero's prompt."""
        return self._send(request, self.authorization_timeout)

    def _send(self, request: HttpRequest, timeout: float) -> HttpResponse:
        parts = urlsplit(request.url)
        host = (parts.hostname or "").lower()
        if parts.scheme != "http":
            raise TransportError("Only plain http is allowed for the local API")
        if host not in LOOPBACK_HOSTS:
            raise TransportError(f"Refusing non-loopback host: {host or '<empty>'}")
        target = parts.path or "/"
        if parts.query:
            target = f"{target}?{parts.query}"
        connection = http.client.HTTPConnection(host, parts.port or 80, timeout=timeout)
        try:
            connection.request(request.method, target, body=request.body, headers=dict(request.headers))
            response = connection.getresponse()
            body = response.read()
            headers = {name.lower(): value for name, value in response.getheaders()}
            return HttpResponse(response.status, headers, body)
        except (OSError, http.client.HTTPException) as exc:
            raise TransportError(f"local API request failed: {type(exc).__name__}") from exc
        finally:
            connection.close()


class KeyStore:
    """Local API keys, partitioned by server id and kept in memory only.

    ``Allow`` returns a single-use key that is consumed by the first write that
    validates it; ``Always Allow`` returns a reusable key. A denial is recorded
    so the client never re-prompts within the same run.
    """

    def __init__(self) -> None:
        self._remembered: dict[str, str] = {}
        self._single_use: dict[str, list[str]] = {}
        self._denied: set[str] = set()

    def remember(self, server_id: str, key: str) -> None:
        self._remembered[server_id] = key

    def add_single_use(self, server_id: str, key: str) -> None:
        self._single_use.setdefault(server_id, []).append(key)

    def current(self, server_id: str) -> tuple[str, bool] | None:
        """Return ``(key, reusable)`` for the newest usable key, or ``None``."""
        remembered = self._remembered.get(server_id)
        if remembered:
            return remembered, True
        pending = self._single_use.get(server_id)
        if pending:
            return pending[-1], False
        return None

    def consume(self, server_id: str, key: str) -> None:
        pending = self._single_use.get(server_id)
        if pending and key in pending:
            pending.remove(key)
            if not pending:
                del self._single_use[server_id]

    def mark_denied(self, server_id: str) -> None:
        self._denied.add(server_id)
        self.clear(server_id)

    def is_denied(self, server_id: str) -> bool:
        return server_id in self._denied

    def clear(self, server_id: str) -> None:
        self._remembered.pop(server_id, None)
        self._single_use.pop(server_id, None)

    def counts(self) -> dict:
        return {"remembered": len(self._remembered), "singleUse": sum(len(v) for v in self._single_use.values()),
                "denied": len(self._denied)}

    def __repr__(self) -> str:  # never expose key material
        counts = self.counts()
        return (f"KeyStore(remembered={counts['remembered']}, singleUse={counts['singleUse']}, "
                f"denied={counts['denied']})")


@dataclass(frozen=True)
class ServerIdentity:
    server_id: str
    api_version: str | None
    schema_version: str | None
    status: int

    def to_dict(self) -> dict:
        return {"serverId": self.server_id, "apiVersion": self.api_version,
                "schemaVersion": self.schema_version, "status": self.status}


@dataclass(frozen=True)
class Authorization:
    """Result of a grant. The key itself is deliberately not part of this value."""

    server_id: str
    remember: bool
    status: int


def classify(status: int, *, body: object | None = None, headers: Mapping[str, str] | None = None,
             stage: str | None = None) -> ZoteroFailure | None:
    """Map an HTTP status to the contract error vocabulary. ``None`` means success."""
    headers = headers or {}
    if status in SUCCESS_STATUSES:
        return None
    if status == 400:
        return ZoteroFailure("CONTRACT_MISMATCH", "Local API rejected the request body", stage=stage,
                             status=status, classification="bad_request", retryable=False)
    if status == 401:
        return ZoteroFailure("AUTH_REQUIRED", "Local API write key is missing or unrecognized", stage=stage,
                             status=status, classification="unauthorized", retryable=True)
    if status == 403:
        denied = isinstance(body, dict) and body.get("denied") is True
        if denied:
            return ZoteroFailure("AUTH_DENIED", "The user denied the local API write authorization", stage=stage,
                                 status=status, classification="authorization_denied", retryable=False)
        return ZoteroFailure("AUTH_REQUIRED", "Local API refused the request; the local API toggle or key scope "
                             "must be confirmed by the user", stage=stage, status=status,
                             classification="forbidden", retryable=True)
    if status == 404:
        return ZoteroFailure("CONTRACT_MISMATCH", "Local API object does not exist", stage=stage, status=status,
                             classification="not_found", retryable=False)
    if status == 409:
        return ZoteroFailure("WRITE_LOCKED", "The target library is locked", stage=stage, status=status,
                             classification="library_locked", retryable=True)
    if status == 412:
        return ZoteroFailure("WRITE_CONFLICT", "Local version precondition failed", stage=stage, status=status,
                             classification="version_conflict", retryable=True)
    if status == 428:
        return ZoteroFailure("CONTRACT_MISMATCH", "A required precondition header was not sent", stage=stage,
                             status=status, classification="precondition_required", retryable=False)
    if status == 429:
        retry_after = headers.get(RETRY_AFTER_HEADER)
        try:
            delay = float(retry_after) if retry_after is not None else None
        except (TypeError, ValueError):
            delay = None
        return ZoteroFailure("AUTH_REQUIRED", "Local API refused another authorization prompt", stage=stage,
                             status=status, classification="rate_limited", retryable=True,
                             detail=f"retry-after={delay}" if delay is not None else None, retry_after=delay)
    if 300 <= status < 400:
        return ZoteroFailure("INTERNAL_ERROR", "Unexpected redirect from the local API; it is never followed",
                             stage=stage, status=status, classification="unexpected_redirect", retryable=False)
    if status >= 500:
        return ZoteroFailure("INTERNAL_ERROR", "Local API reported a server error", stage=stage, status=status,
                             classification="server_error", retryable=True)
    return ZoteroFailure("INTERNAL_ERROR", "Unclassified local API status", stage=stage, status=status,
                         classification="unclassified", retryable=False)


def parse_multi_result(payload: object) -> dict[int, tuple[str, object]]:
    """Normalize a multi-object write response into ``index -> (outcome, value)``."""
    if not isinstance(payload, dict):
        raise ZoteroFailure("INTERNAL_ERROR", "Write response is not a JSON object", classification="bad_response")
    results: dict[int, tuple[str, object]] = {}
    for name in ("successful", "success"):
        section = payload.get(name)
        if isinstance(section, dict):
            for index, value in section.items():
                try:
                    results[int(index)] = ("successful", value)
                except (TypeError, ValueError):
                    raise ZoteroFailure("INTERNAL_ERROR", "Write response index is not numeric",
                                        classification="bad_response") from None
    for name in ("unchanged", "failed"):
        section = payload.get(name)
        if isinstance(section, dict):
            for index, value in section.items():
                try:
                    position = int(index)
                except (TypeError, ValueError):
                    raise ZoteroFailure("INTERNAL_ERROR", "Write response index is not numeric",
                                        classification="bad_response") from None
                results.setdefault(position, (name, value))
    return results


class LocalApiClient:
    """Minimal, auditable client for the Zotero 10 local API."""

    def __init__(self, transport, *, base_url: str = DEFAULT_BASE_URL, key_store: KeyStore | None = None,
                 app_name: str = APP_NAME, library_id: int = 0):
        self.transport = transport
        self.base_url = base_url.rstrip("/")
        self.keys = key_store or KeyStore()
        self.app_name = app_name
        self.library_id = library_id
        self.identity: ServerIdentity | None = None
        self.steps: list[dict] = []
        self.write_token = secrets.token_hex(16)

    # ---- plumbing -------------------------------------------------------
    def _url(self, path: str) -> str:
        return f"{self.base_url}{path}"

    def _prefix(self) -> str:
        return f"/api/users/{self.library_id}"

    def _record(self, step: str, method: str, url: str, status: int | None, code: str | None = None) -> None:
        self.steps.append({"step": step, "method": method, "path": redact_path(urlsplit(url).path or url),
                           "status": status, "code": code})

    def _send(self, step: str, method: str, path: str, *, headers: Mapping[str, str] | None = None,
              body: bytes | None = None, authorization: bool = False) -> HttpResponse:
        url = self._url(path)
        request = HttpRequest(method, url, dict(headers or {}), body)
        sender = getattr(self.transport, "send_authorization", None) if authorization else None
        try:
            response = (sender or self.transport.send)(request)
        except TransportError as exc:
            self._record(step, method, url, None, "AUTH_REQUIRED" if authorization else "ZOTERO_OFFLINE")
            if authorization:
                raise ZoteroFailure(
                    "AUTH_REQUIRED",
                    "Timed out waiting for Zotero write authorization; no further prompt was attempted",
                    stage=step,
                    classification="authorization_timeout",
                    retryable=False,
                ) from exc
            raise ZoteroFailure("ZOTERO_OFFLINE", str(exc), stage=step, classification="unreachable",
                                retryable=True) from exc
        self._record(step, method, url, response.status)
        return response

    def _read_headers(self) -> dict[str, str]:
        if self.identity is None:
            return {}
        return {SERVER_ID_HEADER: self.identity.server_id}

    def _check_instance(self, response: HttpResponse, stage: str) -> None:
        observed = response.header(SERVER_ID_HEADER)
        if observed and self.identity and observed != self.identity.server_id:
            raise ZoteroFailure("SERVER_CHANGED", "The local API answered from a different Zotero instance",
                                stage=stage, status=response.status, classification="server_id_changed",
                                retryable=True)

    # ---- health and identity -------------------------------------------
    def probe(self) -> ServerIdentity:
        """``GET /api/``; reads API version and the instance ``Zotero-Server-ID``."""
        response = self._send("probe", "GET", "/api/")
        failure = classify(response.status, body=response.json(), headers=response.headers, stage="probe")
        if failure is not None:
            self.steps[-1]["code"] = failure.code
            raise failure
        server_id = response.header(SERVER_ID_HEADER)
        if not server_id:
            failure = ZoteroFailure("CONTRACT_MISMATCH", "Zotero-Server-ID header is missing; this is not a "
                                  "supported Zotero 10 local API", stage="probe", status=response.status,
                                  classification="missing_server_id", retryable=False)
            self.steps[-1]["code"] = failure.code
            raise failure
        previous = self.identity.server_id if self.identity else None
        if previous and previous != server_id:
            # Cached keys and versions belong to the old instance only.
            self.keys.clear(previous)
        self.identity = ServerIdentity(server_id, response.header(API_VERSION_HEADER),
                                       response.header(SCHEMA_VERSION_HEADER), response.status)
        return self.identity

    def ensure_identity(self) -> ServerIdentity:
        return self.identity or self.probe()

    def auth_state(self) -> str:
        """Contract Snapshot.health.authState value."""
        if self.identity is None:
            return "unknown"
        if self.keys.is_denied(self.identity.server_id):
            return "denied"
        return "authorized" if self.keys.current(self.identity.server_id) else "required"

    # ---- authorization --------------------------------------------------
    def authorize(self, *, allow_prompt: bool) -> Authorization:
        """Request a local API write key. Refuses to prompt unless explicitly allowed."""
        identity = self.ensure_identity()
        if self.keys.is_denied(identity.server_id):
            raise ZoteroFailure("AUTH_DENIED", "Authorization was denied; a new explicit user action is required",
                                stage="authorize", classification="authorization_denied", retryable=False)
        if not allow_prompt:
            raise ZoteroFailure("AUTH_REQUIRED", "Write authorization is required and prompting is not permitted",
                                stage="authorize", classification="not_authorized", retryable=True)
        body = json.dumps({"appName": self.app_name}).encode("utf-8")
        response = self._send("authorize", "POST", "/api/local/authorize", headers={
            "content-type": "application/json", SERVER_ID_HEADER: identity.server_id}, body=body,
            authorization=True)
        payload = response.json()
        failure = classify(response.status, body=payload, headers=response.headers, stage="authorize")
        if failure is not None:
            self.steps[-1]["code"] = failure.code
            if failure.classification == "authorization_denied":
                self.keys.mark_denied(identity.server_id)
            raise failure
        if not isinstance(payload, dict) or not isinstance(payload.get("key"), str) or not payload["key"]:
            raise ZoteroFailure("INTERNAL_ERROR", "Authorization response has no key", stage="authorize",
                                status=response.status, classification="bad_response")
        remember = bool(payload.get("remember"))
        if remember:
            self.keys.remember(identity.server_id, payload["key"])
        else:
            self.keys.add_single_use(identity.server_id, payload["key"])
        return Authorization(identity.server_id, remember, response.status)

    def _write_headers(self, *, allow_prompt: bool, stage: str, content_type: str) -> tuple[dict[str, str], str, bool]:
        identity = self.ensure_identity()
        current = self.keys.current(identity.server_id)
        if current is None:
            if self.keys.is_denied(identity.server_id):
                raise ZoteroFailure("AUTH_DENIED", "Authorization was denied; a new explicit user action is required",
                                    stage=stage, classification="authorization_denied", retryable=False)
            self.authorize(allow_prompt=allow_prompt)
            current = self.keys.current(identity.server_id)
            if current is None:
                raise ZoteroFailure("AUTH_REQUIRED", "No local API key is available", stage=stage,
                                    classification="not_authorized", retryable=True)
        key, reusable = current
        return {SERVER_ID_HEADER: identity.server_id, API_KEY_HEADER: key, "content-type": content_type}, key, reusable

    def _write(self, step: str, method: str, path: str, *, body: bytes | None = None,
               content_type: str = "application/json", headers: Mapping[str, str] | None = None,
               allow_prompt: bool = False, expect: Sequence[int] = (200, 204)) -> HttpResponse:
        """Send an authorized write. A 401 on a consumed single-use key triggers one new grant."""
        reauthorized = False
        while True:
            auth_headers, key, reusable = self._write_headers(allow_prompt=allow_prompt, stage=step,
                                                              content_type=content_type)
            merged = {**auth_headers, **(headers or {})}
            response = self._send(step, method, path, headers=merged, body=body)
            if response.status not in NON_CONSUMING_STATUSES and not reusable:
                self.keys.consume(self.identity.server_id, key)
            self._check_instance(response, step)
            if response.status in expect:
                return response
            failure = classify(response.status, body=response.json(), headers=response.headers, stage=step)
            self.steps[-1]["code"] = failure.code
            if (failure.classification == "unauthorized" and allow_prompt and not reauthorized
                    and not self.keys.is_denied(self.identity.server_id)):
                # "Always be prepared to handle a 401 from a write request by authorizing again."
                self.authorize(allow_prompt=True)
                reauthorized = True
                continue
            raise failure

    # ---- reads ----------------------------------------------------------
    def library_version(self) -> int | None:
        response = self._send("library_version", "GET", f"{self._prefix()}/items?limit=1",
                              headers=self._read_headers())
        self._check_instance(response, "library_version")
        failure = classify(response.status, body=response.json(), headers=response.headers, stage="library_version")
        if failure is not None:
            self.steps[-1]["code"] = failure.code
            raise failure
        raw = response.header(LAST_MODIFIED_HEADER)
        try:
            return int(raw) if raw is not None else None
        except (TypeError, ValueError):
            return None

    def get_item(self, key: str) -> dict | None:
        response = self._send("get_item", "GET", f"{self._prefix()}/items/{quote(key)}",
                              headers=self._read_headers())
        self._check_instance(response, "get_item")
        if response.status == 404:
            return None
        failure = classify(response.status, body=response.json(), headers=response.headers, stage="get_item")
        if failure is not None:
            self.steps[-1]["code"] = failure.code
            raise failure
        payload = response.json()
        if not isinstance(payload, dict):
            raise ZoteroFailure("INTERNAL_ERROR", "Item response is not a JSON object", stage="get_item",
                                classification="bad_response")
        return payload

    def get_children(self, parent_key: str) -> list[dict]:
        response = self._send("get_children", "GET", f"{self._prefix()}/items/{quote(parent_key)}/children",
                              headers=self._read_headers())
        self._check_instance(response, "get_children")
        failure = classify(response.status, body=response.json(), headers=response.headers, stage="get_children")
        if failure is not None:
            self.steps[-1]["code"] = failure.code
            raise failure
        payload = response.json()
        return [entry for entry in payload if isinstance(entry, dict)] if isinstance(payload, list) else []

    def search_top_level(self, query: str, *, limit: int = 25) -> list[dict]:
        path = f"{self._prefix()}/items?{urlencode({'q': query, 'limit': limit})}"
        response = self._send("search", "GET", path, headers=self._read_headers())
        self._check_instance(response, "search")
        failure = classify(response.status, body=response.json(), headers=response.headers, stage="search")
        if failure is not None:
            self.steps[-1]["code"] = failure.code
            raise failure
        payload = response.json()
        if not isinstance(payload, list):
            return []
        return [entry for entry in payload
                if isinstance(entry, dict) and not (entry.get("data") or {}).get("parentItem")]

    # ---- writes ---------------------------------------------------------
    def create_objects(self, objects: Sequence[dict], *, precondition_version: int | None = None,
                       allow_prompt: bool = False, stage: str = "create") -> dict[int, tuple[str, object]]:
        """``POST`` an ordered array of objects; children must follow their parent."""
        if not objects:
            raise ValueError("create_objects requires at least one object")
        headers: dict[str, str] = {}
        if precondition_version is not None:
            headers["if-unmodified-since-version"] = str(precondition_version)
        else:
            headers[WRITE_TOKEN_HEADER] = self.write_token
        body = json.dumps(list(objects), ensure_ascii=False).encode("utf-8")
        response = self._write(stage, "POST", f"{self._prefix()}/items", body=body, headers=headers,
                               allow_prompt=allow_prompt, expect=(200,))
        return parse_multi_result(response.json())

    def update_item(self, key: str, version: int, changes: Mapping[str, object], *, allow_prompt: bool = False,
                    stage: str = "update") -> None:
        """Object-level CAS update; ``412`` means the object changed since it was read."""
        body = json.dumps(dict(changes), ensure_ascii=False).encode("utf-8")
        self._write(stage, "PATCH", f"{self._prefix()}/items/{quote(key)}", body=body,
                    headers={"if-unmodified-since-version": str(version)}, allow_prompt=allow_prompt,
                    expect=(204,))

    # ---- file upload ----------------------------------------------------
    def upload_authorize(self, key: str, *, md5: str, filename: str, filesize: int, mtime_ms: int,
                         conditional: Mapping[str, str], allow_prompt: bool = False) -> dict:
        body = urlencode({"md5": md5, "filename": filename, "filesize": filesize, "mtime": mtime_ms}).encode("ascii")
        response = self._write("upload:authorize", "POST", f"{self._prefix()}/items/{quote(key)}/file", body=body,
                               content_type="application/x-www-form-urlencoded", headers=conditional,
                               allow_prompt=allow_prompt, expect=(200,))
        payload = response.json()
        if not isinstance(payload, dict):
            raise ZoteroFailure("INTERNAL_ERROR", "Upload authorization response is not a JSON object",
                                stage="upload:authorize", classification="bad_response")
        return payload

    def upload_bytes(self, url: str, data: bytes, *, content_type: str, prefix: str = "", suffix: str = "") -> int:
        """Phase 2. Authorized by the short-lived upload key only: no API key, no Server-ID."""
        parts = urlsplit(url)
        base = urlsplit(self.base_url)
        path = parts.path or ""
        if (parts.scheme != base.scheme or (parts.hostname or "").lower() != (base.hostname or "").lower()
                or (parts.port or 80) != (base.port or 80) or not path.startswith(UPLOAD_PATH_PREFIX)):
            raise ZoteroFailure("UPLOAD_INTERRUPTED", "Upload URL is not a same-origin local upload endpoint",
                                stage="upload:bytes", classification="foreign_upload_url", retryable=False)
        payload = (prefix.encode("utf-8") if prefix else b"") + data + (suffix.encode("utf-8") if suffix else b"")
        try:
            response = self.transport.send(HttpRequest("POST", url, {"content-type": content_type}, payload))
        except TransportError as exc:
            self._record("upload:bytes", "POST", url, None, "UPLOAD_INTERRUPTED")
            raise ZoteroFailure("UPLOAD_INTERRUPTED", str(exc), stage="upload:bytes",
                                classification="upload_unreachable", retryable=True) from exc
        self._record("upload:bytes", "POST", url, response.status)
        if response.status == 201:
            return response.status
        self.steps[-1]["code"] = "UPLOAD_INTERRUPTED"
        raise ZoteroFailure("UPLOAD_INTERRUPTED", "Upload byte transfer was rejected", stage="upload:bytes",
                            status=response.status, classification="upload_rejected", retryable=True)

    def upload_register(self, key: str, upload_key: str, *, conditional: Mapping[str, str],
                        allow_prompt: bool = False) -> int:
        body = urlencode({"upload": upload_key}).encode("ascii")
        response = self._write("upload:register", "POST", f"{self._prefix()}/items/{quote(key)}/file", body=body,
                               content_type="application/x-www-form-urlencoded", headers=conditional,
                               allow_prompt=allow_prompt, expect=(204,))
        return response.status

    def attachment_file_url(self, key: str) -> str | None:
        """``GET <item>/file``; returns a ``file://`` location only, never an http redirect target."""
        response = self._send("attachment_file", "GET", f"{self._prefix()}/items/{quote(key)}/file",
                              headers=self._read_headers())
        self._check_instance(response, "attachment_file")
        if response.status == 404:
            return None
        if response.status in (301, 302, 303, 307, 308):
            location = response.header("location") or ""
            return location if location.lower().startswith("file://") else None
        failure = classify(response.status, body=response.json(), headers=response.headers, stage="attachment_file")
        if failure is not None:
            self.steps[-1]["code"] = failure.code
            raise failure
        return None


# ---------------------------------------------------------------------------
# Verified artifacts and write intent
# ---------------------------------------------------------------------------

def controlled_relative(value: str) -> bool:
    if not value or "\\" in value or value.startswith("/") or ":" in value:
        return False
    parts = value.split("/")
    return all(part and part not in (".", "..") for part in parts)


@dataclass(frozen=True)
class VerifiedFile:
    role: str
    path_ref: str
    path: Path
    filename: str
    bytes: int
    sha256: str
    md5: str
    mtime_ms: int
    pages: int | None = None

    def to_dict(self) -> dict:
        return {"role": self.role, "pathRef": self.path_ref, "filename": self.filename, "bytes": self.bytes,
                "sha256": self.sha256, "md5": self.md5, "mtimeMs": self.mtime_ms, "pages": self.pages}


def verify_artifact(root: Path, path_ref: str, role: str, *, expect_pdf: bool | None = None,
                    page_counter: Callable[[bytes], int] | None = None) -> VerifiedFile:
    """Resolve a controlled relative path inside the artifact root and hash the real bytes."""
    if not controlled_relative(path_ref):
        raise ZoteroFailure("CONTRACT_MISMATCH", f"{role} pathRef is not a controlled relative path",
                            stage="verify_artifact", classification="uncontrolled_path")
    base = root.resolve()
    resolved = (base / path_ref).resolve()
    if resolved != base and base not in resolved.parents:
        raise ZoteroFailure("CONTRACT_MISMATCH", f"{role} resolves outside the artifact root",
                            stage="verify_artifact", classification="path_escape")
    if not resolved.is_file():
        raise ZoteroFailure("CONTRACT_MISMATCH", f"{role} file is missing", stage="verify_artifact",
                            classification="missing_file")
    data = resolved.read_bytes()
    is_pdf = data.startswith(b"%PDF-")
    if expect_pdf is True and not is_pdf:
        raise ZoteroFailure("CONTRACT_MISMATCH", f"{role} is not a PDF", stage="verify_artifact",
                            classification="not_a_pdf")
    if expect_pdf is False and is_pdf:
        raise ZoteroFailure("CONTRACT_MISMATCH", f"{role} unexpectedly looks like a PDF", stage="verify_artifact",
                            classification="unexpected_pdf")
    stat = resolved.stat()
    pages = None
    if is_pdf and page_counter is not None:
        try:
            pages = int(page_counter(data))
        except Exception as exc:  # the counter is an optional external helper
            raise ZoteroFailure("INTERNAL_ERROR", f"{role} page count failed", stage="verify_artifact",
                                classification="page_count_failed", detail=type(exc).__name__) from exc
    return VerifiedFile(role, path_ref, resolved, resolved.name, len(data), hashlib.sha256(data).hexdigest(),
                        hashlib.md5(data, usedforsecurity=False).hexdigest(), stat.st_mtime_ns // 1_000_000, pages)


def read_file_url(url: str) -> bytes:
    """Read a ``file://`` URL returned by the local API. Any other scheme is refused."""
    if not url.lower().startswith("file://"):
        raise ZoteroFailure("CONTRACT_MISMATCH", "Only file:// storage locations may be read back",
                            stage="readback", classification="non_file_location")
    from urllib.request import url2pathname

    path = Path(url2pathname(urlsplit(url).path))
    if not path.is_file():
        raise ZoteroFailure("INTERNAL_ERROR", "Attachment storage file is missing", stage="readback",
                            classification="storage_missing")
    return path.read_bytes()


@dataclass
class AttachmentSpec:
    role: str
    path_ref: str
    title: str | None = None
    expected_pages: int | None = None

    def to_dict(self) -> dict:
        return {"role": self.role, "pathRef": self.path_ref, "title": self.title,
                "expectedPages": self.expected_pages}


@dataclass
class ResultPackage:
    """A verified result package handed to the LibraryWriter by the pipeline."""

    job_id: str
    canonical_id: str
    title: str
    artifact_root: Path
    creators: tuple[dict, ...] = ()
    item_type: str = "journalArticle"
    doi: str | None = None
    arxiv_id: str | None = None
    venue: str | None = None
    date: str | None = None
    collections: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    note_path_ref: str | None = None
    attachments: tuple[AttachmentSpec, ...] = ()

    def to_dict(self) -> dict:
        return {"jobId": self.job_id, "canonicalId": self.canonical_id, "title": self.title,
                "itemType": self.item_type, "doi": self.doi, "arxivId": self.arxiv_id,
                "collections": list(self.collections), "tags": list(self.tags),
                "notePathRef": self.note_path_ref,
                "attachments": [spec.to_dict() for spec in self.attachments]}


@dataclass(frozen=True)
class ExpectedTarget:
    server_id: str
    library_id: int = 0
    collection_keys: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {"serverId": self.server_id, "libraryId": self.library_id,
                "collectionKeys": list(self.collection_keys)}


class IntentStore:
    """Durable write intent. Persisted before any write request is issued.

    The file records keys, roles and content hashes only; no credential, upload
    key or authorization response body is ever written.
    """

    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict | None:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (ValueError, UnicodeDecodeError) as exc:
            raise ZoteroFailure("CONTRACT_MISMATCH", "Write intent file is not valid JSON", stage="intent",
                                classification="bad_intent") from exc
        return payload if isinstance(payload, dict) else None

    def save(self, intent: Mapping[str, object]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        encoded = (json.dumps(dict(intent), ensure_ascii=True, indent=2, sort_keys=True) + "\n").encode("utf-8")
        with tempfile.NamedTemporaryFile(dir=self.path.parent, prefix=f".{self.path.name}.", suffix=".tmp",
                                         delete=False) as handle:
            temp = Path(handle.name)
            try:
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
                handle.close()
                os.replace(temp, self.path)
            finally:
                temp.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# LibraryWriter
# ---------------------------------------------------------------------------

@dataclass
class AttachmentReceipt:
    role: str
    attachment_key: str
    attachment_id: int | None
    parent_key: str
    sha256: str
    md5: str
    bytes: int
    pages: int | None
    action: str  # created | reused | replaced
    upload: str  # uploaded | exists | skipped

    def to_dict(self) -> dict:
        return {"role": self.role, "attachmentKey": self.attachment_key, "attachmentId": self.attachment_id,
                "parentItem": self.parent_key, "sha256": self.sha256, "md5": self.md5, "bytes": self.bytes,
                "pages": self.pages, "action": self.action, "upload": self.upload}


@dataclass
class WriteOutcome:
    status: str  # ready | pending_write | needs_input | failed
    stage: str
    attempts: int
    target: dict
    observed: dict
    parent: dict | None = None
    note_key: str | None = None
    attachments: list[dict] = field(default_factory=list)
    error: dict | None = None
    pending_write_reason: str | None = None
    steps: list[dict] = field(default_factory=list)
    intent: dict | None = None
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"status": self.status, "stage": self.stage, "attempts": self.attempts, "target": self.target,
                "observed": self.observed, "parent": self.parent, "noteKey": self.note_key,
                "attachments": self.attachments, "error": self.error,
                "pendingWriteReason": self.pending_write_reason, "steps": self.steps, "intent": self.intent,
                "notes": self.notes}


@dataclass
class ObservedWriteState:
    target: dict
    observed: dict
    parent: dict | None
    note_key: str | None
    attachments: dict[str, dict]
    missing: list[str]
    complete: bool
    steps: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"target": self.target, "observed": self.observed, "parent": self.parent, "noteKey": self.note_key,
                "attachments": self.attachments, "missing": self.missing, "complete": self.complete,
                "steps": self.steps}


def library_ref(item: Mapping[str, object], *, server_id: str, library_id: int) -> dict:
    """Contract v0.1 LibraryItemRef for a local API item JSON."""
    data = item.get("data") if isinstance(item.get("data"), dict) else {}
    key = data.get("key") or item.get("key")
    version = data.get("version", item.get("version"))
    numeric = item.get("id", data.get("id"))
    return {
        "serverId": server_id,
        "libraryId": library_id,
        "itemId": int(numeric) if isinstance(numeric, int) else None,
        "itemKey": key if isinstance(key, str) and KEY_PATTERN.match(key) else None,
        "itemType": data.get("itemType") if isinstance(data.get("itemType"), str) else None,
        "title": data.get("title") if isinstance(data.get("title"), str) else None,
        "version": int(version) if isinstance(version, int) else None,
        "exists": True,
        "deleted": bool(data.get("deleted")),
    }


def normalize_title(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


class LibraryWriter:
    """Ordered, auditable commit of one verified result package into a local library."""

    def __init__(self, client: LocalApiClient, intent_store: IntentStore, *, allow_authorization_prompt: bool = False,
                 max_attempts: int = 3, backoff: Sequence[float] = (0.5, 1.0, 2.0), sleep: Callable[[float], None] = time.sleep,
                 verify_storage_bytes: bool = True, storage_reader: Callable[[str], bytes] = read_file_url,
                 page_counter: Callable[[bytes], int] | None = None, correlation_id: str = "zotero-write"):
        self.client = client
        self.intent_store = intent_store
        self.allow_authorization_prompt = allow_authorization_prompt
        self.max_attempts = max(1, max_attempts)
        self.backoff = tuple(backoff)
        self.sleep = sleep
        self.verify_storage_bytes = verify_storage_bytes
        self.storage_reader = storage_reader
        self.page_counter = page_counter
        self.correlation_id = correlation_id
        self._target = ExpectedTarget(server_id="")
        self._current_canonical = ""

    # ---- intent ---------------------------------------------------------
    def _intent(self, job_id: str, package: ResultPackage, target: ExpectedTarget) -> dict:
        stored = self.intent_store.load() or {}
        roles = {spec.role: spec for spec in package.attachments}
        intent = {
            "jobId": job_id,
            "canonicalId": package.canonical_id,
            "serverId": target.server_id,
            "libraryId": target.library_id,
            "parentKey": derive_key("paperloop", package.canonical_id, "parent"),
            "noteKey": derive_key("paperloop", package.canonical_id, "note"),
            "attachmentKeys": {role: derive_key("paperloop", package.canonical_id, role) for role in roles},
            "attachmentSha256": {role: None for role in roles},
            "collections": list(package.collections or target.collection_keys),
            "tags": list(package.tags),
            "attempts": int(stored.get("attempts", 0)) if stored.get("jobId") == job_id else 0,
            "createdAt": stored.get("createdAt") if stored.get("jobId") == job_id else now_iso(),
            "updatedAt": now_iso(),
        }
        if stored.get("jobId") == job_id and stored.get("serverId") != target.server_id:
            # A different instance owns different keys; start from a clean intent.
            intent["createdAt"] = now_iso()
            intent["attempts"] = 0
        return intent

    def _persist(self, intent: dict) -> dict:
        self.intent_store.save(intent)
        return intent

    # ---- outcome helpers ------------------------------------------------
    def _observed(self, target: ExpectedTarget) -> dict:
        identity = self.client.identity
        return {"serverId": identity.server_id if identity else None,
                "apiVersion": identity.api_version if identity else None,
                "libraryId": target.library_id,
                "authState": self.client.auth_state()}

    def _outcome(self, status: str, stage: str, attempts: int, target: ExpectedTarget, *, parent: dict | None = None,
                 note_key: str | None = None, attachments: list[dict] | None = None, failure: ZoteroFailure | None = None,
                 intent: dict | None = None, notes: list[str] | None = None) -> WriteOutcome:
        return WriteOutcome(
            status=status, stage=stage, attempts=attempts, target=target.to_dict(), observed=self._observed(target),
            parent=parent, note_key=note_key, attachments=attachments or [],
            error=failure.error_info(self.correlation_id) if failure else None,
            pending_write_reason=failure.pending_reason if failure and status == "pending_write" else None,
            steps=list(self.client.steps), intent=intent, notes=notes or [])

    def _fail(self, failure: ZoteroFailure, attempts: int, target: ExpectedTarget, intent: dict | None,
              notes: list[str] | None = None) -> WriteOutcome:
        if failure.code == "PAPER_MISMATCH":
            status = "needs_input"
        else:
            status = "pending_write" if failure.code in PENDING_WRITE_CODES else "failed"
        return self._outcome(status, "writing", attempts, target, failure=failure, intent=intent, notes=notes)

    # ---- retry wrapper --------------------------------------------------
    def _attempt(self, operation: Callable[[], object], *, stage: str) -> object:
        """Run one write step with bounded retry on lock, version conflict and single-use key loss."""
        attempt = 0
        while True:
            attempt += 1
            try:
                return operation()
            except ZoteroFailure as failure:
                if failure.classification == "version_conflict":
                    identity = self.client.probe()
                    if identity.server_id != self._target.server_id:
                        raise ZoteroFailure("SERVER_CHANGED", "The local API instance changed during the write",
                                            stage=stage, classification="server_id_changed", retryable=True) from failure
                if failure.code == "AUTH_REQUIRED" and failure.classification == "unauthorized" \
                        and self.allow_authorization_prompt and attempt < self.max_attempts:
                    self.client.authorize(allow_prompt=True)
                    continue
                if not failure.retryable or attempt >= self.max_attempts:
                    raise
                delay = self.backoff[min(attempt - 1, len(self.backoff) - 1)] if self.backoff else 0.0
                if failure.retry_after is not None:
                    delay = max(delay, failure.retry_after)
                self.sleep(delay)

    # ---- parent resolution ---------------------------------------------
    def _create(self, objects: Sequence[dict], stage: str) -> dict[int, tuple[str, object]]:
        """Read the library version and create in one retried step, so a 412 recomputes the precondition."""
        version = self.client.library_version()
        return self.client.create_objects(objects, precondition_version=version,
                                          allow_prompt=self.allow_authorization_prompt, stage=stage)

    def _update(self, key: str, changes: Mapping[str, object], stage: str) -> None:
        """Re-read the object version inside the retried step before patching it."""
        current = self.client.get_item(key)
        if current is None:
            raise ZoteroFailure("INTERNAL_ERROR", "Object disappeared before the update", stage=stage,
                                classification="readback_missing", retryable=True)
        version = int((current.get("data") or {}).get("version") or 0)
        self.client.update_item(key, version, changes, allow_prompt=self.allow_authorization_prompt, stage=stage)

    def _resolve_parent(self, package: ResultPackage, intent: dict) -> tuple[dict | None, list[dict]]:
        existing = self.client.get_item(intent["parentKey"])
        if existing is not None:
            return existing, []
        candidates: list[dict] = []
        queries = [value for value in (package.doi, package.arxiv_id, package.title) if value]
        for query in queries:
            for item in self.client.search_top_level(query):
                if item not in candidates:
                    candidates.append(item)
        matched = [item for item in candidates if self._matches(item, package)]
        if len(matched) == 1:
            return matched[0], matched
        if len(matched) > 1:
            raise ZoteroFailure("PAPER_MISMATCH", "Several library items match this paper; the user must choose",
                                stage="reconcile", classification="ambiguous_duplicate", retryable=False,
                                detail=f"candidates={len(matched)}")
        return None, []

    @staticmethod
    def _matches(item: Mapping[str, object], package: ResultPackage) -> bool:
        data = item.get("data") if isinstance(item.get("data"), dict) else {}
        if data.get("itemType") in ("attachment", "note"):
            return False
        doi = (data.get("DOI") or "").strip().lower()
        if package.doi and doi and doi == package.doi.strip().lower():
            return True
        if package.arxiv_id:
            base = package.arxiv_id.split("v")[0].lower()
            haystack = f"{data.get('extra') or ''} {data.get('url') or ''}".lower()
            if base and base in haystack:
                return True
        title = data.get("title")
        return bool(title) and normalize_title(str(title)) == normalize_title(package.title)

    def _parent_data(self, package: ResultPackage, intent: dict, existing: dict | None) -> dict:
        data = {
            "key": intent["parentKey"],
            "itemType": package.item_type,
            "title": package.title,
            "creators": list(package.creators),
            "collections": list(intent["collections"]),
            "tags": [{"tag": tag} for tag in intent["tags"]],
            "relations": {},
        }
        if package.doi:
            data["DOI"] = package.doi
        if package.venue:
            data["publicationTitle"] = package.venue
        if package.date:
            data["date"] = package.date
        if package.arxiv_id:
            data["extra"] = f"arXiv:{package.arxiv_id}"
        return data

    def _parent_changes(self, existing: Mapping[str, object], desired: Mapping[str, object],
                        intent: Mapping[str, object]) -> dict:
        """Only Worker-managed fields are merged; user content is never overwritten."""
        data = existing.get("data") if isinstance(existing.get("data"), dict) else {}
        changes: dict[str, object] = {}
        current_collections = [c for c in (data.get("collections") or []) if isinstance(c, str)]
        merged_collections = sorted(set(current_collections) | set(intent["collections"]))
        if merged_collections != sorted(current_collections):
            changes["collections"] = merged_collections
        current_tags = {tag.get("tag") for tag in (data.get("tags") or []) if isinstance(tag, dict)}
        merged_tags = sorted(current_tags | set(intent["tags"]))
        if merged_tags != sorted(current_tags):
            changes["tags"] = [{"tag": tag} for tag in merged_tags]
        if desired.get("DOI") and not (data.get("DOI") or "").strip():
            changes["DOI"] = desired["DOI"]
        if desired.get("extra") and "arxiv:" not in str(data.get("extra") or "").lower():
            changes["extra"] = desired["extra"]
        return changes

    # ---- note -----------------------------------------------------------
    def _note_data(self, package: ResultPackage, intent: dict) -> dict | None:
        if not package.note_path_ref:
            return None
        note = verify_artifact(package.artifact_root, package.note_path_ref, "reading_nav_note", expect_pdf=False)
        html = note.path.read_text(encoding="utf-8")
        return {"key": intent["noteKey"], "itemType": "note", "parentItem": intent["parentKey"], "note": html,
                "tags": [], "relations": {}}

    # ---- attachments ----------------------------------------------------
    def ensure_pdf_attachment(self, target: ExpectedTarget, parent_key: str, role: str,
                              verified_file: VerifiedFile, *, attachment_key: str | None = None,
                              canonical_id: str | None = None) -> AttachmentReceipt:
        """Create or reuse the role's attachment and push its bytes through the three-phase upload."""
        self._target = target
        if canonical_id is not None:
            self._current_canonical = canonical_id
        key = attachment_key or derive_key("paperloop", self._current_canonical, role)
        existing = self.client.get_item(key)
        current_md5: str | None = None
        action = "created"
        if existing is None:
            data = {"key": key, "itemType": "attachment", "linkMode": "imported_file", "parentItem": parent_key,
                    "title": verified_file.filename, "filename": verified_file.filename,
                    "contentType": "application/pdf", "note": "", "tags": [], "relations": {}}
            results = self._attempt(lambda: self._create([data], "attachment:create"),
                                    stage="attachment:create")
            outcome, value = results.get(0, ("failed", None))
            if outcome != "successful":
                raise self._object_failure("attachment:create", 0, value)
        else:
            action = "reused"
            current_md5 = self._current_file_md5(key)
            if current_md5 == verified_file.md5:
                receipt = self._receipt(role, key, parent_key, verified_file, action, "exists")
                self._verify_attachment(receipt, verified_file)
                return receipt
            action = "replaced"
        conditional = {"if-none-match": "*"} if current_md5 is None else {"if-match": current_md5}
        upload = self._upload(key, verified_file, conditional)
        receipt = self._receipt(role, key, parent_key, verified_file, action, upload)
        self._verify_attachment(receipt, verified_file)
        return receipt

    def _current_file_md5(self, key: str) -> str | None:
        """MD5 of the stored file, or ``None`` when the attachment has no file yet."""
        location = self.client.attachment_file_url(key)
        if location is None:
            return None
        if not self.verify_storage_bytes:
            raise ZoteroFailure("UPLOAD_INTERRUPTED", "An existing attachment file cannot be replaced without "
                                "storage read-back", stage="attachment:create",
                                classification="storage_readback_required", retryable=False)
        data = self.storage_reader(location)
        return hashlib.md5(data, usedforsecurity=False).hexdigest()

    def _upload(self, key: str, verified_file: VerifiedFile, conditional: Mapping[str, str]) -> str:
        """Phases 1-3 with recovery when the upload key expires or a transfer is interrupted."""
        attempt = 0
        while True:
            attempt += 1
            try:
                payload = self.client.upload_authorize(
                    key, md5=verified_file.md5, filename=verified_file.filename, filesize=verified_file.bytes,
                    mtime_ms=verified_file.mtime_ms, conditional=conditional,
                    allow_prompt=self.allow_authorization_prompt)
                if payload.get("exists") == 1 or payload.get("exists") is True:
                    return "exists"
                upload_key = payload.get("uploadKey")
                url = payload.get("url")
                if not isinstance(upload_key, str) or not isinstance(url, str):
                    raise ZoteroFailure("UPLOAD_INTERRUPTED", "Upload authorization has no uploadKey/url",
                                        stage="upload:authorize", classification="bad_response", retryable=True)
                self.client.upload_bytes(url, verified_file.path.read_bytes(),
                                         content_type=str(payload.get("contentType") or "application/pdf"),
                                         prefix=str(payload.get("prefix") or ""),
                                         suffix=str(payload.get("suffix") or ""))
                self.client.upload_register(key, upload_key, conditional=conditional,
                                            allow_prompt=self.allow_authorization_prompt)
                return "uploaded"
            except ZoteroFailure as failure:
                # Unknown result: the bytes may already be in place. Read the role back first.
                if failure.classification != "storage_readback_required":
                    try:
                        if self._current_file_md5(key) == verified_file.md5:
                            return "exists"
                    except ZoteroFailure:
                        pass
                recoverable = failure.code in ("UPLOAD_INTERRUPTED", "AUTH_REQUIRED", "WRITE_LOCKED",
                                               "WRITE_CONFLICT", "ZOTERO_OFFLINE", "INTERNAL_ERROR")
                if not recoverable or attempt >= self.max_attempts:
                    if failure.code == "AUTH_REQUIRED":
                        raise
                    raise ZoteroFailure("UPLOAD_INTERRUPTED", "File upload did not complete", stage="upload",
                                        status=failure.status, classification=failure.classification,
                                        retryable=True, detail=failure.message) from failure
                delay = self.backoff[min(attempt - 1, len(self.backoff) - 1)] if self.backoff else 0.0
                self.sleep(delay)

    def _receipt(self, role: str, key: str, parent_key: str, verified_file: VerifiedFile, action: str,
                 upload: str) -> AttachmentReceipt:
        item = self.client.get_item(key)
        if item is None:
            raise ZoteroFailure("INTERNAL_ERROR", "Attachment disappeared before read-back", stage="readback",
                                classification="readback_missing", retryable=True)
        ref = library_ref(item, server_id=self.client.identity.server_id, library_id=self.client.library_id)
        return AttachmentReceipt(role, ref["itemKey"] or key, ref["itemId"], parent_key, verified_file.sha256,
                                 verified_file.md5, verified_file.bytes, verified_file.pages, action, upload)

    def _verify_attachment(self, receipt: AttachmentReceipt, verified_file: VerifiedFile) -> None:
        """Read the attachment back: parent, role key, content type and (optionally) stored bytes."""
        item = self.client.get_item(receipt.attachment_key)
        if item is None:
            raise ZoteroFailure("UPLOAD_INTERRUPTED", "Attachment read-back failed", stage="readback",
                                classification="readback_missing", retryable=True)
        data = item.get("data") if isinstance(item.get("data"), dict) else {}
        if data.get("parentItem") != receipt.parent_key:
            raise ZoteroFailure("PAPER_MISMATCH", "Attachment is not a child of the expected parent",
                                stage="readback", classification="wrong_parent", retryable=False)
        if data.get("itemType") != "attachment":
            raise ZoteroFailure("PAPER_MISMATCH", "Attachment key does not address an attachment item",
                                stage="readback", classification="wrong_item_type", retryable=False)
        if not self.verify_storage_bytes:
            return
        location = self.client.attachment_file_url(receipt.attachment_key)
        if location is None:
            raise ZoteroFailure("UPLOAD_INTERRUPTED", "Attachment has no stored file after upload", stage="readback",
                                classification="file_missing", retryable=True)
        stored = self.storage_reader(location)
        if hashlib.sha256(stored).hexdigest() != verified_file.sha256:
            raise ZoteroFailure("PAPER_MISMATCH", "Stored attachment bytes differ from the verified artifact",
                                stage="readback", classification="hash_mismatch", retryable=False)
        if self.page_counter is not None and verified_file.pages is not None:
            if int(self.page_counter(stored)) != verified_file.pages:
                raise ZoteroFailure("PAPER_MISMATCH", "Stored attachment page count differs from the artifact",
                                    stage="readback", classification="page_mismatch", retryable=False)

    @staticmethod
    def _object_failure(stage: str, index: int, value: object) -> ZoteroFailure:
        code = value.get("code") if isinstance(value, dict) else None
        message = value.get("message") if isinstance(value, dict) else None
        failure = classify(code, stage=stage) if isinstance(code, int) else None
        return failure or ZoteroFailure("INTERNAL_ERROR", "Object write failed", stage=stage,
                                        classification="object_failed", detail=str(message) if message else None)

    # ---- public API -----------------------------------------------------
    def flush_pending(self, job_id: str, package: ResultPackage, target: ExpectedTarget) -> WriteOutcome:
        """Commit one verified result package: parent, navigation note, then both PDFs."""
        if package.job_id != job_id:
            raise ValueError("ResultPackage.job_id must match job_id")
        self._target = target
        self._current_canonical = package.canonical_id
        self.client.steps = []
        intent = self._persist(self._intent(job_id, package, target))
        notes: list[str] = []
        attempts = 0
        try:
            identity = self.client.probe()
            if identity.server_id != target.server_id:
                raise ZoteroFailure("SERVER_CHANGED", "The running Zotero instance is not the expected one",
                                    stage="probe", classification="server_id_changed", retryable=True,
                                    detail=f"expected={target.server_id} observed={identity.server_id}")
            if self.client.library_id != target.library_id:
                raise ZoteroFailure("CONTRACT_MISMATCH", "Client library id does not match the target",
                                    stage="probe", classification="library_mismatch", retryable=False)
            parent_item, matched = self._attempt(lambda: self._resolve_parent(package, intent), stage="reconcile")
            if matched:
                notes.append(f"reconciled existing parent candidates={len(matched)}")
            if parent_item is not None:
                actual = (parent_item.get("data") or {}).get("key")
                if isinstance(actual, str) and actual != intent["parentKey"]:
                    # A deduplicated parent owns the write intent from now on.
                    intent["parentKey"] = actual
                    self._persist(intent)
                    notes.append("write intent adopted the reconciled parent key")
            parent_data = self._parent_data(package, intent, parent_item)
            note_data = self._note_data(package, intent)
            if parent_item is None:
                objects = [parent_data] + ([note_data] if note_data else [])
                results = self._attempt(lambda: self._create(objects, "parent:create"), stage="parent:create")
                outcome, value = results.get(0, ("failed", None))
                if outcome != "successful":
                    raise self._object_failure("parent:create", 0, value)
                parent_item = value if isinstance(value, dict) else self.client.get_item(intent["parentKey"])
                notes.append("parent+note committed in one ordered request")
            else:
                changes = self._parent_changes(parent_item, parent_data, intent)
                if changes:
                    self._attempt(lambda: self._update(intent["parentKey"], changes, "parent:update"),
                                  stage="parent:update")
                    parent_item = self.client.get_item(intent["parentKey"]) or parent_item
                    notes.append("merged Worker-managed parent fields")
            if parent_item is None:
                raise ZoteroFailure("INTERNAL_ERROR", "Parent item is missing after the write", stage="readback",
                                    classification="readback_missing", retryable=True)
            note_key = self._ensure_note(package, intent, parent_item, note_data, notes)
            receipts: list[dict] = []
            for spec in package.attachments:
                verified = verify_artifact(package.artifact_root, spec.path_ref, spec.role, expect_pdf=True,
                                           page_counter=self.page_counter)
                if spec.expected_pages is not None and verified.pages is not None \
                        and verified.pages != spec.expected_pages:
                    raise ZoteroFailure("PAPER_MISMATCH", f"{spec.role} page count differs from the manifest",
                                        stage="verify_artifact", classification="page_mismatch", retryable=False)
                intent["attachmentSha256"][spec.role] = verified.sha256
                self._persist(intent)
                receipt = self.ensure_pdf_attachment(target, intent["parentKey"], spec.role, verified,
                                                     attachment_key=intent["attachmentKeys"].get(spec.role),
                                                     canonical_id=package.canonical_id)
                receipts.append(receipt.to_dict())
            intent["attempts"] = int(intent.get("attempts", 0)) + 1
            intent["updatedAt"] = now_iso()
            self._persist(intent)
            parent_ref = library_ref(parent_item, server_id=identity.server_id, library_id=target.library_id)
            self._verify_parent(parent_item, intent)
            return self._outcome("ready", "ready", intent["attempts"], target, parent=parent_ref, note_key=note_key,
                                 attachments=receipts, intent=intent, notes=notes)
        except ZoteroFailure as failure:
            attempts = int(intent.get("attempts", 0)) + 1
            intent["attempts"] = attempts
            intent["updatedAt"] = now_iso()
            try:
                self._persist(intent)
            except OSError:
                notes.append("intent could not be persisted after the failure")
            return self._fail(failure, attempts, target, intent, notes)

    def _ensure_note(self, package: ResultPackage, intent: dict, parent_item: dict, note_data: dict | None,
                     notes: list[str]) -> str | None:
        if note_data is None:
            return None
        children = self.client.get_children(intent["parentKey"])
        for child in children:
            data = child.get("data") if isinstance(child.get("data"), dict) else {}
            if data.get("key") == intent["noteKey"]:
                notes.append("navigation note already present")
                return intent["noteKey"]
        version = self.client.library_version()
        results = self._attempt(lambda: self._create([note_data], "note:create"), stage="note:create")
        outcome, value = results.get(0, ("failed", None))
        if outcome != "successful":
            raise self._object_failure("note:create", 0, value)
        notes.append("navigation note committed as an ordered follow-up request")
        return intent["noteKey"]

    def _verify_parent(self, parent_item: dict, intent: dict) -> None:
        data = parent_item.get("data") if isinstance(parent_item.get("data"), dict) else {}
        if data.get("key") != intent["parentKey"]:
            raise ZoteroFailure("INTERNAL_ERROR", "Parent read-back returned a different key", stage="readback",
                                classification="readback_mismatch", retryable=True)
        missing = set(intent["collections"]) - set(data.get("collections") or [])
        if missing:
            raise ZoteroFailure("WRITE_CONFLICT", "Parent is not in every target collection", stage="readback",
                                classification="collection_missing", retryable=True)

    def reconcile(self, target: ExpectedTarget, canonical_paper_id: str, known_roles: Iterable[str] = ()) -> ObservedWriteState:
        """Read-only reconciliation of what the library actually holds for a canonical paper."""
        self._target = target
        self._current_canonical = canonical_paper_id
        self.client.steps = []
        missing: list[str] = []
        attachments: dict[str, dict] = {}
        parent_ref = None
        note_key = None
        stored = self.intent_store.load() or {}
        known = stored if stored.get("canonicalId") == canonical_paper_id else {}
        parent_key = known.get("parentKey") or derive_key("paperloop", canonical_paper_id, "parent")
        expected_note = known.get("noteKey") or derive_key("paperloop", canonical_paper_id, "note")
        known_keys = known.get("attachmentKeys") or {}
        try:
            identity = self.client.probe()
            if identity.server_id != target.server_id:
                raise ZoteroFailure("SERVER_CHANGED", "The running Zotero instance is not the expected one",
                                    stage="probe", classification="server_id_changed", retryable=True)
            parent_item = self.client.get_item(parent_key)
            if parent_item is None:
                missing.append("parent")
            else:
                parent_ref = library_ref(parent_item, server_id=identity.server_id, library_id=target.library_id)
                children = self.client.get_children(parent_key)
                note_key = None
                for child in children:
                    data = child.get("data") if isinstance(child.get("data"), dict) else {}
                    if data.get("key") == expected_note and data.get("itemType") == "note":
                        note_key = data.get("key")
                        break
                if note_key is None:
                    missing.append("reading_nav_note")
                for role in known_roles:
                    key = known_keys.get(role) or derive_key("paperloop", canonical_paper_id, role)
                    child = next((c for c in children
                                  if isinstance(c.get("data"), dict) and c["data"].get("key") == key), None)
                    if child is None:
                        missing.append(role)
                        continue
                    ref = library_ref(child, server_id=identity.server_id, library_id=target.library_id)
                    ref["md5"] = self._current_file_md5(key)
                    attachments[role] = ref
            observed = self._observed(target)
            return ObservedWriteState(target.to_dict(), observed, parent_ref, note_key, attachments, missing,
                                      not missing, list(self.client.steps))
        except ZoteroFailure as failure:
            observed = self._observed(target)
            return ObservedWriteState(target.to_dict(), observed, parent_ref, note_key, attachments,
                                      missing + [failure.code], False, list(self.client.steps))
