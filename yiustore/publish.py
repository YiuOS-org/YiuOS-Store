"""The Store publishing command: setup, check and publish."""

import argparse
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

from yiustore.apk import ApkError, inspect
from yiustore.build_list import (ListError, build, create_key, newest, open_key,
                                 published, verify)
from yiustore.catalog import CATALOG, load
from yiustore.rules import check

BRANCH = "gh-pages"
MEDIA = CATALOG.parent / "media"


def key_folder():
    return pathlib.Path(os.environ.get("YIU_STORE_KEYS")
                        or pathlib.Path.home() / ".yiuos-store")


def _git(*args, cwd=None):
    return subprocess.run(
        ["git", *map(str, args)], cwd=cwd, capture_output=True, text=True,
        env=os.environ | {"GIT_TERMINAL_PROMPT": os.environ.get("GIT_TERMINAL_PROMPT", "1")})


def _project_files(app, projects):
    """Files in the app's own public project, or None if it is not on this PC."""
    folder = projects / app.source.rstrip("/").rsplit("/", 1)[-1] if projects else None
    if not folder or not folder.is_dir():
        return None
    result = _git("ls-files", cwd=folder)
    return result.stdout.splitlines() if result.returncode == 0 else None


def examine(catalog, paths, current, projects):
    """Read and check the files. Returns their facts and every reason to refuse."""
    facts, faults, notes = [], [], []
    for path in paths:
        try:
            facts.append(inspect(path))
        except ApkError as error:
            faults.append(str(error))
    latest = dict(current)
    for apk in sorted(facts, key=lambda f: f.version_code):
        app = catalog.apps.get(apk.app_id)
        files = _project_files(app, projects) if app else []
        if files is None:
            notes.append(f"{app.name}: its public project was not checked for key files. "
                         "Use --projects with the folder that holds it.")
        faults += check(apk, app, latest.get(apk.app_id), files or [])
        latest[apk.app_id] = apk
    return facts, faults, notes


def changes(catalog, facts, current):
    lines = []
    for apk in newest(facts):
        app, old = catalog.apps[apk.app_id], current.get(apk.app_id)
        if old is None:
            lines.append(f"{app.name}: new, version {apk.version_name}")
            continue
        lines.append(f"{app.name}: {old.version_name} to {apk.version_name}")
        lines += [f"  Now also asks for {name}"
                  for name in sorted(apk.permissions - old.permissions)]
    return lines or ["No new app files. Texts and recommended apps will be refreshed."]


def _download(remote, folder):
    """Fetch what is published now. Returns its commit, or "" if there is nothing."""
    heads = _git("ls-remote", "--heads", remote, BRANCH)
    if heads.returncode:
        raise ListError(f"{remote} could not be reached. Check the internet connection "
                        "and that you are signed in to GitHub.")
    if not heads.stdout.strip():
        return ""
    if _git("clone", "-q", "--depth", "1", "-b", BRANCH, remote, folder).returncode:
        raise ListError("The published list could not be downloaded.")
    return _git("rev-parse", "HEAD", cwd=folder).stdout.strip()


def _upload(site, remote, old_commit):
    (site / ".nojekyll").touch()
    who = ("-c", "user.name=Yiu Store", "-c", "user.email=store@yiuos.invalid",
           "-c", "commit.gpgsign=false")
    for command in (("init", "-q", "-b", BRANCH), ("add", "-A", "-f"),
                    (*who, "commit", "-q", "-m", "Publish the Store list")):
        result = _git(*command, cwd=site)
        if result.returncode:
            raise ListError(f"Git could not prepare the upload: {result.stderr.strip()}")
    # Refuses to replace anything except the commit that was read above.
    result = _git("push", "-q", f"--force-with-lease=refs/heads/{BRANCH}:{old_commit}",
                  remote, f"HEAD:refs/heads/{BRANCH}", cwd=site)
    if result.returncode:
        raise ListError("GitHub did not accept the upload. Someone may have published at the "
                        f"same time. Run it again.\n{result.stderr.strip()}")


def _publish(args, catalog, ask):
    keys = key_folder()
    _, fingerprint = open_key(keys)
    remote = args.remote or catalog.remote
    with tempfile.TemporaryDirectory() as temporary:
        work = pathlib.Path(temporary)
        print("Reading the published list...")
        commit = _download(remote, work / "old")
        old, previous = [], None
        if commit:
            previous = work / "old/fdroid"
            try:
                old = [inspect(path) for path in published(previous, fingerprint)]
                verify(previous, old, fingerprint)
            except (ListError, ApkError) as error:
                raise ListError("The published list does not pass its checks: "
                                f"{error}") from error
        current = {apk.app_id: apk for apk in sorted(old, key=lambda f: f.version_code)}
        facts, faults, notes = examine(catalog, args.files, current, args.projects)
        if faults:
            raise ListError("\n".join(faults))
        unlisted = sorted(set(current) - set(catalog.apps))
        keep = [apk for apk in old if apk.app_id in catalog.apps]
        if not facts and not keep:
            raise ListError("There is nothing to publish. Give at least one app file.")
        build(catalog, keep + facts, keys, work / "fdroid", previous=previous, media=MEDIA)
        print(*notes, *changes(catalog, facts, current),
              *(f"{app_id}: will be removed from the list" for app_id in unlisted), sep="\n")
        if ask("Publish this? [y/N] ").strip().lower() != "y":
            raise ListError("You did not answer y.")
        site = work / "site"
        site.mkdir()
        shutil.move(work / "fdroid", site / "fdroid")
        _upload(site, remote, commit)
    print(f"Published. Address: {catalog.address}\nFingerprint: {fingerprint}")
    return 0


def _check(args, catalog, _ask):
    facts, faults, notes = examine(catalog, args.files, {}, args.projects)
    print(*faults, *notes, sep="\n")
    if faults:
        return 1
    for apk in facts:
        print(f"{catalog.apps[apk.app_id].name} {apk.version_name}: ready")
    return 0


def _setup(_args, _catalog, _ask):
    folder = key_folder()
    fingerprint = create_key(folder)
    print(f"The list key is in {folder}.\nFingerprint: {fingerprint}\n\n"
          "Make a backup now: copy that whole folder to a second safe place, such as a USB "
          "stick.\nIf you lose it, every phone needs a new YiuOS version to get updates. "
          "Never share it or put it on GitHub.")
    return 0


def main(argv, ask=input):
    parser = argparse.ArgumentParser(prog="yiustore", description=__doc__)
    commands = parser.add_subparsers(required=True)
    commands.add_parser("setup", help="make the list key, once").set_defaults(run=_setup)
    for name, run, files, text in (
            ("check", _check, "+", "check app files without publishing"),
            ("publish", _publish, "*", "check, show the changes, ask, and publish")):
        command = commands.add_parser(name, help=text)
        command.add_argument("files", nargs=files, type=pathlib.Path, metavar="FILE")
        command.add_argument("--projects", type=pathlib.Path, metavar="FOLDER",
                             help="folder that holds the apps' source projects")
        command.set_defaults(run=run, remote=None)
        if name == "publish":
            command.add_argument("--remote", help="publish somewhere else, for testing")
    args = parser.parse_args(argv)
    try:
        return args.run(args, load(), ask)
    except ListError as error:
        print(error)
    except KeyboardInterrupt:
        print("\nStopped. Run it again if you still want to continue.")
        return 1
    if args.run is _publish:
        print("Nothing was published.")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
