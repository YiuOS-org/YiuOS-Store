"""Builds, signs and checks the app list."""

import hashlib
import io
import json
import os
import pathlib
import re
import secrets
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile

from yiustore.catalog import write_metadata, yiu_json

ALIAS = "yiu"
KEEP = 2
MAX_TOTAL = 1_000_000_000  # GitHub Pages' limit
# The list's signature format, the same as F-Droid uses for its own list.
JAR_ANDROID = "23"


class ListError(Exception):
    """The list could not be made or trusted. The message is for the owner."""


def _run(command, password=None, **options):
    env = os.environ | {"LC_ALL": "C.UTF-8"}
    if password is not None:
        env["YIU_STORE_PASS"] = password
    return subprocess.run([str(part) for part in command], env=env,
                          capture_output=True, text=True, **options)


def create_key(folder):
    """Make the list key. Never replaces one: phones trust only the first."""
    folder = pathlib.Path(folder)
    if folder.exists() and any(folder.iterdir()):
        raise ListError(f"{folder} already has files in it. Nothing was changed.")
    folder.parent.mkdir(parents=True, exist_ok=True)
    # Made elsewhere first, so stopping halfway never leaves a key without its password.
    unfinished = pathlib.Path(tempfile.mkdtemp(prefix=".yiuos-key-", dir=folder.parent))
    try:
        fingerprint = _make_key(unfinished)
        unfinished.rename(folder)
    finally:
        shutil.rmtree(unfinished, ignore_errors=True)
    return fingerprint


def _make_key(folder):
    password = secrets.token_urlsafe(32)
    result = _run(["keytool", "-genkeypair", "-keystore", folder / "list.p12",
                   "-storetype", "PKCS12", "-alias", ALIAS, "-keyalg", "RSA",
                   "-keysize", "4096", "-validity", "10000",
                   "-storepass:env", "YIU_STORE_PASS", "-dname", "CN=Yiu Store"], password)
    if result.returncode:
        raise ListError("The list key could not be made. Is Java installed?")
    fingerprint = _fingerprint(folder, password)
    (folder / "password").write_text(password)
    (folder / "fingerprint").write_text(fingerprint)
    for path in folder.iterdir():
        path.chmod(0o600)
    return fingerprint


def _fingerprint(folder, password):
    with tempfile.TemporaryDirectory() as temporary:
        cert = pathlib.Path(temporary) / "cert"
        result = _run(["keytool", "-exportcert", "-keystore", folder / "list.p12",
                       "-alias", ALIAS, "-storepass:env", "YIU_STORE_PASS",
                       "-file", cert], password)
        if result.returncode:
            raise ListError(f"The list key could not be opened. Check the files in {folder}, "
                            "or copy them again from your backup.")
        return hashlib.sha256(cert.read_bytes()).hexdigest()


def open_key(folder):
    """The key's password and fingerprint."""
    folder = pathlib.Path(folder)
    if not (folder / "list.p12").is_file() or not (folder / "password").is_file():
        raise ListError(f"There is no list key in {folder}. Run setup first, "
                        "or copy the folder from your backup.")
    password = (folder / "password").read_text().strip()
    return password, _fingerprint(folder, password)


def newest(apks):
    """The versions to keep: the newest few of each app."""
    kept = []
    for app_id in sorted({facts.app_id for facts in apks}):
        versions = sorted((f for f in apks if f.app_id == app_id),
                          key=lambda f: f.version_code, reverse=True)
        kept += versions[:KEEP]
    return kept


def build(catalog, apks, key_folder, out, previous=None, media=None):
    """Make the signed list in `out`, which must not exist yet.

    `previous` is the list published before, so phones can fetch only changes.
    `media` holds pictures, as media/<app id>/en-US/phoneScreenshots/1.png."""
    out = pathlib.Path(out)
    password, fingerprint = open_key(key_folder)
    kept = newest(apks)
    with tempfile.TemporaryDirectory(dir=out.parent) as temporary:
        work = pathlib.Path(temporary)
        repo, metadata = work / "repo", work / "metadata"
        repo.mkdir()
        metadata.mkdir()
        last = 0
        if previous:
            old = previous / "repo" / "index-v2.json"
            last = json.loads(old.read_text("utf-8"))["repo"]["timestamp"]
            shutil.copyfile(old, repo / "index-v2.json")  # keeps the dates
            (work / "tmp").mkdir()  # lets phones fetch only what changed
            shutil.copyfile(old, work / "tmp" / f"repo_{last}.json")
        for facts in kept:
            shutil.copyfile(facts.path, repo / _file_name(facts))
        for app_id in {facts.app_id for facts in kept}:
            write_metadata(catalog.apps[app_id],
                           [f for f in kept if f.app_id == app_id], metadata)
            if media and (media / app_id).is_dir():
                shutil.copytree(media / app_id, metadata / app_id)
        config = work / "config.yml"
        config.write_text(json.dumps({
            "repo_url": catalog.address,
            "repo_name": "Yiu Store",
            "repo_description": "Apps by Ellosan for YiuOS and other Android phones.",
            "repo_keyalias": ALIAS,
            "keystore": str((pathlib.Path(key_folder) / "list.p12").resolve()),
            "keystorepass": {"env": "YIU_STORE_PASS"},
            "keypass": {"env": "YIU_STORE_PASS"},
            "archive_older": 0,
        }))
        config.chmod(0o600)
        result = _run([sys.executable, "-m", "fdroidserver", "update"], password, cwd=work)
        if result.returncode:
            detail = (result.stderr.strip().splitlines() or ["no details"])[-1]
            raise ListError(f"F-Droid's tool could not make the list: {detail}")
        timestamp = json.loads((repo / "entry.json").read_text())["timestamp"]
        if timestamp <= last:
            raise ListError("This PC's clock is behind the published list, so phones would "
                            "ignore the new one. Set the right date and time.")
        _sign_extra(repo, yiu_json(catalog, timestamp), key_folder, password)
        shutil.rmtree(repo / "status", ignore_errors=True)
        result = work / "result"
        result.mkdir()
        repo.rename(result / "repo")
        verify(result, kept, fingerprint)
        if sum(p.stat().st_size for p in result.rglob("*") if p.is_file()) > MAX_TOTAL:
            raise ListError("The list is bigger than 1 GB, GitHub's limit.")
        result.rename(out)


