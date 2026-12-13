"""P0-1: the first real daily-loop chain, phase by phase.

The gap this closes is narrow and was called out in the handoff: every prior
write-back used translations already paid for by the M2-0.4b-3 build (13/13
cache hits). This tool builds a *fresh* bilingual artifact with real gateway
translations inside a contract Job, leaves it ``pending_write``, and then uses
the production entry points -- ``serve --once --flush-pipeline`` and the plugin
gate probe -- to write it into the isolated library and open both PDFs.

Phases (run in order; each writes its own JSON next to the run root):

* ``build``  - real translation inside a Job; no Zotero contact at all
* ``flush``  - ``serve --once --flush-pipeline``; ``--pass 2`` adds --resolve-ids
* ``ids``    - read parent/attachment numeric IDs from the stopped-or-idle
               isolated library (Zotero 10 does not return them over HTTP)
* ``gate``   - install the XPI, point the plugin at this run's Bridge, restart
               the isolated instance, wait for the probe's report
* ``verify`` - read-only readback of the committed children

Gateway credentials come from the git-ignored ``网关.txt`` and are passed
through ``os.environ`` only; nothing is printed or stored.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(next(
    parent for parent in Path(__file__).resolve().parents
    if (parent / "worker" / "paperloop_worker").is_dir())))

from worker.paperloop_worker.bridge import Bridge
from worker.paperloop_worker.contracts import PROJECT_ROOT, Contract
from worker.paperloop_worker.http_translator import (
    OpenAIChatCaptionTranslator,
    OpenAIChatTranslator,
)
from worker.paperloop_worker.job_runner import JobRunner, PendingWrite
from worker.paperloop_worker.ledger import Ledger, now
from worker.paperloop_worker.paper_bilingual import BuildSpec
from worker.paperloop_worker.pipeline import (
    PaperMeta,
    PipelineConfig,
    stage_handlers,
)
from worker.paperloop_worker.zotero_local import (
    ExpectedTarget,
    LocalApiClient,
    LoopbackTransport,
)

SKILL = Path(r"C:\Users\35150\Desktop\Research\.dsh\skills\paper-bilingual-tex")
SCAFFOLD = PROJECT_ROOT / "worker/validation/m2-arxiv-scaffold/arxiv2612/src"
ISSUE_SOURCE = PROJECT_ROOT / "worker/validation/m2-live-profile/snapshots/latest.json"
INSTANCE = PROJECT_ROOT / "integration/zotero-m1"
WORK = PROJECT_ROOT / "worker/validation/m2-daily-chain"
NAME = "arxiv2612-daily"
TITLE = "MI-MMSearch: Multi-Image Vision Centric Benchmark for Multimodal Agentic Search"
CANONICAL = "arxiv:2612.17347"
ARXIV_ID = "2612.17347"
PROFILE_ID = "live-demo"
SERVER_ID = "GQ8niRhtqV07"
EXTRA_PROSE = ("main.tex", "appendix/appendix.tex", "appendix/benchmark_construction.tex",
               "appendix/benchmark_statistics.tex", "appendix/implementation.tex",
               "appendix/llm_usage.tex", "appendix/prompts.tex", "appendix/results.tex")
NOTE_HTML = ('<h2>阅读导航</h2><p>本文有原文和中英对照两份 PDF 附件。'
             '对照版保留英文正文，在段落和图表标题后添加中文。</p>'
             f'<p><a href="https://arxiv.org/abs/{ARXIV_ID}">arXiv {ARXIV_ID}</a></p>')


def dump(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def gateway_env(model_override: str | None, chunk: int | None) -> dict:
    """Load the git-ignored gateway file into PAPERLOOP_TRANSLATOR_* only."""
    source = PROJECT_ROOT / "网关.txt"
    url = key = model = None
    for line in source.read_text(encoding="utf-8", errors="replace").splitlines():
        text = line.strip().rstrip("\r")
        if not text:
            continue
        for sep in ("：", "=", ":"):
            if sep in text:
                head, _, tail = text.partition(sep)
                break
        else:
            continue
        head, tail = head.strip().lower(), tail.strip()
        if head.startswith("http"):
            url = head + ":" + tail
        elif "key" in head:
            key = tail
        elif head == "model":
            model = tail
    if not url or not model:
        raise SystemExit("网关.txt is missing the URL or model line")
    if not url.rstrip("/").endswith("/v1"):
        url = url.rstrip("/") + "/v1"
    chosen = model_override or model
    if "/" not in chosen and model and "/" in model:
        chosen = model
    env = dict(os.environ)
    env["PAPERLOOP_TRANSLATOR_URL"] = url
    env["PAPERLOOP_TRANSLATOR_MODEL"] = chosen
    if key:
        env["PAPERLOOP_TRANSLATOR_KEY"] = key
    if chunk:
        env["PAPERLOOP_TRANSLATOR_CHUNK"] = str(chunk)
    return env


def build_config() -> PipelineConfig:
    spec = BuildSpec(name=NAME, out_root=WORK / "build", skill_root=SKILL,
                     source_dir=SCAFFOLD, main_tex="main.tex",
                     extra_prose_files=EXTRA_PROSE, translation_cache=True,
                     timeout_seconds=5400)
    meta = PaperMeta(title=TITLE, canonical_id=CANONICAL, arxiv_id=ARXIV_ID,
                     venue="arXiv", tags=("paperloop", "m2-daily"),
                     source_version=None)
    return PipelineConfig(spec=spec, meta=meta, translator=None,  # type: ignore[arg-type]
                          note_path_ref="reading-navigation.html")


def cache_files() -> list[Path]:
    root = WORK / "build" / NAME / "_work"
    if not root.is_dir():
        return []
    found: list[Path] = []
    for pattern in ("*.zh.txt", "*.sha256"):
        found.extend(root.rglob(pattern))
    return found


def phase_build(args) -> int:
    # A resumed run may legitimately reuse files an earlier attempt already paid
    # for; the per-section cache column in build.json makes that visible instead
    # of pretending the whole build was fresh.
    warm = len(cache_files())
    issue = load(ISSUE_SOURCE)["issues"][0]
    ledger = Ledger(WORK / "ledger.sqlite3", Contract(PROJECT_ROOT / "contracts"))
    ledger.seed_issue(issue)
    bridge = Bridge(WORK / "bridge", ledger)
    scope = (PROFILE_ID, SERVER_ID)
    candidate = f"arxiv:{ARXIV_ID}"
    idem = f"m2-daily-chain-{candidate}"
    existing = ledger.find_job(scope, candidate, idem)
    if existing is not None:
        raise SystemExit(f"job already exists for this idempotency key: {existing['jobId']}")
    bridge.submit({
        "contractVersion": "0.1",
        "requestId": "req-" + __import__("hashlib").sha256(idem.encode()).hexdigest()[:12],
        "correlationId": "m2-daily-chain", "producer": "paperloop-worker/m2-daily-chain",
        "occurredAt": now(), "name": "select.submit", "idempotencyKey": idem,
        "profileId": PROFILE_ID, "serverId": SERVER_ID,
        "payload": {"candidateIds": [candidate], "issueId": issue["issueId"],
                    "action": "build_bilingual", "options": {}},
    })
    acks = bridge.poll()
    if not acks or acks[0]["status"] != "completed":
        raise SystemExit(f"select.submit was rejected: {acks}")
    job = ledger.find_job(scope, candidate, idem)
    if job is None:
        raise SystemExit("select.submit produced no Job")
    job_id = job["jobId"]

    config = build_config()
    env = gateway_env(args.model, args.chunk)
    translator = OpenAIChatTranslator(
        base_url=env["PAPERLOOP_TRANSLATOR_URL"], model=env["PAPERLOOP_TRANSLATOR_MODEL"],
        api_key=env.get("PAPERLOOP_TRANSLATOR_KEY"),
        timeout_seconds=int(env.get("PAPERLOOP_TRANSLATOR_TIMEOUT", "600")),
        chunk_size=int(env.get("PAPERLOOP_TRANSLATOR_CHUNK", "8")))
    captions = OpenAIChatCaptionTranslator(
        base_url=env["PAPERLOOP_TRANSLATOR_URL"], model=env["PAPERLOOP_TRANSLATOR_MODEL"],
        api_key=env.get("PAPERLOOP_TRANSLATOR_KEY"),
        timeout_seconds=int(env.get("PAPERLOOP_TRANSLATOR_TIMEOUT", "600")),
        chunk_size=int(env.get("PAPERLOOP_TRANSLATOR_CHUNK", "8")))
    config = PipelineConfig(spec=BuildSpec(name=NAME, out_root=WORK / "build",
                                           skill_root=SKILL, source_dir=SCAFFOLD,
                                           main_tex="main.tex",
                                           caption_translator=captions,
                                           extra_prose_files=EXTRA_PROSE,
                                           translation_cache=True, timeout_seconds=5400),
                            meta=config.meta, translator=translator,
                            caption_translator=captions,
                            note_path_ref="reading-navigation.html")
    config.artifact_root.mkdir(parents=True, exist_ok=True)
    (config.artifact_root / config.note_path_ref).write_text(NOTE_HTML, encoding="utf-8")

    def writer(_job: dict) -> dict:
        raise PendingWrite("other", "build phase never writes; the runtime flush owns the write")

    started = time.monotonic()
    runner = JobRunner(ledger, stage_handlers(config), writer,
                       correlation_id="m2-daily-chain", max_steps=8)
    run = runner.run_next(job_id=job_id)
    bridge.publish()
    after = ledger.get_job(job_id)
    sections = []
    for artifact in after["artifacts"]:
        quality = artifact.get("quality") or {}
        sections = quality.get("sections") or []
    payload = {
        "phase": "build", "jobId": job_id, "candidateId": candidate,
        "idempotencyKey": idem, "scope": list(scope), "issueId": issue["issueId"],
        "gateway": {"baseUrl": env["PAPERLOOP_TRANSLATOR_URL"],
                    "model": env["PAPERLOOP_TRANSLATOR_MODEL"],
                    "chunkSize": int(env.get("PAPERLOOP_TRANSLATOR_CHUNK", "8"))},
        "translationCacheBefore": warm,
        "resumedWithWarmCache": warm > 0,
        "runStatus": run.get("status"), "runError": run.get("error"),
        "jobState": after["state"], "jobStage": after["stage"],
        "pendingWriteReason": after.get("pendingWriteReason"),
        "elapsedSeconds": round(time.monotonic() - started, 2),
        "proseUsage": translator.usage(), "captionUsage": captions.usage(),
        "translatorTotal": (after.get("cost") or {}),
        "artifacts": [{"role": a["role"], "status": a["status"],
                       "pages": a.get("pages"), "sha256": a["sha256"]}
                      for a in after["artifacts"]],
        "sections": [{"path": s.get("path"), "cache": s.get("translationCache"),
                      "lines": s.get("lines"), "usage": s.get("translatorUsage")}
                     for s in sections],
        "cacheFilesAfter": len(cache_files()),
        "zoteroContact": False,
    }
    dump(WORK / "build.json", payload)
    # The flush phase needs a JSON pipeline description plus the intent path.
    pipeline = {
        "name": NAME, "build_root": str(WORK / "build"), "skill_root": str(SKILL),
        "source_dir": str(SCAFFOLD), "main_tex": "main.tex",
        "extra_prose_files": list(EXTRA_PROSE), "title": TITLE,
        "canonical_id": CANONICAL, "arxiv_id": ARXIV_ID, "venue": "arXiv",
        "tags": ["paperloop", "m2-daily"],
        "server_id": SERVER_ID, "profile_id": PROFILE_ID, "library_id": 0,
        "intent_path": str(WORK / f"intent-{job_id}.json"),
        "note_path_ref": "reading-navigation.html",
        "allow_authorization_prompt": bool(args.allow_authorization_prompt),
        "timeout_seconds": 5400,
    }
    dump(WORK / "pipeline.json", pipeline)
    print(json.dumps({k: payload[k] for k in
                      ("jobId", "jobState", "jobStage", "pendingWriteReason",
                       "proseUsage", "captionUsage", "elapsedSeconds",
                       "translationCacheBefore", "cacheFilesAfter")},
                     ensure_ascii=False, indent=2))
    hits = sum(1 for s in sections if s.get("translationCache") == "hit")
    print(json.dumps({"sections": len(sections), "cacheHits": hits,
                      "cacheMisses": len(sections) - hits}, ensure_ascii=False))
    return 0


def phase_flush(args) -> int:
    pipeline = load(WORK / "pipeline.json")
    job_id = load(WORK / "build.json")["jobId"]
    command = [sys.executable, "-B", "-m", "worker.paperloop_worker", "serve",
               "--once", "--root", str(WORK / "bridge"),
               "--ledger", str(WORK / "ledger.sqlite3"),
               "--state", str(WORK / "scheduler-state.json"),
               "--status", str(WORK / "runtime-status.json"),
               "--log", str(WORK / "runtime.jsonl"),
               "--flush-pipeline", str(WORK / "pipeline.json"),
               "--profile-id", PROFILE_ID, "--server-id", SERVER_ID,
               "--authorization-timeout", str(args.authorization_timeout)]
    if args.pass_number == 2:
        command += ["--resolve-ids", str(WORK / "ids.json")]
    started = time.monotonic()
    result = subprocess.run(command, cwd=str(PROJECT_ROOT), capture_output=True,
                            text=True, encoding="utf-8", errors="replace", timeout=900)
    ledger = Ledger(WORK / "ledger.sqlite3", Contract(PROJECT_ROOT / "contracts"))
    after = ledger.get_job(job_id)
    payload = {
        "phase": f"flush-{args.pass_number}", "jobId": job_id,
        "command": command[3:], "returncode": result.returncode,
        "stdout": (result.stdout or "")[-4000:], "stderr": (result.stderr or "")[-2000:],
        "jobState": after["state"], "jobStage": after["stage"],
        "pendingWriteReason": after.get("pendingWriteReason"),
        "resultItem": after.get("resultItem"),
        "artifacts": [{"role": a["role"], "status": a["status"],
                       "attachmentId": a.get("attachmentId"),
                       "attachmentKey": a.get("attachmentKey")}
                      for a in after["artifacts"]],
        "statusFile": load(WORK / "runtime-status.json") if (WORK / "runtime-status.json").is_file() else None,
        "elapsedSeconds": round(time.monotonic() - started, 2),
        "pipelineIntent": pipeline["intent_path"],
    }
    dump(WORK / f"flush-{args.pass_number}.json", payload)
    print(json.dumps({k: payload[k] for k in
                      ("jobState", "jobStage", "pendingWriteReason", "returncode")},
                     ensure_ascii=False, indent=2))
    return 0


def phase_ids(args) -> int:
    build = load(WORK / "build.json")
    intent = load(Path(load(WORK / "pipeline.json")["intent_path"]))
    if intent.get("jobId") != build["jobId"]:
        raise SystemExit("intent belongs to a different job")
    instance = INSTANCE.resolve(strict=True)
    db = (instance / "data/zotero.sqlite").resolve(strict=True)
    with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=5) as connection:
        row = connection.execute(
            "SELECT value FROM settings WHERE setting='localAPI' AND key='serverID'").fetchone()
        if row != (SERVER_ID,):
            raise SystemExit(f"unexpected isolated server id: {row}")
        parent = connection.execute(
            """SELECT i.itemID, i.libraryID FROM items i
               LEFT JOIN deletedItems d USING(itemID)
               WHERE i.key=? AND d.itemID IS NULL""", (intent["parentKey"],)).fetchall()
        if len(parent) != 1:
            raise SystemExit(f"parent lookup returned {len(parent)} rows")
        parent_id, library_id = parent[0]
        ids = {intent["parentKey"]: parent_id}
        for role, key in intent["attachmentKeys"].items():
            child = connection.execute(
                """SELECT i.itemID FROM items i JOIN itemAttachments a USING(itemID)
                   LEFT JOIN deletedItems d USING(itemID)
                   WHERE i.key=? AND i.libraryID=? AND a.parentItemID=?
                   AND a.contentType='application/pdf' AND d.itemID IS NULL""",
                (key, library_id, parent_id)).fetchone()
            if child is None:
                raise SystemExit(f"attachment {role} is missing from the isolated library")
            ids[key] = child[0]
    payload = {"serverId": SERVER_ID, "jobId": build["jobId"], "itemIds": ids,
               "parentKey": intent["parentKey"], "parentItemId": ids[intent["parentKey"]]}
    dump(WORK / "ids.json", payload)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def powershell(script: Path, *args: str) -> str:
    result = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                             "-File", str(script), *args], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=240)
    return (result.stdout or "") + (result.stderr or "")


def read_plugin_prefs(profile: Path) -> dict:
    """Snapshot the plugin's prefixed prefs so ``disarm`` can restore them."""
    import re
    prefs = profile / "prefs.js"
    found = {}
    pattern = re.compile(r'^user_pref\("extensions\.zotero\.paperloop\.([^"]+)",\s*(.+)\);$')
    for line in prefs.read_text(encoding="utf-8", errors="replace").splitlines():
        match = pattern.match(line.strip())
        if not match:
            continue
        name, literal = match.group(1), match.group(2).strip()
        if literal == "true":
            found[name] = True
        elif literal == "false":
            found[name] = False
        elif literal.startswith('"'):
            found[name] = literal[1:-1].replace("\\\\", "\\").replace('\\"', '"')
        else:
            try:
                found[name] = int(literal)
            except ValueError:
                found[name] = literal
    return found


