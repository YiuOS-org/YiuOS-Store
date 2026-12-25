import json
import pathlib
import tempfile
import unittest

import yaml

from tests.test_rules import APP, KEY, apk
from yiustore.catalog import CATALOG, CatalogError, load, write_metadata, yiu_json


class CatalogTest(unittest.TestCase):
    def setUp(self):
        self.catalog = load(CATALOG)

    def test_only_the_owners_four_apps(self):
        self.assertEqual(set(self.catalog.apps), {
            "com.scansfer.app", "com.pylo.yoinker", "com.premiumenglish.keyboard",
            "com.whatabrowser.wat.webview"})

    def test_recommended_apps(self):
        self.assertEqual([(r["id"], r["source"]) for r in self.catalog.recommended], [
            ("moe.shizuku.privileged.api", "izzy"), ("com.aurora.store", "fdroid"),
            ("com.termux", "fdroid"), ("com.hazel.android", "fdroid")])

    def test_aurora_warning(self):
        aurora = self.catalog.recommended[1]
        self.assertEqual(aurora["warning"], (
            "F-Droid warns that Aurora sends your app list and phone details to Google. "
            "This can be enough to recognise your phone."))

    def test_keys(self):
        keys = {app.id: app.signer for app in self.catalog.apps.values()}
        self.assertEqual(
            keys["com.scansfer.app"],
            "1807c730fd1b0a84c26f73c8e2d26317c0b3bc87e78539a76dd518d1cb19d952")
        for key in keys.values():
            if key is not None:
                self.assertRegex(key, r"^[0-9a-f]{64}$")

    def test_yoinker_says_it_updates_its_engine(self):
        self.assertIn("updates its download engine from the internet once a day",
                      self.catalog.apps["com.pylo.yoinker"].description)

    def test_every_permission_is_explained(self):
        for app in self.catalog.apps.values():
            for name, text in app.permissions.items():
                with self.subTest(app=app.name, permission=name):
                    self.assertTrue(text.strip())

    def test_metadata_file(self):
        with tempfile.TemporaryDirectory() as folder:
            out = pathlib.Path(folder)
            write_metadata(APP, [apk(version_code=4), apk(version_code=5)], out)
            data = yaml.safe_load((out / "org.example.app.yml").read_text())
        self.assertEqual(data["AllowedAPKSigningKeys"], KEY)
        self.assertEqual((data["CurrentVersionCode"], data["CurrentVersion"]), (5, "1.5"))
        self.assertEqual((data["Name"], data["Summary"]), ("Example", "A short line"))

    def test_signed_extra_file(self):
        data = json.loads(yiu_json(self.catalog, 5))
        self.assertEqual((data["version"], data["timestamp"]), (1, 5))
        self.assertEqual(data["recommended"], self.catalog.recommended)
        self.assertEqual(data["permissions"]["com.scansfer.app"],
                         {"android.permission.CAMERA": "Reads the codes on the other phone"})
        self.assertEqual(set(data), {"version", "timestamp", "recommended", "permissions"})

    def test_mistake_in_the_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "catalog.json"
            text = CATALOG.read_text("utf-8")
            for broken in (text.replace('",\n', '"\n', 1), text.replace('"name"', '"nmae"', 1)):
                path.write_text(broken)
                with self.assertRaisesRegex(CatalogError, "catalog.json"):
                    load(path)


if __name__ == "__main__":
    unittest.main()
