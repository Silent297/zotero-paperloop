"""Set PaperLoop plugin preferences in an isolated Zotero profile (idempotent).

Used for M2-0.6: point the plugin at the Worker's real FileBridge root, switch the
reader to the real Zotero adapter, and arm the one-shot M2 gate probe. Must run
while that Zotero instance is stopped, because Zotero rewrites prefs.js on exit.
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path


def escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    profile = Path(sys.argv[1]).resolve()
    values = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
    prefs = profile / "prefs.js"
    if not prefs.is_file():
        print(f"missing prefs.js in {profile}", file=sys.stderr)
        return 1
    lines = prefs.read_text(encoding="utf-8", errors="replace").splitlines()
    keys = {f'user_pref("{name}"' for name in values}
    kept = [line for line in lines if not any(line.startswith(key) for key in keys)]
    added = []
    for name, value in values.items():
        if isinstance(value, bool):
            literal = "true" if value else "false"
        elif isinstance(value, (int, float)):
            literal = str(value)
        else:
            literal = f'"{escape(str(value))}"'
        added.append(f'user_pref("paperloop.{name}", {literal});')
    shutil.copyfile(prefs, prefs.with_suffix(".js.bak"))
    prefs.write_text("\n".join(kept + added) + "\n", encoding="utf-8")
    print(json.dumps({"profile": str(profile), "set": sorted(values), "backup": str(prefs.with_suffix('.js.bak'))},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
