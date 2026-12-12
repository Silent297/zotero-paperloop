"""M2-4 history, queues and explicit profile application.

Three rules this module exists to enforce:

* history shows the issue **as it was stored**, never a recomputed view;
* the user's reading queue and the Worker's Job queue are separate lists — one
  never implies the other;
* feedback changes the scoring profile only through an explicit call that names
  the feedback id and the person applying it. ``feedback.submit`` alone never
  touches the profile.
"""
from __future__ import annotations

import json
from pathlib import Path

from .contracts import ContractError, read_json
from .ledger import Ledger, now

PROFILE_FILEDS = ("profileId", "profileVersion", "topics", "methods", "applications",
                  "categories", "minTotal", "minTopic")


def issue_history(ledger: Ledger, *, profile_id: str | None = None,
                  since: str | None = None, until: str | None = None) -> list[dict]:
    """Immutable issues ordered newest first, with counts for a quick overview."""
    rows = ledger.db.execute("SELECT data FROM issues").fetchall()
    issues = [json.loads(row[0]) for row in rows]
    filtered = []
    for issue in issues:
        if profile_id and issue["profileId"] != profile_id:
            continue
        if since and issue["localDate"] < since:
            continue
        if until and issue["localDate"] > until:
            continue
        filtered.append(issue)
    filtered.sort(key=lambda item: (item["localDate"], item["issueId"]), reverse=True)
    return [{
        "issueId": issue["issueId"],
        "localDate": issue["localDate"],
        "timeZone": issue["timeZone"],
        "profileId": issue["profileId"],
        "profileVersion": issue["profileVersion"],
        "generatedAt": issue["generatedAt"],
        "snapshotHash": issue["snapshotHash"],
        "isStale": issue["isStale"],
        "candidateCount": len(issue["candidates"]),
        "gatePassedCount": sum(1 for c in issue["candidates"] if c["score"].get("gatePassed")),
    } for issue in filtered]


def issue_snapshot(ledger: Ledger, issue_id: str) -> dict | None:
    """The stored issue, unmodified: this is the record the day was published with."""
    return ledger.get_issue(issue_id)


def queues(ledger: Ledger) -> dict:
    """Machine queue (Jobs) and reading queue (people) side by side."""
    machine = []
    for row in ledger.db.execute("SELECT id, state, data FROM jobs ORDER BY id"):
        data = json.loads(row[2])
        machine.append({"jobId": row[0], "state": row[1], "stage": data.get("stage"),
                        "kind": data.get("kind"), "candidateId": data.get("candidateId")})
    return {"machine": machine, "reading": ledger.reading_queue()}


def apply_feedback_to_profile(ledger: Ledger, feedback_id: str, profile_path: Path, *,
                              applied_by: str) -> dict:
    """Explicitly apply one stored feedback to the profile file.

    The keywords are **not** learned: the profile file is only version-bumped and
    annotated with the feedback that was applied, so scoring stays reproducible
    and the change is attributable. Without this call nothing is modified.
    """
    if not applied_by:
        raise ContractError("applying feedback to a profile requires an explicit actor")
    feedback = ledger.feedback(feedback_id)
    if feedback is None:
        raise ContractError(f"unknown feedback: {feedback_id}")
    if feedback.get("appliedToProfile"):
        raise ContractError("feedback was already marked as applied")
    profile = read_json(profile_path)
    before = str(profile.get("profileVersion"))
    after = f"{before}+{feedback_id}"
    profile["profileVersion"] = after
    applied = profile.get("appliedFeedback")
    applied = list(applied) if isinstance(applied, list) else []
    applied.append({"feedbackId": feedback_id, "kind": feedback["kind"],
                    "target": feedback["target"], "appliedBy": applied_by,
                    "appliedAt": now(), "reason": feedback.get("reason")})
    profile["appliedFeedback"] = applied
    if not ledger.record_profile_application(feedback_id, applied_by=applied_by,
                                            before=before, after=after):
        raise ContractError("feedback was already applied to a profile")
    profile_path.write_text(json.dumps(profile, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8")
    return {"feedbackId": feedback_id, "profileVersionBefore": before,
            "profileVersionAfter": after, "appliedBy": applied_by,
            "keywordsLearned": False}
