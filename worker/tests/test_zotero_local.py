"""Isolated tests for the Zotero 10 local API client and LibraryWriter.

No test opens a socket or touches a real Zotero instance: every request goes
through :class:`FakeZotero`, an in-memory implementation of the documented
local API surface (Server-ID identity, runtime write keys, local version CAS,
three-phase upload). The only real files used are the synthetic PDFs prepared
by ``worker/validation/prepare_zotero_inputs.py``.
"""

import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from worker.paperloop_worker.zotero_local import (AttachmentSpec, ExpectedTarget, HttpRequest, HttpResponse,
                                                  IntentStore, KeyStore, LibraryWriter, LocalApiClient,
                                                  LoopbackTransport, ResultPackage, TransportError, ZoteroFailure,
                                                  classify, derive_key, parse_multi_result, redact_path,
                                                  verify_artifact)
from worker.paperloop_worker import zotero_smoke

INPUTS = Path(__file__).resolve().parents[1] / "validation" / "zotero" / "inputs-iiklsg_k"
SERVER_ID = "sPMHtLD6HHBd"
OTHER_SERVER_ID = "OTHERINSTANCE"
CANARY_KEY = "CANARYKEYCANARYKEYCANARYKEYCANA"
CANARY_UPLOAD = "UPLOADCANARYUPLOADCANARYUPLOAD"


def page_counter(data: bytes) -> int:
    from pypdf import PdfReader

    return len(PdfReader(io.BytesIO(data)).pages)


