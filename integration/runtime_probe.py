"""Real Codex exec probes for the PaperLoop M1 Agent Runtime gate.

All turns use MiniMax M4 through the local Codex configuration, disable subagents,
run with approval_policy=never, and write only below integration/runtime-probes/.
No Zotero process or default library is touched.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
CODEX = Path(r"C:\Users\35150\AppData\Local\OpenAI\Codex\bin\79f2a96ec42073e9\codex.exe")
MODEL = "qoder-cn/mmodel_latest"
SKILL_DIR = Path(r"C:\Users\35150\Desktop\Research\.dsh\skills\paper-bilingual-tex")
RUN_ROOT = ROOT / "integration/runtime-probes" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
REPORT = RUN_ROOT / "report.json"
SECRET_PATTERNS = [
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{12,}"),
    re.compile(r"(?i)(api[_-]?key[\"'\s:=]+)[^\s\"',]{8,}"),
    re.compile(r"\bsk-[A-Za-z0-9._\-]{12,}\b"),
]


def redact(text: str) -> str:
    result = text
    for pattern in SECRET_PATTERNS:
        result = pattern.sub(lambda match: match.group(1) + "[REDACTED]" if match.groups() else "[REDACTED]", result)
    return result


def parse_events(stdout: str) -> list[dict]:
    events = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            events.append(value)
    return events


def event_name(event: dict) -> str:
    return str(event.get("type") or event.get("event") or event.get("name") or "unknown")


def thread_id(events: list[dict]) -> str | None:
    for event in events:
        if event_name(event) == "thread.started":
            value = event.get("thread_id") or event.get("threadId")
            if isinstance(value, str):
                return value
        value = event.get("thread_id") or event.get("threadId")
        if isinstance(value, str) and value:
            return value
    return None


def usage(events: list[dict]) -> dict | None:
    for event in reversed(events):
        if event_name(event) == "turn.completed":
            value = event.get("usage")
            if isinstance(value, dict):
                return value
    return None


def common_options() -> list[str]:
    return [
        "-m",
        MODEL,
        "-c",
        "agents.enabled=false",
        "-c",
        'approval_policy="never"',
        "--skip-git-repo-check",
        "--json",
    ]


def subagent_markers(events: list[dict]) -> list[str]:
    markers = []
    for event in events:
        item = event.get("item")
        if not isinstance(item, dict):
            continue
        item_type = str(item.get("type") or "")
        if re.search(r"subagent|agent_task|collab|spawn_agent", item_type, re.IGNORECASE):
            markers.append(item_type)
    return markers


def run_turn(name: str, prompt: str, *, resume: str | None = None, add_dir: Path | None = None,
             timeout_seconds: int = 240) -> dict:
    probe_dir = RUN_ROOT / name
    probe_dir.mkdir(parents=True, exist_ok=True)
    last_message = probe_dir / "last-message.txt"
    if resume:
        command = [str(CODEX), "exec", "resume", resume, *common_options(),
                   "-c", 'sandbox_mode="workspace-write"', "-o", str(last_message), prompt]
    else:
        command = [str(CODEX), "exec", *common_options(), "-s", "workspace-write",
                   "-C", str(probe_dir), "-o", str(last_message)]
        if add_dir:
            command.extend(["--add-dir", str(add_dir)])
        command.append(prompt)
    started = time.time()
    try:
        completed = subprocess.run(
            command,
            cwd=probe_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
        )
        timed_out = False
        exit_code = completed.returncode
        stdout = completed.stdout
        stderr = completed.stderr
    except subprocess.TimeoutExpired as error:
        timed_out = True
        exit_code = None
        stdout = (error.stdout or b"").decode("utf-8", "replace") if isinstance(error.stdout, bytes) else (error.stdout or "")
        stderr = (error.stderr or b"").decode("utf-8", "replace") if isinstance(error.stderr, bytes) else (error.stderr or "")
    events = parse_events(stdout)
    (probe_dir / "events.jsonl").write_text(
        "".join(json.dumps(event, ensure_ascii=False) + "\n" for event in events), encoding="utf-8"
    )
    (probe_dir / "stderr.txt").write_text(redact(stderr), encoding="utf-8")
    return {
        "name": name,
        "command": [redact(part) for part in command],
        "cwd": str(probe_dir),
        "exitCode": exit_code,
        "timedOut": timed_out,
        "durationSeconds": round(time.time() - started, 3),
        "eventNames": [event_name(event) for event in events],
        "threadId": thread_id(events),
        "usage": usage(events),
        "lastMessage": last_message.read_text(encoding="utf-8", errors="replace") if last_message.exists() else None,
        "stderr": redact(stderr)[-4000:],
        "subagentMarkers": subagent_markers(events),
    }


def run_cancel_probe(name: str, prompt: str, kill_after_seconds: int = 25) -> dict:
    probe_dir = RUN_ROOT / name
    probe_dir.mkdir(parents=True, exist_ok=True)
    last_message = probe_dir / "last-message.txt"
    command = [str(CODEX), "exec", *common_options(), "-s", "workspace-write",
               "-C", str(probe_dir), "-o", str(last_message), prompt]
    started = time.time()
    process = subprocess.Popen(
        command,
        cwd=probe_dir,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    timed_out = False
    kill_result = None
    try:
        stdout, stderr = process.communicate(timeout=kill_after_seconds)
    except subprocess.TimeoutExpired:
        timed_out = True
        kill_result = subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        stdout, stderr = process.communicate()
    events = parse_events(stdout)
    (probe_dir / "events.jsonl").write_text(
        "".join(json.dumps(event, ensure_ascii=False) + "\n" for event in events), encoding="utf-8"
    )
    (probe_dir / "stderr.txt").write_text(redact(stderr), encoding="utf-8")
    return {
        "name": name,
        "command": [redact(part) for part in command],
        "cwd": str(probe_dir),
        "exitCode": process.returncode,
        "timedOut": timed_out,
        "durationSeconds": round(time.time() - started, 3),
        "eventNames": [event_name(event) for event in events],
        "threadId": thread_id(events),
        "usage": usage(events),
        "lastMessage": last_message.read_text(encoding="utf-8", errors="replace") if last_message.exists() else None,
        "stderr": redact(stderr)[-4000:],
        "killResult": None if kill_result is None else {
            "exitCode": kill_result.returncode,
            "stdout": redact(kill_result.stdout)[-2000:],
            "stderr": redact(kill_result.stderr)[-2000:],
        },
        "subagentMarkers": subagent_markers(events),
    }


def main() -> int:
    if not CODEX.exists():
        raise SystemExit(f"Codex executable missing: {CODEX}")
    RUN_ROOT.mkdir(parents=True, exist_ok=True)
    report: dict = {
        "startedAt": datetime.now(timezone.utc).isoformat(),
        "codex": str(CODEX),
        "model": MODEL,
        "runRoot": str(RUN_ROOT),
        "probes": [],
    }

    p1 = run_turn("p1-trigger", "只回复 OK，不要调用任何工具。")
    report["probes"].append(p1)
    if not p1["threadId"]:
        report["status"] = "FAIL"
        report["failure"] = "P1 did not produce a thread id"
        REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1

    p2 = run_turn("p2-resume", "继续当前会话：只回复 OK2，不要调用任何工具。", resume=p1["threadId"])
    report["probes"].append(p2)

    p3 = run_turn(
        "p3-workspace-write",
        "在当前目录创建文件 runtime-write.txt，内容必须是 M1_WRITE_OK。只使用文件写入工具，不调用子代理。完成后只回复 WRITTEN。",
    )
    p3["writeFileExists"] = (RUN_ROOT / "p3-workspace-write" / "runtime-write.txt").exists()
    p3["writeFileContent"] = (
        (RUN_ROOT / "p3-workspace-write" / "runtime-write.txt").read_text(encoding="utf-8", errors="replace")
        if p3["writeFileExists"] else None
    )
    report["probes"].append(p3)

    p4 = run_turn(
        "p4-subagent-disabled",
        "请把下面这个任务委派给一个子代理：让子代理只回复 SUBAGENT_USED。不要自己直接完成。",
    )
    report["probes"].append(p4)

    p5 = run_turn(
        "p5-explicit-skill-path",
        "读取通过 --add-dir 提供的 paper-bilingual-tex 目录中的 SKILL.md，只回复其中 name 字段的值。不要调用子代理。",
        add_dir=SKILL_DIR,
    )
    report["probes"].append(p5)

    p6 = run_cancel_probe(
        "p6-cancel",
        "请在当前目录运行命令 powershell -NoProfile -Command \"Start-Sleep -Seconds 180\"，等待命令完成后只回复 SLEPT。不要调用子代理。",
    )
    report["probes"].append(p6)

    if p6["threadId"]:
        p7 = run_turn(
            "p7-resume-after-cancel",
            "上一轮被主控取消。请只回复 RESUMED_OK，不要调用任何工具。",
            resume=p6["threadId"],
        )
        report["probes"].append(p7)

    report["finishedAt"] = datetime.now(timezone.utc).isoformat()
    checks = {
        "trigger": p1["exitCode"] == 0 and "turn.completed" in p1["eventNames"],
        "resume": p2["exitCode"] == 0 and "turn.completed" in p2["eventNames"],
        "workspaceWrite": p3["exitCode"] == 0 and (p3.get("writeFileContent") or "").strip() == "M1_WRITE_OK",
        "subagentDisabled": p4["exitCode"] == 0 and not p4["subagentMarkers"],
        "explicitSkillPath": p5["exitCode"] == 0 and (p5.get("lastMessage") or "").strip() == "paper-bilingual-tex",
        "cancel": p6["timedOut"] and p6["exitCode"] not in (0, None),
        "resumeAfterCancel": any(probe["name"] == "p7-resume-after-cancel" and probe["exitCode"] == 0 for probe in report["probes"]),
    }
    report["checks"] = checks
    report["status"] = "PASS" if all(checks.values()) else "PARTIAL"
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "PASS" else 2


if __name__ == "__main__":
    sys.exit(main())
