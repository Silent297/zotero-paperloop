"""Register the PaperLoop XPI in the isolated M0 Zotero profile only.

This never reads or writes the user's default Zotero profile. It mirrors the
addon-manager entry shape used by a local install-from-file extension and keeps
the XPI inside integration/zotero-m0/profile/extensions/.

Two invariants of the Zotero 10 add-on manager decide whether a pre-registered
add-on survives a restart (verified against `C:/Program Files/Zotero/omni.ja`,
Zotero 10.0.10 / Gecko 140.17.0):

1. `ExtensionData.parseManifest()` (Zotero patch) rejects any extension whose
   manifest lacks `applications.zotero.id`, `applications.zotero.update_url`
   or `applications.zotero.strict_max_version`. A rejected manifest makes
   `loadManifest()` throw, and `XPIDatabaseReconcile.addMetadata()` /
   `updateMetadata()` respond by *uninstalling* the add-on: the XPI is deleted
   and the registry entry is dropped, so `extensions.json` is rewritten as
   `{"schemaVersion":37,"addons":[]}`. `update_url` must be https, otherwise
   `providesUpdatesSecurely` is false and the add-on ends up appDisabled.
2. `XPIDatabaseReconcile.updateExistingAddon()` re-reads the manifest whenever
   `entry.updateDate != XPIState.mtime` (the XPI's on-disk mtime in ms). Real
   installs therefore always store `updateDate == file mtime`; this script does
   the same so the first start does not treat the file as "modified".

Usage:
    python integration/install_isolated_plugin.py            # install / re-install
    python integration/install_isolated_plugin.py --verify   # check after a Zotero run
    python integration/install_isolated_plugin.py --force    # skip the running-Zotero guard
"""
from __future__ import annotations

import json
import shutil
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "integration/zotero-m0/profile"
MANIFEST_PATH = ROOT / "plugin/manifest.json"
REGISTRY = PROFILE / "extensions.json"
LOCK = PROFILE / "parent.lock"
SCHEMA_VERSION = 37

# Zotero 10's patched ExtensionData.parseManifest() requires exactly these.
REQUIRED_ZOTERO_KEYS = ("id", "update_url", "strict_max_version")


def as_file_uri(path: Path) -> str:
    # nsIFileURL keeps "@" raw; Path.as_uri() percent-encodes it, so normalise to the
    # exact rootURI shape the add-on manager writes for installed add-ons.
    return path.as_uri().replace("%40", "@")


def load_manifest() -> dict:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    zotero = manifest.get("applications", {}).get("zotero", {})
    missing = [key for key in REQUIRED_ZOTERO_KEYS if not zotero.get(key)]
    if missing:
        raise SystemExit(
            "plugin/manifest.json is rejected by Zotero 10: applications.zotero is missing "
            f"{', '.join(missing)}. Zotero's ExtensionData.parseManifest() raises a manifest "
            "error for these, and the add-on manager then uninstalls the XPI."
        )
    if not str(zotero["update_url"]).startswith("https:"):
        raise SystemExit(
            "applications.zotero.update_url must be https, otherwise the add-on is appDisabled "
            "(AddonInternal.providesUpdatesSecurely)."
        )
    return manifest


def refuse_if_zotero_running(force: bool) -> None:
    if force or not LOCK.exists():
        return
    try:
        with LOCK.open("r+b"):
            pass
    except PermissionError:
        raise SystemExit(
            f"{LOCK} is held by a running Zotero instance. Stop that process first (the parent "
            "agent owns process control) or re-run with --force; otherwise Zotero overwrites "
            "extensions.json on exit and the registration is lost."
        ) from None
    except OSError:
        # Stale lock file: nothing holds it, proceed.
        return


def read_registry() -> dict:
    if not REGISTRY.exists():
        return {"schemaVersion": SCHEMA_VERSION, "addons": []}
    return json.loads(REGISTRY.read_text(encoding="utf-8"))