class FakeZotero:
    """In-memory Zotero 10 local API with injectable faults."""

    def __init__(self, *, authorize="allow", server_id=SERVER_ID):
        self.server_id = server_id
        self.api_version = "3"
        self.library_version = 10
        self.items: dict[str, dict] = {}
        self.files: dict[str, bytes] = {}
        self.uploads: dict[str, dict] = {}
        self.keys: dict[str, dict] = {}
        self.authorize = authorize  # allow | remember | deny | rate_limit
        self.requests: list[dict] = []
        self.prompts = 0
        self.lock_next = 0
        self.concurrent_write_once = False
        self.stale_object_once = False
        self.upload_bytes_failures = 0
        self.expire_uploads = False
        self.register_failures = 0
        self.disabled = False
        self.omit_server_id_header = False
        self.next_id = 4000

    # -- helpers ---------------------------------------------------------
    def _headers(self, extra=None):
        headers = {"content-type": "application/json", "zotero-api-version": self.api_version}
        if not self.omit_server_id_header:
            headers["zotero-server-id"] = self.server_id
        headers.update({name.lower(): value for name, value in (extra or {}).items()})
        return headers

    def _response(self, status, payload=None, headers=None):
        body = b"" if payload is None else json.dumps(payload).encode("utf-8")
        return HttpResponse(status, self._headers(headers), body)

    def _auth(self, headers):
        server_id = headers.get("zotero-server-id")
        if not server_id:
            return 428, {"error": "Zotero-Server-ID required"}
        if server_id != self.server_id:
            return 412, {"error": "wrong instance"}
        key = headers.get("zotero-api-key")
        if not key or key not in self.keys:
            return 401, {"error": "invalid key"}
        entry = self.keys[key]
        if entry["used"] and not entry["remember"]:
            return 401, {"error": "key already consumed"}
        return None, key

    def _consume(self, key, status):
        if key and status not in (401, 403, 428):
            self.keys[key]["used"] = True

    def _save(self, key, data):
        self.library_version += 1
        item = {"key": key, "version": self.library_version,
                "library": {"id": 0, "type": "user"},
                "data": {**data, "key": key, "version": self.library_version}}
        self.items[key] = item
        return item

    def children(self, parent_key):
        return [item for item in self.items.values() if item["data"].get("parentItem") == parent_key]

    # -- transport -------------------------------------------------------
    def send(self, request: HttpRequest) -> HttpResponse:
        from urllib.parse import parse_qs, urlsplit

        parts = urlsplit(request.url)
        path = parts.path
        headers = {name.lower(): value for name, value in request.headers.items()}
        key = None
        status, payload, extra = 200, None, {}
        body = request.body or b""

        if path == "/api/" and request.method == "GET":
            if self.disabled:
                status, payload = 403, {"error": "local API disabled"}
            else:
                payload = {"version": self.api_version}
        elif path == "/api/local/authorize" and request.method == "POST":
            if not headers.get("zotero-server-id"):
                status, payload = 428, {"error": "Zotero-Server-ID required"}
            elif headers["zotero-server-id"] != self.server_id:
                status, payload = 412, {"error": "wrong instance"}
            else:
                self.prompts += 1
                if self.authorize == "rate_limit":
                    status, payload, extra = 429, {"error": "too many prompts"}, {"retry-after": "30"}
                elif self.authorize == "deny":
                    status, payload = 403, {"denied": True}
                else:
                    issued = CANARY_KEY
                    self.keys[issued] = {"remember": self.authorize == "remember", "used": False}
                    payload = {"key": issued, "remember": self.authorize == "remember"}
                    # Granting a key is not itself a write and must not consume it.
        elif path.startswith("/api/local/uploads/"):
            upload_key = path.rsplit("/", 1)[-1]
            entry = self.uploads.get(upload_key)
            if entry is None or entry.get("expired"):
                status, payload = 403, {"error": "upload key expired"}
            elif self.upload_bytes_failures:
                self.upload_bytes_failures -= 1
                raise TransportError("simulated upload interruption")
            elif hashlib.md5(body, usedforsecurity=False).hexdigest() != entry["md5"]:
                status, payload = 400, {"error": "md5 mismatch"}
            else:
                entry["bytes"] = body
                status = 201
        elif path.endswith("/file") and path.startswith("/api/users/0/items/"):
            item_key = path.split("/")[5]
            if request.method == "GET":
                if item_key in self.files:
                    status, payload, extra = 302, None, {"location": f"file:///fake/storage/{item_key}"}
                else:
                    status, payload = 404, {"error": "no file"}
            else:
                auth, value = self._auth(headers)
                if auth is not None:
                    status, payload = auth, value
                else:
                    key = value
                    form = {name: values[0] for name, values in parse_qs(body.decode("ascii")).items()}
                    conditional = headers.get("if-none-match"), headers.get("if-match")
                    if "upload" in form:
                        entry = self.uploads.get(form["upload"])
                        if entry is None or entry.get("expired") or entry["bytes"] is None:
                            status, payload = 403, {"error": "upload key expired"}
                        elif conditional[0] == "*" and item_key in self.files:
                            status, payload = 412, {"error": "file already exists"}
                        else:
                            self.files[item_key] = entry["bytes"]
                            del self.uploads[form["upload"]]
                            self.library_version += 1
                            if item_key in self.items:
                                self.items[item_key]["data"]["version"] = self.library_version
                                self.items[item_key]["version"] = self.library_version
                            if self.register_failures:
                                # The move happened but the answer was lost: an unknown registration result.
                                self.register_failures -= 1
                                status, payload = 503, {"error": "registration result unknown"}
                            else:
                                status, extra = 204, {"last-modified-version": str(self.library_version)}
                    elif item_key not in self.items:
                        status, payload = 404, {"error": "no such item"}
                    elif conditional[0] == "*" and item_key in self.files:
                        status, payload = 412, {"error": "file already exists"}
                    elif conditional[1] and hashlib.md5(self.files.get(item_key, b""),
                                                        usedforsecurity=False).hexdigest() != conditional[1]:
                        status, payload = 412, {"error": "file changed"}
                    elif hashlib.md5(self.files.get(item_key, b""),
                                     usedforsecurity=False).hexdigest() == form.get("md5"):
                        payload = {"exists": 1}
                    else:
                        upload_key = CANARY_UPLOAD
                        self.uploads[upload_key] = {"item": item_key, "md5": form.get("md5"), "bytes": None,
                                                    "expired": self.expire_uploads}
                        payload = {"url": f"http://127.0.0.1:23119/api/local/uploads/{upload_key}",
                                   "contentType": "application/pdf", "prefix": "", "suffix": "",
                                   "uploadKey": upload_key}
        elif path == "/api/users/0/items":
            if request.method == "GET":
                query = parse_qs(parts.query)
                limit = int(query.get("limit", ["25"])[0])
                items = list(self.items.values())
                if "q" in query:
                    needle = query["q"][0].lower()
                    items = [item for item in items
                             if needle in json.dumps(item["data"]).lower()]
                payload = items[:limit]
                extra = {"last-modified-version": str(self.library_version)}
            else:
                auth, value = self._auth(headers)
                if auth is not None:
                    status, payload = auth, value
                else:
                    key = value
                    if self.lock_next:
                        self.lock_next -= 1
                        status, payload = 409, {"error": "library locked"}
                    else:
                        precondition = headers.get("if-unmodified-since-version")
                        if self.concurrent_write_once:
                            self.concurrent_write_once = False
                            self.library_version += 1
                            status, payload = 412, {"error": "library changed"}
                        elif precondition is not None and int(precondition) != self.library_version:
                            status, payload = 412, {"error": "library changed"}
                        else:
                            objects = json.loads(body.decode("utf-8"))
                            successful = {}
                            for index, obj in enumerate(objects):
                                item_key = obj.get("key") or f"GEN{self.next_id}"
                                self.next_id += 1
                                existing = self.items.get(item_key)
                                data = dict(existing["data"]) if existing else {}
                                data.update(obj)
                                saved = self._save(item_key, data)
                                successful[str(index)] = saved
                            payload = {"successful": successful, "unchanged": {}, "failed": {}}
                            extra = {"last-modified-version": str(self.library_version)}
        elif path.startswith("/api/users/0/items/") and path.endswith("/children"):
            parent_key = path.split("/")[5]
            auth, value = self._auth(headers) if request.method != "GET" else (None, None)
            if auth is not None:
                status, payload = auth, value
            else:
                payload = self.children(parent_key)
        elif path.startswith("/api/users/0/items/"):
            item_key = path.split("/")[5]
            if request.method == "GET":
                if item_key in self.items:
                    payload = self.items[item_key]
                else:
                    status, payload = 404, {"error": "not found"}
            elif request.method == "PATCH":
                auth, value = self._auth(headers)
                if auth is not None:
                    status, payload = auth, value
                elif item_key not in self.items:
                    status, payload = 404, {"error": "not found"}
                elif headers.get("if-unmodified-since-version") is None:
                    status, payload = 428, {"error": "If-Unmodified-Since-Version required"}
                else:
                    key = value
                    if self.stale_object_once:
                        self.stale_object_once = False
                        self.library_version += 1
                        self.items[item_key]["data"]["version"] = self.library_version
                        status, payload = 412, {"error": "object changed"}
                    elif int(headers["if-unmodified-since-version"]) != self.items[item_key]["data"]["version"]:
                        status, payload = 412, {"error": "object changed"}
                    else:
                        changes = json.loads(body.decode("utf-8"))
                        data = dict(self.items[item_key]["data"])
                        data.update(changes)
                        self._save(item_key, data)
                        status, extra = 204, {"last-modified-version": str(self.library_version)}
            else:
                status, payload = 405, {"error": "method not allowed"}
        else:
            status, payload = 404, {"error": "unknown endpoint"}

        self._consume(key, status)
        response = self._response(status, payload, extra)
        self.requests.append({"method": request.method, "path": path, "status": status})
        return response


