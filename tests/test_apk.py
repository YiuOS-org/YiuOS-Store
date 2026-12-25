import pathlib
import tempfile
import unittest
import zipfile

from tests.samples import sample, signed
from yiustore.apk import ApkError, defined_classes, find_trackers, inspect

KEY = "32a23624c201b949f085996ba5ed53d40f703aca4989476949cae891022e0ed6"


class InspectTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = pathlib.Path(folder.name)

    def test_reads_a_real_app(self):
        f = inspect(sample("repo/com.politedroid_6.apk"))
        self.assertEqual((f.app_id, f.version_code, f.version_name),
                         ("com.politedroid", 6, "1.5"))
        self.assertEqual(f.signer, KEY)
        self.assertEqual(f.permissions, {
            "android.permission.READ_CALENDAR",
            "android.permission.RECEIVE_BOOT_COMPLETED"})
        self.assertEqual((f.abis, f.trackers, f.debuggable),
                         (frozenset(), frozenset(), False))
        self.assertEqual(f.size, 16578)
        self.assertEqual(
            f.sha256, "70c2f776a2bac38a58a7d521f96ee0414c6f0fb1de973c3ca8b10862a009247d")

    def test_unsigned_has_no_signer(self):
        self.assertIsNone(inspect(sample("urzip-release-unsigned.apk")).signer)

    def test_changed_after_signing_has_no_signer(self):
        self.assertIsNone(inspect(sample("urzip-badsig.apk")).signer)

    def test_reads_the_certificate_name(self):
        f = inspect(signed("minimal_targetsdk_30_unsigned.apk",
                           "CN=Android Debug,O=Android,C=US", self.tmp / "a.apk"))
        self.assertIn("CN=Android Debug", f.signer_name)
        self.assertEqual(len(f.signer), 64)

    def test_not_an_app(self):
        (self.tmp / "x.apk").write_text("hello")
        with self.assertRaises(ApkError):
            inspect(self.tmp / "x.apk")

    def test_missing_file(self):
        with self.assertRaises(ApkError):
            inspect(self.tmp / "missing.apk")

    def test_only_classes_inside_the_app_count(self):
        with zipfile.ZipFile(sample("repo/com.politedroid_6.apk")) as apk:
            names = set(defined_classes(apk.read("classes.dex")))
        self.assertIn("Lcom/politedroid/PoliteDroid;", names)
        self.assertNotIn("Landroid/app/Activity;", names)

    def test_finds_trackers_by_class_name(self):
        self.assertEqual(
            find_trackers(["Lcom/google/firebase/analytics/A;", "Lcom/example/B;"]),
            {"Google Firebase"})
        self.assertEqual(
            find_trackers(["Lcom/google/zxing/A;", "Lcom/google/android/material/B;",
                           "Lcom/facebookish/C;"]), set())

    def test_permissions_asked_for_only_on_newer_android(self):
        f = inspect(sample("repo/duplicate.permisssions_9999999.apk"))
        self.assertIn("android.permission.REQUEST_INSTALL_PACKAGES", f.permissions)


if __name__ == "__main__":
    unittest.main()