def set_plugin_prefs(profile: Path, values: dict) -> dict:
    """Write ``extensions.zotero.paperloop.*`` exactly as the plugin reads it.

    ``worker/tools/m2_set_plugin_prefs.py`` writes a bare ``paperloop.*`` key;
    Zotero's ``Prefs.get('paperloop.x')`` resolves to
    ``extensions.zotero.paperloop.x``, so those bare keys are invisible to the
    plugin and the gate only ever armed because the prefixed keys were already
    in the profile. This writer targets the prefixed name directly.
    """
    prefs = profile / "prefs.js"
    if not prefs.is_file():
        raise SystemExit(f"missing prefs.js in {profile}")
    lines = prefs.read_text(encoding="utf-8", errors="replace").splitlines()
    full = {f"extensions.zotero.paperloop.{name}": value for name, value in values.items()}
    heads = {f'user_pref("{name}"' for name in full}
    kept = [line for line in lines if not any(line.startswith(head) for head in heads)]
    added = []
    for name, value in full.items():
        if isinstance(value, bool):
            literal = "true" if value else "false"
        elif isinstance(value, (int, float)):
            literal = str(value)
        else:
            literal = '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'
        added.append(f'user_pref("{name}", {literal});')
    shutil.copyfile(prefs, prefs.with_suffix(".js.bak"))
    prefs.write_text("\n".join(kept + added) + "\n", encoding="utf-8")
    return {"profile": str(profile), "set": sorted(full)}