def make_package(**overrides) -> ResultPackage:
    manifest = json.loads((INPUTS / "manifest.json").read_text(encoding="utf-8"))
    specs = tuple(AttachmentSpec(entry["role"], entry["pathRef"], entry["role"], entry["pages"])
                  for entry in manifest["artifacts"])
    options = {"job_id": "job-smoke", "canonical_id": "paperloop-smoke:test", "title": manifest["title"],
               "artifact_root": INPUTS, "creators": (), "collections": (), "tags": ("paperloop-smoke",),
               "note_path_ref": manifest["notePathRef"], "attachments": specs}
    options.update(overrides)
    return ResultPackage(**options)


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.fake = FakeZotero()
        self.client = LocalApiClient(self.fake, key_store=KeyStore())
        self.intent_path = self.root / "intent.json"
        self.target = ExpectedTarget(server_id=SERVER_ID, library_id=0)
        self.sleeps: list[float] = []
        self.writer = self.make_writer()

    def make_writer(self, **overrides):
        options = {"allow_authorization_prompt": True, "sleep": self.sleeps.append,
                   "storage_reader": lambda url: self.fake.files[url.rsplit("/", 1)[-1]],
                   "page_counter": page_counter, "backoff": (0.1, 0.2)}
        options.update(overrides)
        return LibraryWriter(self.client, IntentStore(self.intent_path), **options)

    def storage_md5(self, key):
        return hashlib.md5(self.fake.files[key], usedforsecurity=False).hexdigest()


