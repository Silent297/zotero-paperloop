"""Register the built PaperLoop XPI in the isolated Zotero profile (idempotent).

Zotero no longer scans ``extensions/`` for new XPIs, so a rebuilt plugin must be
registered like an installed add-on: the XPI is copied to
``extensions/paperloop@local.xpi`` and one ``extensions.json`` entry points at it.
"""
from __future__ import annotations

import json
import shutil
import sys
import time
from pathlib import Path

INSTANCE = Path(sys.argv[1] if len(sys.argv) > 1 else "integration/zotero-m1").resolve()
XPI = Path("plugin/dist/paperloop-0.0.0.xpi").resolve()
PROFILE = INSTANCE / "profile"


def main() -> int:
    if not (PROFILE / "user.js").is_file():
        print(f"not an isolated profile: {PROFILE}", file=sys.stderr)
        return 1
    extensions = PROFILE / "extensions"
    extensions.mkdir(parents=True, exist_ok=True)
    target = extensions / "paperloop@local.xpi"
    shutil.copyfile(XPI, target)
    stamp = int(time.time() * 1000)
    reference = Path("integration/zotero-m0/profile/extensions.json")
    entry: dict = {}
    if reference.is_file():
        earlier = json.loads(reference.read_text(encoding="utf-8"))
        match = next((item for item in earlier.get("addons", [])
                      if item.get("id") == "paperloop@local"), None)
        if match:
            entry = json.loads(json.dumps(match))  # clone every field the provider wrote
    entry.update({
        "version": "0.0.0", "active": True, "userDisabled": False, "appDisabled": False,
        "embedderDisabled": False, "installDate": stamp, "updateDate": stamp,
        "path": str(target),
        "rootURI": target.as_uri().replace("file:///", "jar:file:///") + "!/",
        "sourceURI": XPI.as_uri(),
    })
    entry.setdefault("id", "paperloop@local")
    entry.setdefault("type", "extension")
    registry = PROFILE / "extensions.json"
    data = json.loads(registry.read_text(encoding="utf-8")) if registry.is_file() else {}
    data["schemaVersion"] = data.get("schemaVersion", 35)
    data["addons"] = [item for item in data.get("addons", []) if item.get("id") != entry["id"]] + [entry]
    registry.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"profile": str(PROFILE), "xpi": str(target),
                      "rootURI": entry["rootURI"], "addons": [a["id"] for a in data["addons"]]},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
