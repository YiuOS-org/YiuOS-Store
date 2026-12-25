"""Reads the facts the Store needs from an app file."""

import dataclasses
import hashlib
import pathlib
import re
import struct
import subprocess

from androguard.core.apk import APK
from loguru import logger

logger.disable("androguard")

TRACKERS = {
    "com/google/firebase": "Google Firebase",
    "com/google/android/gms": "Google Play services",
    "com/google/android/play": "Google Play",
    "com/google/mlkit": "Google ML Kit",
    "com/crashlytics": "Crashlytics",
    "com/facebook": "Facebook",
    "com/appsflyer": "AppsFlyer",
    "com/adjust/sdk": "Adjust",
    "com/amplitude": "Amplitude",
    "com/applovin": "AppLovin",
    "com/flurry": "Flurry",
    "com/mixpanel": "Mixpanel",
    "com/onesignal": "OneSignal",
    "com/unity3d/ads": "Unity Ads",
    "io/sentry": "Sentry",
}


class ApkError(Exception):
    """The file cannot be read as an Android app."""


@dataclasses.dataclass(frozen=True)
class ApkFacts:
    path: pathlib.Path
    app_id: str
    version_code: int
    version_name: str
    signer: str | None
    signer_name: str
    debuggable: bool
    permissions: frozenset[str]
    abis: frozenset[str]
    trackers: frozenset[str]
    size: int
    sha256: str


def find_trackers(classes):
    found = set()
    for name in classes:
        for prefix, label in TRACKERS.items():
            if name.startswith(f"L{prefix}/"):
                found.add(label)
    return found


def defined_classes(dex):
    """Names of the classes a dex file contains, not the ones it only mentions.

    Read directly because androguard's full reading takes minutes for a big app."""
    def number(at):
        return struct.unpack_from("<I", dex, at)[0]

    strings, types = number(60), number(68)
    for i in range(number(96)):
        type_index = number(number(100) + 32 * i)
        start = number(strings + 4 * number(types + 4 * type_index))
        while dex[start] & 0x80:  # skip the length, stored seven bits per byte
            start += 1
        start += 1
        yield dex[start:dex.index(0, start)].decode("utf-8", "replace")


def _newer_permissions(apk):
    """Permissions asked for only on Android 6 and newer, which androguard leaves out."""
    name = "{http://schemas.android.com/apk/res/android}name"
    manifest = apk.get_android_manifest_xml()
    return frozenset(item.get(name) for tag in ("uses-permission-sdk-23", "uses-permission-sdk-m")
                     for item in manifest.iter(tag) if item.get(name))


def _signer(path):
    """The certificate's SHA-256 and name, or None if the signature is not valid.

    29 is Android 10, the oldest version YiuOS runs on."""
    result = subprocess.run(
        ["apksigner", "verify", "--print-certs", "--min-sdk-version", "29", str(path)],
        capture_output=True, text=True)
    if result.returncode:
        return None, ""
    keys = re.findall(r"^Signer #\d+ certificate SHA-256 digest: (\w{64})$",
                      result.stdout, re.M)
    names = re.findall(r"^Signer #\d+ certificate DN: (.*)$", result.stdout, re.M)
    if len(keys) != 1:
        return None, ""
    return keys[0].lower(), names[0]


def inspect(path):
    path = pathlib.Path(path)
    try:
        data = path.read_bytes()
        apk = APK(str(path))
        files = list(apk.get_files())
        classes = [name for dex in apk.get_all_dex() for name in defined_classes(dex)]
        debug = {apk.get_attribute_value("application", key)
                 for key in ("debuggable", "testOnly")}
        facts = dict(
            app_id=apk.get_package(),
            version_code=int(apk.get_androidversion_code()),
            version_name=apk.get_androidversion_name() or "",
            permissions=frozenset(apk.get_permissions()) | _newer_permissions(apk))
    except OSError as error:
        raise ApkError(f"{path.name} cannot be read: {error.strerror}") from error
    except Exception as error:  # androguard raises many kinds for a broken file
        raise ApkError(f"{path.name} is not a working Android app file") from error
    if not facts["app_id"]:
        raise ApkError(f"{path.name} is not a working Android app file")
    signer, signer_name = _signer(path)
    return ApkFacts(
        path=path, signer=signer, signer_name=signer_name,
        debuggable="true" in debug,
        abis=frozenset(m[1] for f in files if (m := re.match(r"lib/([^/]+)/.", f))),
        trackers=frozenset(find_trackers(classes)),
        size=len(data), sha256=hashlib.sha256(data).hexdigest(), **facts)
