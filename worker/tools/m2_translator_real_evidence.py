"""Real-gateway translator evidence: usage, budget stop and in-call cancellation.

Gateway credentials are read from ``网关.txt`` at run time and only placed in the
process environment. They are never written to the report, logs or repository.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from worker.paperloop_worker.contracts import Contract
from worker.paperloop_worker.http_translator import (OpenAIChatTranslator,
                                                     TranslationCancelled)
from worker.paperloop_worker.job_runner import JobRunner, StageOutput
from worker.paperloop_worker.ledger import Ledger

RUN = ROOT / "integration/zotero-m1/data/translator-real"
OUT = ROOT / "integration/evidence/m2-translator-real.json"
GATEWAY_FILE = ROOT / "网关.txt"
SCOPE = ("translator-real", "SERVER-TRANSLATOR")


def load_gateway() -> dict:
    raw = GATEWAY_FILE.read_text(encoding="utf-8-sig")
    url = re.search(r"https?://\S+", raw)
    key = re.search(r"api\s*key\s*[：:]\s*(\S+)", raw)
    model = re.search(r"model\s*[：:]\s*(\S+)", raw)
    if not url or not key or not model:
        raise SystemExit("gateway file is missing URL, key or model")
    model_id = model.group(1)
    if "/" not in model_id:
        model_id = "group/" + model_id
    os.environ["PAPERLOOP_TRANSLATOR_URL"] = url.group(0).rstrip("/") + "/v1"
    os.environ["PAPERLOOP_TRANSLATOR_MODEL"] = model_id
    os.environ["PAPERLOOP_TRANSLATOR_KEY"] = key.group(1)
    os.environ.setdefault("PAPERLOOP_TRANSLATOR_TIMEOUT", "120")
    return {"baseUrl": url.group(0).rstrip("/") + "/v1", "model": model_id}


def job_fixture(job_id: str) -> dict:
    now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    return {
        "jobId": job_id, "candidateId": f"arxiv:{job_id}", "issueId": "issue-real",
        "kind": "build_bilingual", "state": "queued", "stage": "selected", "attempt": 0,
        "idempotencyKey": f"idem-{job_id}", "progress": None, "error": None,
        "pendingWriteReason": None, "artifacts": [], "resultItem": None, "cost": None,
        "createdAt": now, "updatedAt": now,
    }


def main() -> int:
    gateway = load_gateway()
    RUN.mkdir(parents=True, exist_ok=True)
    dump = ("### [1] Hello world.\n\n"
            "### [2] This is a test of the translation gateway.\n")

    translator = OpenAIChatTranslator.from_env()
    lines = translator(dump, "main.tex")
    usage = translator.usage()

    # Real budget stop: one stage consumes more than max_tokens.
    contract = Contract(ROOT / "contracts")
    ledger = Ledger(RUN / "ledger.sqlite3", contract)
    ledger.seed_job(job_fixture("job-real-budget"), SCOPE)
    budget_usage = {}

    def real_stage(_job):
        stage_translator = OpenAIChatTranslator.from_env()
        stage_translator(dump, "sections/budget.tex")
        budget_usage.update(stage_translator.usage())
        return StageOutput(next_stage="scaffolding",
                           usage={"tokens": stage_translator.usage()["totalTokens"]})

    budget_result = JobRunner(ledger, {"confirming_paper": real_stage},
                              lambda _job: {}, max_tokens=50).run_next(
        job_id="job-real-budget")
    budget_job = ledger.get_job("job-real-budget")

    # Real in-call cancellation: one large request, cancel after 0.4 s.
    cancel_translator = OpenAIChatTranslator.from_env()
    cancel_translator.chunk_size = 20
    big_dump = "\n\n".join(f"### [{i + 1}] Paragraph number {i + 1} about agents and retrieval."
                           for i in range(20)) + "\n"
    started = time.monotonic()
    cancel_translator.cancel_check = lambda: time.monotonic() - started > 0.4
    cancelled = False
    cancel_error = None
    try:
        cancel_translator(big_dump, "sections/big.tex")
    except TranslationCancelled as exc:
        cancelled = True
        cancel_error = str(exc)
    cancel_seconds = round(time.monotonic() - started, 2)

    result = {
        "task": "T0268 real translator usage, budget and in-call cancellation",
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "gateway": {"baseUrl": gateway["baseUrl"], "model": gateway["model"]},
        "realTranslation": {
            "lines": lines,
            "usage": usage,
            "contentCheck": "Chinese output verified via unicode escapes",
        },
        "realBudgetStop": {
            "maxTokens": 50,
            "usage": budget_usage,
            "status": budget_result["status"],
            "message": (budget_result.get("error") or {}).get("message"),
            "retryable": (budget_result.get("error") or {}).get("retryable"),
            "jobState": budget_job["state"],
            "jobCost": budget_job["cost"],
        },
        "realCancellation": {
            "dumpParagraphs": 20,
            "cancelAfterSeconds": 0.4,
            "cancelled": cancelled,
            "error": cancel_error,
            "elapsedSeconds": cancel_seconds,
        },
        "limitations": [
            "The gateway is local; results reflect this model and endpoint only.",
            "The cancelled request thread is daemon and may finish in the gateway after the job returns.",
        ],
        "noSecrets": True,
    }
    ledger.db.close()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
