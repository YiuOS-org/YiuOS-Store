"""Decides whether an app file may be listed in the Store."""

import dataclasses
import pathlib

ABI = "arm64-v8a"
MAX_SIZE = 100_000_000  # GitHub refuses bigger files
KEY_FILES = {".jks", ".keystore", ".p12", ".pfx", ".bks"}
LIBRARY_PERMISSION = "DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION"


@dataclasses.dataclass(frozen=True)
class App:
    id: str
    name: str
    summary: str
    description: str
    source: str
    license: str
    categories: list[str]
    signer: str | None
    permissions: dict[str, str]


def check(facts, app, previous, project_files):
    """Reasons to refuse the file, in plain words. Empty means it may be listed.

    `previous` is the newest version already published, or None."""
    file = facts.path.name
    if app is None:
        return [f"{file}: {facts.app_id} is not one of the Store's apps."]
    faults = []

    def fault(text):
        faults.append(f"{app.name}: {text}")

    if facts.signer is None:
        fault(f"{file} is not signed, or was changed after signing.")
    elif "CN=Android Debug" in facts.signer_name:
        fault(f"{file} uses a debug key. Make a release build with your own key.")
    elif app.signer is None:
        fault(f"has no confirmed key yet. This file's key is {facts.signer}. "
              "If that is your release key, add it to catalog.json.")
    elif facts.signer != app.signer:
        fault(f"{file} has a different key. Expected {app.signer}, found {facts.signer}. "
              "Phones would refuse this update.")
    elif previous and facts.signer != previous.signer:
        fault(f"{file} has a different key from the published version. "
              f"Expected {previous.signer}, found {facts.signer}. "
              "Phones would refuse this update.")
    if facts.debuggable:
        fault(f"{file} is a debug build. Make a release build.")
    if previous and facts.version_code <= previous.version_code:
        fault(f"version number {facts.version_code} must be higher than "
              f"{previous.version_code}, which is already published.")
    if facts.abis and ABI not in facts.abis:
        fault(f"{file} does not work on YiuOS phones. Use the {ABI} file.")
    elif extra := facts.abis - {ABI}:
        fault(f"{file} also contains code for {', '.join(sorted(extra))}. "
              f"Use the smaller {ABI} file.")
    if facts.trackers:
        fault(f"{file} contains {', '.join(sorted(facts.trackers))}.")
    for name in sorted(facts.permissions - set(app.permissions)):
        if name != f"{app.id}.{LIBRARY_PERMISSION}":
            fault(f"asks for {name}, which its Store page does not explain. "
                  "Add an explanation to catalog.json.")
    if facts.size > MAX_SIZE:
        fault(f"{file} is bigger than 100 MB, GitHub's limit for one file.")
    for name in project_files:
        if pathlib.PurePosixPath(name).suffix.lower() in KEY_FILES:
            fault(f"its public project contains a key file, {name}. "
                  "Anyone could sign a fake update with it.")
    return faults
