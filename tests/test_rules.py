import dataclasses
import pathlib
import unittest

from yiustore.apk import ApkFacts
from yiustore.rules import App, check

KEY = "a" * 64
OTHER = "b" * 64
APP = App(id="org.example.app", name="Example", summary="A short line", description="Text",
          source="https://github.com/Ellosan/example", license="MIT", categories=["Tools"],
          signer=KEY, permissions={"android.permission.CAMERA": "Scans codes"})
GOOD = ApkFacts(
    path=pathlib.Path("example.apk"), app_id="org.example.app", version_code=5,
    version_name="1.5", signer=KEY, signer_name="CN=Someone", debuggable=False,
    permissions=frozenset({"android.permission.CAMERA"}), abis=frozenset({"arm64-v8a"}),
    trackers=frozenset(), size=1000, sha256="0" * 64)


def apk(**changes):
    return dataclasses.replace(GOOD, **changes)


class RulesTest(unittest.TestCase):
    def one(self, *texts, facts=GOOD, app=APP, previous=None, files=()):
        found = check(facts, app, previous, list(files))
        self.assertEqual(len(found), 1, found)
        for text in texts:
            self.assertIn(text, found[0])

    def test_good_app(self):
        self.assertEqual(check(GOOD, APP, None, ["README.md", "signing/README.md"]), [])
        self.assertEqual(check(GOOD, APP, apk(version_code=4), []), [])
        self.assertEqual(check(apk(abis=frozenset()), APP, None, []), [])

    def test_unknown_app(self):
        self.one("is not one of the Store's apps", "org.example.app", app=None)

    def test_unsigned(self):
        self.one("is not signed, or was changed after signing",
                 facts=apk(signer=None, signer_name=""))

    def test_debug_key(self):
        self.one("uses a debug key", facts=apk(signer_name="C=US, O=Android, CN=Android Debug"))

    def test_debug_build(self):
        self.one("is a debug build", facts=apk(debuggable=True))

    def test_key_not_confirmed(self):
        self.one("has no confirmed key", KEY, app=dataclasses.replace(APP, signer=None))

    def test_different_key(self):
        self.one(KEY, OTHER, facts=apk(signer=OTHER))

    def test_version_must_go_up(self):
        for old in (5, 6):
            with self.subTest(old=old):
                self.one("must be higher than", str(old), previous=apk(version_code=old))

    def test_only_the_phones_processor(self):
        self.one("x86_64", facts=apk(abis=frozenset({"arm64-v8a", "x86_64"})))
        self.one("arm64-v8a", facts=apk(abis=frozenset({"armeabi-v7a"})))

    def test_tracker(self):
        self.one("Google Firebase", facts=apk(trackers=frozenset({"Google Firebase"})))

    def test_unexplained_permission(self):
        self.one("android.permission.READ_SMS",
                 facts=apk(permissions=frozenset({"android.permission.READ_SMS"})))

    def test_androids_own_library_permission_is_ignored(self):
        name = "org.example.app.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION"
        self.assertEqual(check(apk(permissions=frozenset({name})), APP, None, []), [])

    def test_too_big(self):
        self.assertEqual(check(apk(size=100_000_000), APP, None, []), [])
        self.one("100 MB", facts=apk(size=100_000_001))

    def test_key_in_the_public_project(self):
        self.one("signing/release.jks", files=["signing/release.jks"])

    def test_every_fault_is_listed(self):
        found = check(apk(debuggable=True, size=100_000_001), APP, None, [])
        self.assertEqual(len(found), 2)

    def test_different_key_from_the_published_version(self):
        self.one("published version", KEY, OTHER, facts=apk(signer=OTHER),
                 app=dataclasses.replace(APP, signer=OTHER), previous=apk(version_code=4))


if __name__ == "__main__":
    unittest.main()