class ClientTests(Base):
    def test_probe_reads_identity_and_api_version(self):
        identity = self.client.probe()
        self.assertEqual(identity.server_id, SERVER_ID)
        self.assertEqual(identity.api_version, "3")
        self.assertEqual(self.client.auth_state(), "required")
        self.assertEqual(self.client.steps[0]["path"], "/api/")

    def test_probe_without_server_id_header_is_rejected(self):
        self.fake.omit_server_id_header = True
        with self.assertRaises(ZoteroFailure) as caught:
            self.client.probe()
        self.assertEqual(caught.exception.code, "CONTRACT_MISMATCH")
        self.assertEqual(caught.exception.classification, "missing_server_id")

    def test_disabled_local_api_is_reported_not_retried(self):
        self.fake.disabled = True
        with self.assertRaises(ZoteroFailure) as caught:
            self.client.probe()
        self.assertEqual(caught.exception.code, "AUTH_REQUIRED")
        self.assertEqual(caught.exception.classification, "forbidden")
        self.assertEqual(len(self.fake.requests), 1)

    def test_denied_authorization_never_reprompts(self):
        self.fake.authorize = "deny"
        for _ in range(2):
            with self.assertRaises(ZoteroFailure) as caught:
                self.client.authorize(allow_prompt=True)
            self.assertEqual(caught.exception.code, "AUTH_DENIED")
            self.assertFalse(caught.exception.retryable)
        self.assertEqual(self.fake.prompts, 1)
        self.assertEqual(self.client.auth_state(), "denied")

    def test_prompt_is_refused_without_explicit_permission(self):
        with self.assertRaises(ZoteroFailure) as caught:
            self.client.authorize(allow_prompt=False)
        self.assertEqual(caught.exception.code, "AUTH_REQUIRED")
        self.assertEqual(self.fake.prompts, 0)

    def test_authorization_uses_separate_sender_and_is_not_retryable(self):
        class AuthorizationTimeout:
            def __init__(self, fake):
                self.fake = fake
                self.authorization_calls = 0

            def send(self, request):
                return self.fake.send(request)

            def send_authorization(self, request):
                self.authorization_calls += 1
                raise TransportError("timed out waiting for the user")

        transport = AuthorizationTimeout(self.fake)
        self.client.transport = transport
        with self.assertRaises(ZoteroFailure) as caught:
            self.client.authorize(allow_prompt=True)
        self.assertEqual(caught.exception.code, "AUTH_REQUIRED")
        self.assertEqual(caught.exception.classification, "authorization_timeout")
        self.assertFalse(caught.exception.retryable)
        self.assertEqual(transport.authorization_calls, 1)
        self.assertEqual(self.fake.prompts, 0)

    def test_loopback_transport_has_a_separate_authorization_deadline(self):
        transport = LoopbackTransport(timeout=3.0, authorization_timeout=300.0)
        self.assertEqual(transport.timeout, 3.0)
        self.assertEqual(transport.authorization_timeout, 300.0)
        inherited = LoopbackTransport(timeout=3.0)
        self.assertEqual(inherited.authorization_timeout, 3.0)

    def test_rate_limited_prompt_surfaces_retry_after(self):
        self.fake.authorize = "rate_limit"
        with self.assertRaises(ZoteroFailure) as caught:
            self.client.authorize(allow_prompt=True)
        self.assertEqual(caught.exception.classification, "rate_limited")
        self.assertEqual(caught.exception.retry_after, 30.0)

    def test_single_use_key_is_consumed_and_reauthorized_once(self):
        self.client.probe()
        self.client.create_objects([{"itemType": "journalArticle", "title": "one"}],
                                   precondition_version=self.client.library_version(), allow_prompt=True)
        self.assertEqual(self.fake.prompts, 1)
        self.assertEqual(self.client.auth_state(), "required")
        self.client.create_objects([{"itemType": "journalArticle", "title": "two"}],
                                   precondition_version=self.client.library_version(), allow_prompt=True)
        self.assertEqual(self.fake.prompts, 2)
        self.assertEqual(self.client.auth_state(), "required")

    def test_remembered_key_is_reused_without_new_prompt(self):
        self.fake.authorize = "remember"
        self.client.probe()
        for title in ("one", "two", "three"):
            self.client.create_objects([{"itemType": "journalArticle", "title": title}],
                                       precondition_version=self.client.library_version(), allow_prompt=True)
        self.assertEqual(self.fake.prompts, 1)
        self.assertEqual(self.client.auth_state(), "authorized")

    def test_write_without_server_id_header_is_a_construction_failure(self):
        class NoServerIdClient(LocalApiClient):
            def _write_headers(self, *, allow_prompt, stage, content_type):
                headers, key, reusable = super()._write_headers(allow_prompt=allow_prompt, stage=stage,
                                                                 content_type=content_type)
                headers.pop("zotero-server-id")
                return headers, key, reusable

        self.client.probe()
        broken = NoServerIdClient(self.fake, key_store=KeyStore())
        with self.assertRaises(ZoteroFailure) as caught:
            broken.create_objects([{"itemType": "journalArticle", "title": "x"}],
                                  precondition_version=self.client.library_version(), allow_prompt=True)
        self.assertEqual(caught.exception.status, 428)
        self.assertEqual(caught.exception.code, "CONTRACT_MISMATCH")
        self.assertEqual(caught.exception.classification, "precondition_required")
        self.assertFalse(caught.exception.retryable)
        self.assertEqual(self.fake.items, {})

    def test_classification_table(self):
        cases = {
            200: None, 201: None, 204: None,
            400: ("CONTRACT_MISMATCH", "bad_request", False),
            401: ("AUTH_REQUIRED", "unauthorized", True),
            403: ("AUTH_REQUIRED", "forbidden", True),
            409: ("WRITE_LOCKED", "library_locked", True),
            412: ("WRITE_CONFLICT", "version_conflict", True),
            428: ("CONTRACT_MISMATCH", "precondition_required", False),
            500: ("INTERNAL_ERROR", "server_error", True),
        }
        for status, expected in cases.items():
            failure = classify(status)
            if expected is None:
                self.assertIsNone(failure, status)
                continue
            self.assertEqual((failure.code, failure.classification, failure.retryable), expected, status)
        denied = classify(403, body={"denied": True})
        self.assertEqual((denied.code, denied.classification, denied.retryable),
                         ("AUTH_DENIED", "authorization_denied", False))

    def test_error_info_matches_contract_shape(self):
        failure = classify(409, stage="writing")
        info = failure.error_info("corr-1")
        self.assertEqual(set(info), {"code", "message", "retryable", "stage", "detail", "correlationId"})
        self.assertEqual(failure.pending_reason, "library_locked_409")
        self.assertNotIn(CANARY_KEY, json.dumps(info))

    def test_upload_url_must_be_same_origin_local_upload(self):
        self.client.probe()
        with self.assertRaises(ZoteroFailure) as caught:
            self.client.upload_bytes("http://evil.example/api/local/uploads/x", b"data", content_type="application/pdf")
        self.assertEqual(caught.exception.classification, "foreign_upload_url")
        with self.assertRaises(ZoteroFailure) as caught:
            self.client.upload_bytes("http://127.0.0.1:23119/api/users/0/items", b"data",
                                     content_type="application/pdf")
        self.assertEqual(caught.exception.classification, "foreign_upload_url")

    def test_loopback_transport_refuses_remote_hosts(self):
        transport = LoopbackTransport()
        with self.assertRaises(TransportError):
            transport.send(HttpRequest("GET", "http://example.com/api/"))
        with self.assertRaises(TransportError):
            transport.send(HttpRequest("GET", "https://127.0.0.1:23119/api/"))

    def test_parse_multi_result_handles_success_and_failures(self):
        parsed = parse_multi_result({"success": {"0": {"key": "A"}}, "failed": {"1": {"code": 400, "message": "bad"}}})
        self.assertEqual(parsed[0][0], "successful")
        self.assertEqual(parsed[1][0], "failed")

    def test_redact_path_removes_upload_key(self):
        self.assertEqual(redact_path(f"/api/local/uploads/{CANARY_UPLOAD}"), "/api/local/uploads/<redacted>")
        self.assertEqual(redact_path("/api/users/0/items"), "/api/users/0/items")


