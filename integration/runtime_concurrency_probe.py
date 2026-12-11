"""Probe whether Codex exec allows a second resume of a running thread.

The probe is deliberately observational: if the runtime accepts a concurrent
resume, that is recorded as a finding rather than forced into a failure. It
only writes below ``integration/runtime-probes/`` and never touches Zotero.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from runtime_probe import (CODEX, MODEL, common_options, event_name, parse_events, redact,
                           thread_id, usage)

ROOT = Path(__file__).resolve().parents[1]
RUN_ROOT = ROOT / "integration/runtime-probes" / (
    datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-concurrency"
)
REPORT = RUN_ROOT / "report.json"


def _read_events(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return parse_events(path.read_text(encoding="utf-8", errors="replace"))


def _wait_for_thread(path: Path, process: subprocess.Popen,
                     deadline_seconds: float = 30.0) -> tuple[str | None, list[dict]]:
    deadline = time.time() + deadline_seconds
    events: list[dict] = []
    while time.time() < deadline:
        events = _read_events(path)
        found = thread_id(events)
        if found:
            return found, events
        if process.poll() is not None:
            return None, events
        time.sleep(0.25)
    return None, events


def _run_resume(thread: str, prompt: str, probe_dir: Path, name: str,
                timeout_seconds: int) -> dict:
    last_message = probe_dir / f"{name}-last-message.txt"
    command = [str(CODEX), "exec", "resume", thread, *common_options(),
               "-c", 'sandbox_mode="workspace-write"', "-o", str(last_message), prompt]
    started = time.time()
    timed_out = False
    try:
        completed = subprocess.run(
            command, cwd=probe_dir, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=timeout_seconds,
        )
        exit_code = completed.returncode
        stdout, stderr = completed.stdout, completed.stderr
    except subprocess.TimeoutExpired as error:
        timed_out = True
        exit_code = None
        stdout = ((error.stdout or b"").decode("utf-8", "replace")
                  if isinstance(error.stdout, bytes) else (error.stdout or ""))
        stderr = ((error.stderr or b"").decode("utf-8", "replace")
                  if isinstance(error.stderr, bytes) else (error.stderr or ""))
    events = parse_events(stdout)
    (probe_dir / f"{name}-events.jsonl").write_text(
        "".join(json.dumps(event, ensure_ascii=False) + "\n" for event in events), encoding="utf-8"
    )
    (probe_dir / f"{name}-stderr.txt").write_text(redact(stderr), encoding="utf-8")
    return {
        "name": name,
        "command": [redact(part) for part in command],
        "exitCode": exit_code,
        "timedOut": timed_out,
        "durationSeconds": round(time.time() - started, 3),
        "eventNames": [event_name(event) for event in events],
        "threadId": thread_id(events),
        "usage": usage(events),
        "lastMessage": (last_message.read_text(encoding="utf-8", errors="replace")
                        if last_message.exists() else None),
        "stderrTail": redact(stderr)[-4000:],
        "stdoutTail": redact(stdout)[-4000:],
    }


def main() -> int:
    if not CODEX.exists():
        raise SystemExit(f"Codex executable missing: {CODEX}")
    probe_dir = RUN_ROOT / "p8-concurrent-resume"
    probe_dir.mkdir(parents=True, exist_ok=True)
    first_events_path = probe_dir / "first-events.jsonl"
    first_stderr_path = probe_dir / "first-stderr.txt"
    first_last_message = probe_dir / "first-last-message.txt"
    first_prompt = ('请在当前目录运行命令 powershell -NoProfile -Command "Start-Sleep -Seconds 90"，'
                    "等待命令完成后只回复 SLEPT。不要调用子代理。")
    first_command = [str(CODEX), "exec", *common_options(), "-s", "workspace-write",
                     "-C", str(probe_dir), "-o", str(first_last_message), first_prompt]

    report: dict = {
        "startedAt": datetime.now(timezone.utc).isoformat(),
        "codex": str(CODEX),
        "model": MODEL,
        "runRoot": str(RUN_ROOT),
        "probe": {},
    }
    started = time.time()
    with first_events_path.open("w", encoding="utf-8") as events_out, \
            first_stderr_path.open("w", encoding="utf-8") as stderr_out:
        first = subprocess.Popen(
            first_command, cwd=probe_dir, stdout=events_out, stderr=stderr_out,
            text=True, encoding="utf-8", errors="replace",
        )
        found_thread, initial_events = _wait_for_thread(first_events_path, first)
        if found_thread:
            # Give the turn time to leave startup and enter the model/tool loop.
            time.sleep(3.0)
        first_was_running = first.poll() is None
        concurrent = None
        kill_result = None
        if found_thread and first_was_running:
            concurrent = _run_resume(
                found_thread,
                "当前会话正在执行另一个 turn。请只回复 CONCURRENT_OK，不要调用任何工具。",
                probe_dir, "concurrent-resume", timeout_seconds=40,
            )
        if first.poll() is None:
            kill_result = subprocess.run(
                ["taskkill", "/PID", str(first.pid), "/T", "/F"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
        try:
            first_exit = first.wait(timeout=15)
        except subprocess.TimeoutExpired:
            first.kill()
            first_exit = first.wait(timeout=10)

    first_events = _read_events(first_events_path)
    resumed = _run_resume(
        found_thread or "",
        "上一轮已被主控取消。请只回复 RESUMED_OK，不要调用任何工具。",
        probe_dir, "resume-after-cancel", timeout_seconds=90,
    ) if found_thread else None

    concurrent_rejected = bool(
        concurrent and (concurrent["timedOut"] or concurrent["exitCode"] != 0
                        or "turn.completed" not in concurrent["eventNames"])
    )
    resumed_ok = bool(
        resumed and resumed["exitCode"] == 0
        and "turn.completed" in resumed["eventNames"]
        and (resumed.get("lastMessage") or "").strip() == "RESUMED_OK"
    )
    checks = {
        "threadStarted": bool(found_thread),
        "firstTurnRunningAtConcurrentStart": first_was_running,
        "concurrentResumeRejected": concurrent_rejected,
        "resumedAfterCancel": resumed_ok,
    }
    report["probe"] = {
        "firstCommand": [redact(part) for part in first_command],
        "firstThreadId": found_thread,
        "firstInitialEventNames": [event_name(event) for event in initial_events],
        "firstWasRunning": first_was_running,
        "firstExitCode": first_exit,
        "firstDurationSeconds": round(time.time() - started, 3),
        "firstEventNames": [event_name(event) for event in first_events],
        "firstStderrTail": redact(first_stderr_path.read_text(encoding="utf-8", errors="replace"))[-4000:],
        "concurrentResume": concurrent,
        "killResult": None if kill_result is None else {
            "exitCode": kill_result.returncode,
            "stdout": redact(kill_result.stdout)[-2000:],
            "stderr": redact(kill_result.stderr)[-2000:],
        },
        "resumeAfterCancel": resumed,
    }
    report["checks"] = checks
    report["finding"] = (
        "runtime rejects a concurrent resume of a running thread"
        if concurrent_rejected else
        "runtime did not reject a concurrent resume; JobManager must enforce single-flight"
    )
    report["status"] = "PASS" if all(checks.values()) else "PARTIAL"
    report["finishedAt"] = datetime.now(timezone.utc).isoformat()
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "checks": checks,
                      "finding": report["finding"], "report": str(REPORT)},
                     ensure_ascii=False, indent=2))
    return 0 if report["status"] == "PASS" else 2


if __name__ == "__main__":
    sys.exit(main())
