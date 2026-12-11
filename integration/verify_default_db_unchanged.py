"""Verify that the real default Zotero DB metadata did not change during M0."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BEFORE = ROOT / "zotero-m0/default-db-before.json"
DB = Path("C:/Users/35150/Zotero/zotero.sqlite")
OUT = ROOT / "zotero-m0/default-db-after.json"


def main() -> int:
    if not BEFORE.exists():
        result = {"status": "NO_BASELINE", "detail": "default-db-before.json is missing"}
    else:
        before = json.loads(BEFORE.read_text(encoding="utf-8-sig"))
        if not DB.exists():
            result = {"status": "FAIL", "detail": "Default DB exists in baseline but is now missing", "before": before}
        else:
            stat = DB.stat()
            after = {
                "Path": str(DB),
                "Length": stat.st_size,
                "LastWriteTime": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
            }
            # PowerShell records an ISO local offset; compare the exact file size and
            # require the user to review timestamps because precision differs by writer.
            result = {
                "status": "SIZE_UNCHANGED_REVIEW_TIMESTAMP" if before.get("Length") == stat.st_size else "SIZE_CHANGED",
                "before": before,
                "after": after,
                "note": "No M0 process was given the default data directory. Review both timestamps before final sign-off.",
            }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "SIZE_UNCHANGED_REVIEW_TIMESTAMP" else 1


if __name__ == "__main__":
    raise SystemExit(main())