class ArtifactTests(Base):
    def test_verified_artifact_matches_manifest(self):
        manifest = json.loads((INPUTS / "manifest.json").read_text(encoding="utf-8"))
        for entry in manifest["artifacts"]:
            verified = verify_artifact(INPUTS, entry["pathRef"], entry["role"], expect_pdf=True,
                                       page_counter=page_counter)
            self.assertEqual(verified.sha256, entry["sha256"])
            self.assertEqual(verified.md5, entry["md5"])
            self.assertEqual(verified.bytes, entry["bytes"])
            self.assertEqual(verified.pages, entry["pages"])

    def test_path_escape_and_wrong_type_are_refused(self):
        with self.assertRaises(ZoteroFailure) as caught:
            verify_artifact(INPUTS, "../M0_EVIDENCE.md", "original_pdf", expect_pdf=True)
        self.assertEqual(caught.exception.classification, "uncontrolled_path")
        with self.assertRaises(ZoteroFailure) as caught:
            verify_artifact(INPUTS, "reading_nav.html", "original_pdf", expect_pdf=True)
        self.assertEqual(caught.exception.classification, "not_a_pdf")

    def test_deterministic_keys_are_stable_and_well_formed(self):
        first = derive_key("paperloop", "id", "parent")
        self.assertEqual(first, derive_key("paperloop", "id", "parent"))
        self.assertNotEqual(first, derive_key("paperloop", "id", "note"))
        self.assertRegex(first, r"^[23456789ABCDEFGHIJKLMNPQRSTUVWXYZ]{8}$")