def _file_name(facts):
    return f"{facts.app_id}_{facts.version_code}.apk"


def _sign_extra(repo, data, key_folder, password):
    jar = repo / "yiu.jar"
    with zipfile.ZipFile(jar, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("yiu.json", data)
    result = _run(["apksigner", "sign", "--min-sdk-version", JAR_ANDROID,
                   "--max-sdk-version", "24", "--v1-signing-enabled", "true",
                   "--v2-signing-enabled", "false", "--v3-signing-enabled", "false",
                   "--v4-signing-enabled", "false",
                   "--ks", pathlib.Path(key_folder) / "list.p12", "--ks-key-alias", ALIAS,
                   "--ks-pass", "env:YIU_STORE_PASS", "--key-pass", "env:YIU_STORE_PASS",
                   jar], password)
    if result.returncode:
        raise ListError("The recommended apps could not be signed.")


def _plain_zip(data):
    """Whether every program reads the same content from this zip file.

    A zip file can hide a second one, so that the signature check sees one content and
    we read another. The files we make never have the parts that allow this."""
    end = len(data) - 22
    if end < 0 or data[end:end + 4] != b"PK\5\6" or data[-2:] != b"\0\0":
        return False
    size, start = struct.unpack_from("<II", data, end + 12)
    if start + size != end or data[:4] != b"PK\3\4" or data.count(b"PK\5\6") != 1:
        return False
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = archive.namelist()
    return len(names) == len(set(names))


def _signed_json(jar, name, fingerprint):
    try:
        data = jar.read_bytes()
        plain = _plain_zip(data)
    except (OSError, zipfile.BadZipFile) as error:
        raise ListError(f"{jar.name} is missing or damaged.") from error
    if not plain:
        raise ListError(f"{jar.name} was changed or damaged.")
    result = _run(["apksigner", "verify", "--print-certs", "--min-sdk-version", JAR_ANDROID,
                   "--max-sdk-version", JAR_ANDROID, jar])
    keys = re.findall(r"certificate SHA-256 digest: (\w{64})", result.stdout)
    if result.returncode or not keys:
        raise ListError(f"{jar.name} was changed or damaged.")
    if set(keys) != {fingerprint}:
        raise ListError(f"{jar.name} is not signed with your list key.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return json.loads(archive.read(name))
    except (KeyError, ValueError, zipfile.BadZipFile) as error:
        raise ListError(f"{jar.name} was changed or damaged.") from error


def verify(out, apks, fingerprint):
    """Check that the list is signed, complete, and matches its files exactly."""
    repo = pathlib.Path(out) / "repo"
    entry = _signed_json(repo / "entry.jar", "entry.json", fingerprint)
    _signed_json(repo / "yiu.jar", "yiu.json", fingerprint)
    listed = _listed(repo, entry)
    expected = {(f.app_id, f.version_code): f.sha256 for f in apks}
    for app_id, version in sorted(set(expected) - set(listed)):
        raise ListError(f"{app_id} version {version} is missing from the list. "
                        "Its key may not match catalog.json.")
    for app_id, version in sorted(set(listed) - set(expected)):
        raise ListError(f"{app_id} version {version} is in the list, but was not expected.")
    for key, digest in expected.items():
        if listed[key][1] != digest:
            raise ListError(f"{key[0]} version {key[1]} is not the expected file.")


def _listed(repo, entry):
    """What the list contains, after checking every file against it."""
    try:
        data = (repo / "index-v2.json").read_bytes()
        if hashlib.sha256(data).hexdigest() != entry["index"]["sha256"]:
            raise ListError("index-v2.json was changed or damaged.")
        found = {}
        for app_id, package in json.loads(data)["packages"].items():
            for version in package["versions"].values():
                name, digest = version["file"]["name"], version["file"]["sha256"]
                if not re.fullmatch(r"/[\w.-]+\.apk", name):
                    raise ListError(f"The list has an unexpected file name, {name}.")
                if hashlib.sha256((repo / name[1:]).read_bytes()).hexdigest() != digest:
                    raise ListError(f"{name[1:]} was changed or damaged.")
                found[app_id, version["manifest"]["versionCode"]] = (name[1:], digest)
        return found
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise ListError("The list is incomplete or damaged.") from error


def published(out, fingerprint):
    """The app files in a list that passes its checks, and when it was made."""
    repo = pathlib.Path(out) / "repo"
    entry = _signed_json(repo / "entry.jar", "entry.json", fingerprint)
    return [repo / name for name, _ in _listed(repo, entry).values()], entry["timestamp"]