def write_registry(registry: dict) -> None:
    registry["schemaVersion"] = SCHEMA_VERSION
    temporary = REGISTRY.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(registry, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    temporary.replace(REGISTRY)


def install(force: bool) -> int:
    manifest = load_manifest()
    zotero_manifest = manifest["applications"]["zotero"]
    addon_id = zotero_manifest["id"]
    source = ROOT / "plugin/dist" / f"paperloop-{manifest['version']}.xpi"
    if not source.exists():
        raise SystemExit(f"missing XPI: {source} (run `npm run build:xpi` in plugin/ first)")

    refuse_if_zotero_running(force)

    target = PROFILE / "extensions" / f"{addon_id}.xpi"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    # nsIFile.lastModifiedTime (XPIState.mtime) is milliseconds since the epoch.
    mtime_ms = target.stat().st_mtime_ns // 1_000_000

    registry = read_registry()
    previous = next(
        (entry for entry in registry.get("addons", []) if entry.get("id") == addon_id),
        None,
    )
    addons = [entry for entry in registry.get("addons", []) if entry.get("id") != addon_id]
    native_path = str(target)
    addons.append(
        {
            "id": addon_id,
            "syncGUID": (previous or {}).get("syncGUID") or "{" + str(uuid.uuid4()) + "}",
            "version": manifest["version"],
            "type": "extension",
            "loader": None,
            "updateURL": zotero_manifest.get("update_url"),
            "installOrigins": None,
            "manifestVersion": manifest["manifest_version"],
            "optionsURL": None,
            "optionsType": None,
            "optionsBrowserStyle": True,
            "aboutURL": None,
            "defaultLocale": {
                "name": manifest["name"],
                "description": manifest["description"],
                "creator": manifest.get("author"),
                "homepageURL": None,
                "developers": None,
                "translators": None,
                "contributors": None,
            },
            "visible": True,
            "active": True,
            "userDisabled": False,
            "appDisabled": False,
            "embedderDisabled": False,
            "installDate": (previous or {}).get("installDate") or mtime_ms,
            # Must equal the XPI mtime, otherwise the add-on manager re-reads the manifest.
            "updateDate": mtime_ms,
            "applyBackgroundUpdates": 1,
            "path": native_path,
            "skinnable": False,
            "sourceURI": as_file_uri(source),
            "releaseNotesURI": None,
            "softDisabled": False,
            "foreignInstall": False,
            "strictCompatibility": True,
            "locales": [],
            "targetApplications": [
                {
                    "id": "zotero@zotero.org",
                    "minVersion": zotero_manifest["strict_min_version"],
                    "maxVersion": zotero_manifest["strict_max_version"],
                }
            ],
            "targetPlatforms": [],
            "signedState": 0,
            "signedTypes": [],
            "signedDate": None,
            "seen": True,
            "dependencies": [],
            "incognito": "spanning",
            "userPermissions": {"permissions": [], "origins": [], "data_collection": []},
            "optionalPermissions": {"permissions": [], "origins": [], "data_collection": []},
            "requestedPermissions": {"permissions": [], "origins": [], "data_collection": []},
            "icons": manifest.get("icons", {}),
            "iconURL": None,
            "blocklistAttentionDismissed": False,
            "blocklistState": 0,
            "blocklistURL": None,
            "startupData": None,
            "hidden": False,
            "installTelemetryInfo": {"source": "about:addons", "method": "install-from-file"},
            "recommendationState": None,
            "rootURI": "jar:" + as_file_uri(target) + "!/",
            "location": "app-profile",
        }
    )
    registry["addons"] = addons
    write_registry(registry)

    print(
        json.dumps(
            {
                "status": "INSTALLED",
                "id": addon_id,
                "path": native_path,
                "bytes": target.stat().st_size,
                "updateDate": mtime_ms,
                "updateURL": zotero_manifest.get("update_url"),
            }
        )
    )
    return 0


def verify() -> int:
    manifest = load_manifest()
    addon_id = manifest["applications"]["zotero"]["id"]
    target = PROFILE / "extensions" / f"{addon_id}.xpi"
    registry = read_registry()
    entry = next(
        (item for item in registry.get("addons", []) if item.get("id") == addon_id),
        None,
    )
    problems = []
    if not target.exists():
        problems.append(f"XPI missing: {target}")
    if entry is None:
        problems.append(f"no {addon_id} entry in {REGISTRY}")
    else:
        if entry.get("visible") is not True or entry.get("active") is not True:
            problems.append("entry is not visible+active")
        if entry.get("userDisabled") or entry.get("appDisabled"):
            problems.append("entry is disabled")
        if target.exists():
            mtime_ms = target.stat().st_mtime_ns // 1_000_000
            if entry.get("updateDate") != mtime_ms:
                problems.append(
                    f"updateDate {entry.get('updateDate')} != XPI mtime {mtime_ms} "
                    "(next start re-reads the manifest)"
                )
    report = {
        "status": "OK" if not problems else "BROKEN",
        "id": addon_id,
        "xpi": str(target),
        "registry": str(REGISTRY),
        "addonCount": len(registry.get("addons", [])),
        "problems": problems,
    }
    print(json.dumps(report, ensure_ascii=False))
    return 0 if not problems else 1


def main(argv: list[str]) -> int:
    if "--verify" in argv:
        return verify()
    return install(force="--force" in argv)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