class WriterTests(Base):
    def test_happy_path_writes_parent_note_and_two_pdfs(self):
        outcome = self.writer.flush_pending("job-smoke", make_package(), self.target)
        self.assertEqual(outcome.status, "ready", outcome.error)
        self.assertEqual(outcome.pending_write_reason, None)
        self.assertEqual(len(outcome.attachments), 2)
        roles = {entry["role"]: entry for entry in outcome.attachments}
        self.assertEqual(set(roles), {"original_pdf", "bilingual_pdf"})
        self.assertEqual(roles["original_pdf"]["upload"], "uploaded")
        self.assertEqual(roles["bilingual_pdf"]["pages"], 2)
        self.assertEqual(outcome.note_key, derive_key("paperloop", "paperloop-smoke:test", "note"))
        parent_key = outcome.parent["itemKey"]
        self.assertEqual(parent_key, derive_key("paperloop", "paperloop-smoke:test", "parent"))
        self.assertEqual(len(self.fake.children(parent_key)), 3)
        self.assertEqual(self.storage_md5(roles["original_pdf"]["attachmentKey"]),
                         roles["original_pdf"]["md5"])
        self.assertEqual(self.client.auth_state(), "required")  # single-use key already consumed

    def test_replayed_package_creates_nothing_new(self):
        first = self.writer.flush_pending("job-smoke", make_package(), self.target)
        self.assertEqual(first.status, "ready")
        item_count = len(self.fake.items)
        file_count = len(self.fake.files)
        requests_before = len(self.fake.requests)

        replay_client = LocalApiClient(self.fake, key_store=KeyStore())
        replay = self.make_writer()
        replay.client = replay_client
        outcome = replay.flush_pending("job-smoke", make_package(), self.target)

        self.assertEqual(outcome.status, "ready", outcome.error)
        self.assertEqual(len(self.fake.items), item_count)
        self.assertEqual(len(self.fake.files), file_count)
        self.assertEqual([entry["action"] for entry in outcome.attachments], ["reused", "reused"])
        self.assertEqual([entry["upload"] for entry in outcome.attachments], ["exists", "exists"])
        creates = [request for request in self.fake.requests[requests_before:]
                   if request["method"] == "POST" and request["path"] == "/api/users/0/items"]
        self.assertEqual(creates, [])
        self.assertEqual(outcome.parent["itemKey"], first.parent["itemKey"])

    def test_library_lock_backs_off_then_succeeds(self):
        self.fake.lock_next = 1
        outcome = self.writer.flush_pending("job-smoke", make_package(), self.target)
        self.assertEqual(outcome.status, "ready", outcome.error)
        self.assertEqual(self.sleeps, [0.1])
        self.assertIn("WRITE_LOCKED", [step["code"] for step in outcome.steps])

    def test_library_lock_exhausts_into_pending_write(self):
        self.fake.lock_next = 5
        outcome = self.writer.flush_pending("job-smoke", make_package(), self.target)
        self.assertEqual(outcome.status, "pending_write")
        self.assertEqual(outcome.pending_write_reason, "library_locked_409")
        self.assertEqual(outcome.error["code"], "WRITE_LOCKED")
        self.assertTrue(outcome.error["retryable"])
        self.assertEqual(len(self.fake.items), 0)

    def test_version_conflict_is_reread_and_retried(self):
        self.fake.concurrent_write_once = True
        outcome = self.writer.flush_pending("job-smoke", make_package(), self.target)
        self.assertEqual(outcome.status, "ready", outcome.error)
        self.assertIn("WRITE_CONFLICT", [step["code"] for step in outcome.steps])

    def test_object_version_conflict_is_reread_and_retried(self):
        # A second run adopts an existing parent and patches it.
        self.writer.flush_pending("job-smoke", make_package(), self.target)
        package = make_package(collections=("COLL1234",))
        writer = self.make_writer()
        writer.client = LocalApiClient(self.fake, key_store=KeyStore())
        self.fake.stale_object_once = True
        outcome = writer.flush_pending("job-smoke", package, self.target)
        self.assertEqual(outcome.status, "ready", outcome.error)
        parent = self.fake.items[outcome.parent["itemKey"]]["data"]
        self.assertIn("COLL1234", parent["collections"])

    def test_server_id_change_stops_the_write(self):
        self.fake.server_id = OTHER_SERVER_ID
        outcome = self.writer.flush_pending("job-smoke", make_package(), self.target)
        self.assertEqual(outcome.status, "pending_write")
        self.assertEqual(outcome.pending_write_reason, "server_id_changed")
        self.assertEqual(outcome.error["code"], "SERVER_CHANGED")
        self.assertEqual(self.fake.items, {})

    def test_server_id_change_during_write_is_detected(self):
        self.client.probe()
        self.client.authorize(allow_prompt=True)
        self.fake.server_id = OTHER_SERVER_ID
        with self.assertRaises(ZoteroFailure) as caught:
            self.client.create_objects([{"itemType": "journalArticle", "title": "x"}],
                                       precondition_version=self.client.library_version())
        self.assertEqual(caught.exception.code, "SERVER_CHANGED")

    def test_authorization_denied_keeps_the_job_pending(self):
        self.fake.authorize = "deny"
        outcome = self.writer.flush_pending("job-smoke", make_package(), self.target)
        self.assertEqual(outcome.status, "pending_write")
        self.assertEqual(outcome.pending_write_reason, "not_authorized")
        self.assertEqual(outcome.error["code"], "AUTH_DENIED")
        self.assertEqual(self.fake.prompts, 1)
        self.assertEqual(self.fake.items, {})

    def test_authorization_prompt_is_not_attempted_when_not_allowed(self):
        writer = self.make_writer(allow_authorization_prompt=False)
        outcome = writer.flush_pending("job-smoke", make_package(), self.target)
        self.assertEqual(outcome.status, "pending_write")
        self.assertEqual(outcome.error["code"], "AUTH_REQUIRED")
        self.assertEqual(self.fake.prompts, 0)

    def test_authorization_timeout_stops_after_one_wait(self):
        class AuthorizationTimeout:
            def __init__(self, fake):
                self.fake = fake
                self.authorization_calls = 0

            def send(self, request):
                return self.fake.send(request)

            def send_authorization(self, request):
                self.authorization_calls += 1
                raise TransportError("timed out waiting for the user")

        transport = AuthorizationTimeout(self.fake)
        self.client.transport = transport
        writer = self.make_writer()
        outcome = writer.flush_pending("job-smoke", make_package(), self.target)
        self.assertEqual(outcome.status, "pending_write")
        self.assertEqual(outcome.pending_write_reason, "not_authorized")
        self.assertEqual(outcome.error["code"], "AUTH_REQUIRED")
        self.assertEqual(outcome.error["stage"], "authorize")
        self.assertIn("AUTH_REQUIRED", [step["code"] for step in outcome.steps])
        self.assertEqual(transport.authorization_calls, 1)
        self.assertEqual(self.fake.prompts, 0)
        self.assertEqual(self.fake.items, {})

    def test_offline_transport_is_pending_write(self):
        class Offline:
            def send(self, request):
                raise TransportError("connection refused")

        self.client.transport = Offline()
        outcome = self.writer.flush_pending("job-smoke", make_package(), self.target)
        self.assertEqual(outcome.status, "pending_write")
        self.assertEqual(outcome.pending_write_reason, "zotero_not_running")
        self.assertEqual(outcome.error["code"], "ZOTERO_OFFLINE")

    def test_upload_interruption_is_recovered(self):
        self.fake.upload_bytes_failures = 1
        outcome = self.writer.flush_pending("job-smoke", make_package(), self.target)
        self.assertEqual(outcome.status, "ready", outcome.error)
        self.assertIn("UPLOAD_INTERRUPTED", [step["code"] for step in outcome.steps])

    def test_expired_upload_key_restarts_the_upload(self):
        self.fake.expire_uploads = True
        outcome = self.writer.flush_pending("job-smoke", make_package(), self.target)
        self.assertEqual(outcome.status, "pending_write")
        self.assertEqual(outcome.error["code"], "UPLOAD_INTERRUPTED")
        self.assertEqual(outcome.pending_write_reason, "other")

    def test_unknown_registration_result_falls_back_to_readback(self):
        # Registration fails once but the bytes are already in place: the next
        # phase-1 call answers exists:1 and no second upload is needed.
        self.fake.register_failures = 1
        outcome = self.writer.flush_pending("job-smoke", make_package(), self.target)
        self.assertEqual(outcome.status, "ready", outcome.error)
        self.assertEqual([entry["upload"] for entry in outcome.attachments], ["exists", "uploaded"])

    def test_md5_exists_skips_the_byte_transfer(self):
        package = make_package()
        outcome = self.writer.flush_pending("job-smoke", package, self.target)
        self.assertEqual(outcome.status, "ready", outcome.error)
        # Re-upload the same bytes: phase 1 answers exists:1, no phase 2 request.
        before = len(self.fake.requests)
        writer = self.make_writer()
        writer.client = LocalApiClient(self.fake, key_store=KeyStore())
        second = writer.flush_pending("job-smoke", package, self.target)
        self.assertEqual(second.status, "ready", second.error)
        uploads = [request for request in self.fake.requests[before:]
                   if request["path"].startswith("/api/local/uploads/")]
        self.assertEqual(uploads, [])

    def test_intent_is_persisted_before_any_write_and_holds_no_secret(self):
        self.writer.flush_pending("job-smoke", make_package(), self.target)
        intent = json.loads(self.intent_path.read_text(encoding="utf-8"))
        self.assertEqual(intent["jobId"], "job-smoke")
        self.assertEqual(intent["serverId"], SERVER_ID)
        self.assertEqual(set(intent["attachmentKeys"]), {"original_pdf", "bilingual_pdf"})
        self.assertTrue(all(intent["attachmentSha256"].values()))
        text = self.intent_path.read_text(encoding="utf-8")
        self.assertNotIn(CANARY_KEY, text)
        self.assertNotIn(CANARY_UPLOAD, text)

    def test_no_key_material_reaches_logs_or_outcome(self):
        outcome = self.writer.flush_pending("job-smoke", make_package(), self.target)
        blob = json.dumps(outcome.to_dict(), ensure_ascii=True)
        self.assertNotIn(CANARY_KEY, blob)
        self.assertNotIn(CANARY_UPLOAD, blob)
        self.assertNotIn("Zotero-API-Key", blob)
        self.assertNotIn(CANARY_KEY, repr(self.client.keys))
        self.assertNotIn(CANARY_KEY, repr(self.client))

    def test_reconcile_reports_missing_and_present_roles(self):
        before = self.writer.reconcile(self.target, "paperloop-smoke:test", ("original_pdf", "bilingual_pdf"))
        self.assertFalse(before.complete)
        self.assertIn("parent", before.missing)
        self.writer.flush_pending("job-smoke", make_package(), self.target)
        after = self.writer.reconcile(self.target, "paperloop-smoke:test", ("original_pdf", "bilingual_pdf"))
        self.assertTrue(after.complete, after.missing)
        self.assertEqual(set(after.attachments), {"original_pdf", "bilingual_pdf"})
        self.assertEqual(after.attachments["original_pdf"]["md5"], self.storage_md5(
            after.attachments["original_pdf"]["itemKey"]))

    def test_ambiguous_duplicate_needs_user_input(self):
        for suffix in ("a", "b"):
            self.fake._save(f"DUP{suffix}234", {"itemType": "journalArticle", "title": make_package().title})
        outcome = self.writer.flush_pending("job-smoke", make_package(), self.target)
        self.assertEqual(outcome.status, "needs_input")
        self.assertEqual(outcome.error["code"], "PAPER_MISMATCH")
        self.assertEqual(self.fake.files, {})