def phase_gate(args) -> int:
    build = load(WORK / "build.json")
    prefs = {
        "bridge.root": str(WORK / "bridge"),
        "reader.real": True,
        "gate.enabled": True,
        "gate.reportPath": str(WORK / "gate-report.json"),
        "gate.jobId": build["jobId"],
    }
    config_path = WORK / "plugin-prefs.json"
    dump(config_path, prefs)
    printed = powershell(PROJECT_ROOT / "integration/stop_isolated_zotero.ps1",
                         "-Instance", "zotero-m1")
    time.sleep(5)
    profile = INSTANCE / "profile"
    before = read_plugin_prefs(profile)
    xpi = PROJECT_ROOT / "plugin/dist/paperloop-0.0.0.xpi"
    if not xpi.is_file():
        raise SystemExit(f"missing XPI: {xpi}")
    extensions = INSTANCE / "profile/extensions"
    extensions.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(xpi, extensions / xpi.name)
    written = set_plugin_prefs(INSTANCE / "profile", prefs)
    report_path = WORK / "gate-report.json"
    if report_path.exists():
        report_path.unlink()
    subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                      "-File", str(PROJECT_ROOT / "integration/launch_isolated_zotero.ps1"),
                      "-Instance", "zotero-m1"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 360
    while time.time() < deadline and not report_path.is_file():
        time.sleep(5)
    if not report_path.is_file():
        raise SystemExit(f"gate report was not written within 360s: {report_path}")
    time.sleep(2)
    report = load(report_path)
    dump(WORK / "gate.json", {"phase": "gate", "jobId": build["jobId"],
                              "prefs": prefs, "prefsBefore": before,
                              "prefsWritten": written,
                              "stopOutput": printed.splitlines()[-3:],
                              "report": report})
    print(json.dumps({"jobFound": report.get("jobFound"), "jobState": report.get("jobState"),
                      "bridgeKind": report.get("bridgeKind"),
                      "reads": {role: (data.get("openedKeys") or [])
                                for role, data in (report.get("reads") or {}).items()},
                      "artifacts": report.get("artifacts")}, ensure_ascii=False, indent=2))
    return 0


