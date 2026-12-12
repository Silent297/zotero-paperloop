"""Prove the committed package replays without creating new Zotero objects.

Runs the same ResultPackage through LibraryWriter twice and records the action of
every attachment plus the parent's child set before and after.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(next(
    parent for parent in Path(__file__).resolve().parents
    if (parent / "worker" / "paperloop_worker").is_dir())))

from worker.paperloop_worker.contracts import PROJECT_ROOT
from worker.paperloop_worker.pipeline import PaperMeta, PipelineConfig, package_from_job
from worker.paperloop_worker.paper_bilingual import BuildSpec
from worker.paperloop_worker.zotero_local import (ExpectedTarget, IntentStore, LibraryWriter,
                                                  LocalApiClient, LoopbackTransport)
from worker.paperloop_worker.zotero_smoke import check_isolated_profile

RUN = PROJECT_ROOT / "worker/validation/m2-pipeline"
BUILD_ROOT = PROJECT_ROOT / "worker/validation/m2-arxiv-full"
SCAFOLD = PROJECT_ROOT / "worker/validation/m2-arxiv-scaffold/arxiv2612/src"
SKILL = Path(r"C:\Users\35150\Desktop\Research\.dsh\skills\paper-bilingual-tex")
EXTRA = ("main.tex", "appendix/appendix.tex", "appendix/benchmark_construction.tex",
         "appendix/benchmark_statistics.tex", "appendix/implementation.tex",
         "appendix/llm_usage.tex", "appendix/prompts.tex", "appendix/results.tex")


def main() -> int:
    instance = PROJECT_ROOT / "integration/zotero-m1"
    profile = check_isolated_profile(instance / "profile")
    assert Path(profile["dataDir"]).resolve() == (instance / "data").resolve()
    evidence = json.loads((RUN / "result.json").read_text(encoding="utf-8"))
    job = evidence["jobAfter"]
    ids = json.loads((RUN / "isolated-ids.json").read_text(encoding="utf-8"))
    assert job["state"] == "ready"
    assert ids["serverId"] == evidence["serverId"] and ids["jobId"] == job["jobId"]
    assert ids["itemIds"][job["resultItem"]["itemKey"]] == job["resultItem"]["itemId"]
    config = PipelineConfig(
        spec=BuildSpec(name="arxiv2612-full", out_root=BUILD_ROOT, skill_root=SKILL,
                       source_dir=SCAFOLD, main_tex="main.tex", caption_translator=None,
                       extra_prose_files=EXTRA, translation_cache=True),
        meta=PaperMeta(title=job["resultItem"]["title"], canonical_id=job["candidateId"],
                       arxiv_id="2612.17347", venue="arXiv", tags=("paperloop", "m2-gate")),
        translator=lambda dump, rel: [], note_path_ref="reading-navigation.html")
    target = ExpectedTarget(server_id=evidence["serverId"], library_id=0)
    client = LocalApiClient(LoopbackTransport(authorization_timeout=120),
                            base_url="http://127.0.0.1:23119", library_id=0)
    parent_key = job["resultItem"]["itemKey"]
    before = sorted((entry.get("data") or {}).get("key", "") for entry in client.get_children(parent_key))
    package = package_from_job(config, job)
    writer = LibraryWriter(client, IntentStore(Path(evidence["intentPath"])),
                           allow_authorization_prompt=True, correlation_id="m2-replay-check")
    outcomes = []
    for _ in range(2):
        outcome = writer.flush_pending(job["jobId"], package, target)
        outcomes.append({"status": outcome.status,
                         "attachments": [(a["role"], a["attachmentKey"], a["action"], a["upload"])
                                         for a in outcome.attachments],
                         "noteKey": outcome.note_key})
    after = sorted((entry.get("data") or {}).get("key", "") for entry in client.get_children(parent_key))
    report = {"jobId": job["jobId"], "parentKey": parent_key, "serverId": evidence["serverId"],
              "childrenBefore": before, "childrenAfter": after,
              "createdAny": sorted(set(after) - set(before)), "outcomes": outcomes,
              "packageSha256": {spec.role: hashlib.sha256(
                  (config.artifact_root / spec.path_ref).read_bytes()).hexdigest()
                  for spec in package.attachments}}
    (RUN / "replay-check.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                           encoding="utf-8")
    print(json.dumps({"children": [len(before), len(after)], "createdAny": report["createdAny"],
                      "actions": [[a[0], a[2], a[3]] for a in outcomes[-1]["attachments"]],
                      "statuses": [outcome["status"] for outcome in outcomes]},
                     ensure_ascii=False, indent=2))
    return 0 if report["createdAny"] == [] else 1


if __name__ == "__main__":
    raise SystemExit(main())