class SmokeCliTests(Base):
    def setUp(self):
        super().setUp()
        self.profile = self.root / "profile"
        (self.profile / "data").mkdir(parents=True)
        (self.profile / "user.js").write_text(
            'user_pref("extensions.zotero.dataDir", "%s");\n'
            'user_pref("extensions.zotero.httpServer.localAPI.enabled", true);\n'
            % str(self.profile / "data").replace("\\", "\\\\"), encoding="utf-8")

    def args(self, **overrides):
        import argparse

        parser = argparse.ArgumentParser()
        zotero_smoke.add_arguments(parser)
        base = {"isolated_profile": self.profile, "expect_server_id": SERVER_ID,
                "allow_authorization_prompt": True, "synthetic_only": True, "execute": False, "probe": False,
                "authorization_timeout_seconds": 15.0,
                "inputs": INPUTS, "intent": self.root / "intent.json", "base_url": "http://127.0.0.1:23119",
                "library_id": 0, "collection_key": [], "job_id": "job-zotero-smoke", "max_attempts": 3,
                "skip_storage_readback": False, "skip_page_check": False, "report": None,
                "validation_root": INPUTS.parent}
        base.update(overrides)
        return argparse.Namespace(**base)

    def test_dry_run_touches_nothing_and_reports_a_plan(self):
        code, report = zotero_smoke.run(self.args())
        self.assertEqual(code, 0)
        self.assertEqual(report["mode"], "dry-run")
        self.assertFalse(report["plan"]["writes"])
        self.assertEqual(report["outcome"], None)
        self.assertEqual(set(report["plan"]["attachmentKeys"]), {"original_pdf", "bilingual_pdf"})
        self.assertEqual(report["inputs"]["manifestPurpose"], "synthetic-isolated-test")
        self.assertEqual(len(report["inputs"]["artifacts"]), 2)
        self.assertEqual(report["gates"]["authorizationTimeoutSeconds"], 15.0)
        self.assertFalse(self.intent_path.exists())

    def test_authorization_timeout_gate_must_be_positive(self):
        for timeout in (0, -1):
            with self.assertRaises(zotero_smoke.GateError):
                zotero_smoke.run(self.args(authorization_timeout_seconds=timeout))

    def test_missing_gates_are_refused(self):
        for override in ({"allow_authorization_prompt": False}, {"synthetic_only": False},
                         {"expect_server_id": " "}):
            with self.assertRaises(zotero_smoke.GateError):
                zotero_smoke.run(self.args(**override))

    def test_default_profile_is_refused(self):
        with self.assertRaises(zotero_smoke.GateError):
            zotero_smoke.run(self.args(isolated_profile=Path.home() / "Zotero"))
        with self.assertRaises(zotero_smoke.GateError):
            zotero_smoke.run(self.args(isolated_profile=self.root / "missing"))

    def test_profile_without_pinned_data_dir_is_refused(self):
        (self.profile / "user.js").write_text('user_pref("extensions.zotero.useDataDir", true);\n', encoding="utf-8")
        with self.assertRaises(zotero_smoke.GateError):
            zotero_smoke.run(self.args())

    def test_non_synthetic_manifest_is_refused(self):
        inputs = self.root / "inputs-real"
        inputs.mkdir()
        manifest = json.loads((INPUTS / "manifest.json").read_text(encoding="utf-8"))
        manifest["purpose"] = "real-paper"
        (inputs / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaises(zotero_smoke.GateError):
            zotero_smoke.run(self.args(inputs=inputs))

    def test_report_guard_rejects_leaked_header_names(self):
        with self.assertRaises(zotero_smoke.GateError):
            zotero_smoke.assert_redacted({"steps": [{"headers": "Zotero-API-Key: abc"}]})

    def test_cli_entry_point_requires_every_flag(self):
        from worker.paperloop_worker.__main__ import main

        with self.assertRaises(SystemExit) as caught:
            main(["zotero-smoke"])
        self.assertEqual(caught.exception.code, 2)
        with self.assertRaises(SystemExit) as caught:
            main(["zotero-smoke", "--isolated-profile", str(self.profile)])
        self.assertEqual(caught.exception.code, 2)

    def test_cli_dry_run_writes_a_redacted_report_file(self):
        from worker.paperloop_worker.__main__ import main

        report_path = self.root / "report.json"
        import contextlib

        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = main(["zotero-smoke", "--isolated-profile", str(self.profile), "--expect-server-id", SERVER_ID,
                         "--allow-authorization-prompt", "--synthetic-only", "--inputs", str(INPUTS),
                         "--report", str(report_path)])
        self.assertEqual(code, 0)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(report["mode"], "dry-run")
        self.assertEqual(json.loads(buffer.getvalue()), report)
        self.assertNotIn("Zotero-API-Key", report_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