def phase_verify(args) -> int:
    build = load(WORK / "build.json")
    ledger = Ledger(WORK / "ledger.sqlite3", Contract(PROJECT_ROOT / "contracts"))
    job = ledger.get_job(build["jobId"])
    client = LocalApiClient(LoopbackTransport(authorization_timeout=10),
                            base_url="http://127.0.0.1:23119", library_id=0)
    identity = client.probe()
    result = {"phase": "verify", "jobId": build["jobId"], "jobState": job["state"],
              "resultItem": job.get("resultItem"),
              "serverIdentity": dataclasses.asdict(identity) if dataclasses.is_dataclass(identity)
              else str(identity)}
    if job.get("resultItem"):
        children = client.get_children(job["resultItem"]["itemKey"])
        result["readback"] = {
            "parentKey": job["resultItem"]["itemKey"], "children": len(children),
            "childTypes": sorted({(entry.get("data") or {}).get("itemType", "?")
                                  for entry in children}),
            "attachmentKeys": sorted((entry.get("data") or {}).get("key", "")
                                     for entry in children),
        }
    db = Path.home() / "Zotero/zotero.sqlite"
    if db.is_file():
        stat = db.stat()
        result["defaultDb"] = {"path": str(db), "bytes": stat.st_size,
                               "mtime": time.strftime("%Y-%m-%dT%H:%M:%S",
                                                      time.localtime(stat.st_mtime))}
    dump(WORK / "verify.json", result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def phase_disarm(args) -> int:
    """Turn the one-shot gate probe back off and restore the pre-gate prefs."""
    gate = load(WORK / "gate.json")
    profile = INSTANCE / "profile"
    printed = powershell(PROJECT_ROOT / "integration/stop_isolated_zotero.ps1",
                         "-Instance", "zotero-m1")
    time.sleep(5)
    values = dict(gate.get("prefsBefore") or {})
    values["gate.enabled"] = False
    written = set_plugin_prefs(profile, values)
    dump(WORK / "disarm.json", {"phase": "disarm", "stopOutput": printed.splitlines()[-3:],
                                "restored": written["set"],
                                "gateEnabled": False})
    print(json.dumps({"disarmed": True, "restored": written["set"]}, ensure_ascii=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=["build", "flush", "ids", "gate", "verify", "disarm"])
    parser.add_argument("--pass", dest="pass_number", type=int, default=1, choices=[1, 2])
    parser.add_argument("--model", default="ustc/qwen-flash")
    parser.add_argument("--chunk", type=int, default=8)
    parser.add_argument("--allow-authorization-prompt", action="store_true")
    parser.add_argument("--authorization-timeout", type=float, default=240.0)
    parser.add_argument("--run-dir", type=Path,
                        help="operate on another run root that already has build.json/pipeline.json")
    args = parser.parse_args()
    if args.run_dir is not None:
        global WORK
        WORK = args.run_dir.resolve()
    WORK.mkdir(parents=True, exist_ok=True)
    return {"build": phase_build, "flush": phase_flush, "ids": phase_ids,
            "gate": phase_gate, "verify": phase_verify,
            "disarm": phase_disarm}[args.phase](args)


if __name__ == "__main__":
    raise SystemExit(main())
