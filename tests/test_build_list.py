import contextlib
import dataclasses
import io
import json
import pathlib
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from unittest import mock

from tests.samples import sample
from yiustore.apk import inspect
from yiustore.build_list import ListError, build, create_key, verify
from yiustore.catalog import Catalog
from yiustore.rules import App

KEY = "32a23624c201b949f085996ba5ed53d40f703aca4989476949cae891022e0ed6"
APP = App(id="com.politedroid", name="Polite Droid", summary="Calendar tool",
          description="Text", source="https://example.org/polite", license="GPL-3.0-only",
          categories=["Time"], signer=KEY, permissions={
              "android.permission.READ_CALENDAR": "Reads your calendar",
              "android.permission.RECEIVE_BOOT_COMPLETED": "Starts after a restart",
              "android.permission.READ_EXTERNAL_STORAGE": "Older versions",
              "android.permission.WRITE_EXTERNAL_STORAGE": "Older versions",
              "android.permission.READ_PHONE_STATE": "Older versions"})
CATALOG = Catalog(address="https://example.org/fdroid/repo", remote="",
                  apps={APP.id: APP}, recommended=[{"id": "com.termux", "source": "fdroid"}])


def polite(version):
    return inspect(sample(f"repo/com.politedroid_{version}.apk"))


class KeyTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.keys = pathlib.Path(folder.name) / "keys"

    def test_key_files_are_private(self):
        fingerprint = create_key(self.keys)
        self.assertRegex(fingerprint, r"^[0-9a-f]{64}$")
        self.assertEqual({p.name for p in self.keys.iterdir()},
                         {"list.p12", "password", "fingerprint"})
        self.assertEqual(self.keys.stat().st_mode & 0o777, 0o700)
        for path in self.keys.iterdir():
            self.assertEqual(path.stat().st_mode & 0o777, 0o600, path.name)

    def test_password_is_not_in_a_command_line(self):
        commands = []

        def run(command, **options):
            commands.append(command)
            return real(command, **options)
        real = subprocess.run
        with mock.patch("yiustore.build_list.subprocess.run", run):
            create_key(self.keys)
            build(CATALOG, [polite(6)], self.keys, self.keys.parent / "out")
        password = (self.keys / "password").read_text()
        self.assertGreater(len(commands), 4)
        self.assertFalse([c for c in commands for part in c if password in part])

    def test_stopped_while_making_the_key(self):
        with mock.patch("yiustore.build_list._fingerprint", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                create_key(self.keys)
        self.assertEqual(list(self.keys.parent.iterdir()), [])
        create_key(self.keys)

    def test_never_replaces_a_key(self):
        create_key(self.keys)
        before = {p.name: p.read_bytes() for p in self.keys.iterdir()}
        with self.assertRaises(ListError):
            create_key(self.keys)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.keys.iterdir()})


class BuildTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.base = pathlib.Path(folder.name)
        cls.keys = cls.base / "keys"
        cls.fingerprint = create_key(cls.keys)
        cls.good = cls.base / "good"
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            build(CATALOG, [polite(4), polite(6), polite(5)], cls.keys, cls.good)
        cls.output = output.getvalue()

    def copy(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return pathlib.Path(shutil.copytree(self.good, pathlib.Path(folder.name) / "out"))

    def test_keeps_the_newest_two_versions(self):
        verify(self.good, [polite(5), polite(6)], self.fingerprint)
        self.assertEqual({p.name for p in (self.good / "repo").glob("*.apk")},
                         {"com.politedroid_5.apk", "com.politedroid_6.apk"})
        index = json.loads((self.good / "repo/index-v2.json").read_text())
        versions = index["packages"]["com.politedroid"]["versions"].values()
        self.assertEqual({v["manifest"]["versionCode"] for v in versions}, {5, 6})
        self.assertEqual(index["repo"]["address"], "https://example.org/fdroid/repo")

    def test_extra_file_is_signed(self):
        with zipfile.ZipFile(self.good / "repo/yiu.jar") as jar:
            data = json.loads(jar.read("yiu.json"))
        self.assertEqual(data["recommended"], CATALOG.recommended)

    def test_app_left_out_by_fdroid_is_noticed(self):
        wrong = dataclasses.replace(CATALOG, apps={
            APP.id: dataclasses.replace(APP, signer="f" * 64)})
        with self.assertRaisesRegex(ListError, "com.politedroid"):
            build(wrong, [polite(6)], self.keys, self.base / "wrong")
        self.assertFalse((self.base / "wrong").exists())

    def test_changed_files_are_noticed(self):
        for name in ("com.politedroid_6.apk", "index-v2.json", "yiu.jar", "entry.jar"):
            with self.subTest(name=name):
                out = self.copy()
                path = out / "repo" / name
                data = bytearray(path.read_bytes())
                data[len(data) // 3] ^= 1
                path.write_bytes(data)
                with self.assertRaises(ListError):
                    verify(out, [polite(5), polite(6)], self.fingerprint)

    def test_missing_and_unexpected_apps_are_noticed(self):
        for expected in ([polite(6)], [polite(4), polite(5), polite(6)]):
            with self.assertRaises(ListError):
                verify(self.good, expected, self.fingerprint)

    def test_list_signed_by_someone_else(self):
        with self.assertRaisesRegex(ListError, "not signed with your list key"):
            verify(self.good, [polite(5), polite(6)], "0" * 64)

    def test_password_is_never_shown_or_published(self):
        password = (self.keys / "password").read_text().strip()
        self.assertNotIn(password, self.output)
        for path in self.good.rglob("*"):
            if path.is_file():
                self.assertNotIn(password.encode(), path.read_bytes(), path.name)
                self.assertNotIn(path.suffix, {".p12", ".yml"})

    def test_wrong_password(self):
        keys = self.base / "badkeys"
        shutil.copytree(self.keys, keys)
        (keys / "password").write_text("wrong-password")
        with self.assertRaisesRegex(ListError, "The list key could not be opened"):
            build(CATALOG, [polite(6)], keys, self.base / "bad")

    def test_dates_and_small_updates_survive_the_next_build(self):
        out = self.base / "next"
        old = json.loads((self.good / "repo/index-v2.json").read_text())
        for version in old["packages"]["com.politedroid"]["versions"].values():
            version["added"] = 1_000_000_000_000
        previous = self.copy()
        (previous / "repo/index-v2.json").write_text(json.dumps(old))
        build(CATALOG, [polite(5), polite(6)], self.keys, out, previous=previous)
        new = json.loads((out / "repo/index-v2.json").read_text())
        added = {v["added"] for v in
                 new["packages"]["com.politedroid"]["versions"].values()}
        self.assertEqual(added, {1_000_000_000_000})
        with zipfile.ZipFile(out / "repo/entry.jar") as jar:
            entry = json.loads(jar.read("entry.json"))
        self.assertIn(str(old["repo"]["timestamp"]), entry["diffs"])

    def test_a_pc_clock_that_is_behind(self):
        previous = self.copy()
        path = previous / "repo/index-v2.json"
        old = json.loads(path.read_text())
        old["repo"]["timestamp"] = 4_000_000_000_000
        path.write_text(json.dumps(old))
        with self.assertRaisesRegex(ListError, "clock"):
            build(CATALOG, [polite(6)], self.keys, self.base / "late", previous=previous)

    def test_hidden_second_archive_in_a_signed_file(self):
        out = self.copy()
        jar = out / "repo/entry.jar"
        evil = io.BytesIO()
        with zipfile.ZipFile(evil, "w") as archive:
            archive.writestr("entry.json", "{}")
        data, hidden = jar.read_bytes(), evil.getvalue() + b"\n"
        jar.write_bytes(data[:-2] + len(hidden).to_bytes(2, "little") + hidden)
        with self.assertRaisesRegex(ListError, "entry.jar was changed"):
            verify(out, [polite(5), polite(6)], (self.keys / "fingerprint").read_text())


if __name__ == "__main__":
    unittest.main()
