import contextlib
import dataclasses
import io
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from tests.samples import sample
from tests.test_build_list import CATALOG
from yiustore import publish
from yiustore.build_list import create_key


def git(*args, cwd=None):
    return subprocess.run(["git", *map(str, args)], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout.strip()


class PublishTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.keys = pathlib.Path(folder.name) / "keys"
        create_key(cls.keys)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = pathlib.Path(folder.name)
        self.remote = self.tmp / "remote.git"
        git("init", "-q", "--bare", self.remote)
        keys = self.tmp / "keys"
        shutil.copytree(self.keys, keys)
        self.keys = keys
        for patch in (mock.patch.dict(os.environ, {"YIU_STORE_KEYS": str(keys)}),
                      mock.patch.object(publish, "load", lambda: CATALOG)):
            patch.start()
            self.addCleanup(patch.stop)
        self.questions = []

    def run_it(self, *args, answer="y"):
        def ask(question):
            self.questions.append(question)
            return answer
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = publish.main([str(a) for a in args], ask=ask)
        return code, out.getvalue()

    def publish(self, *versions, **options):
        files = [sample(f"repo/com.politedroid_{v}.apk") for v in versions]
        return self.run_it("publish", *files, "--remote", self.remote, **options)

    def head(self):
        return git("--git-dir", self.remote, "for-each-ref", "--format=%(objectname)",
                   "refs/heads/gh-pages")

    def files(self):
        return git("--git-dir", self.remote, "ls-tree", "-r", "--name-only",
                   "gh-pages").splitlines()

    def test_check(self):
        code, out = self.run_it("check", sample("repo/com.politedroid_6.apk"))
        self.assertEqual(code, 0)
        self.assertIn("Polite Droid 1.5: ready", out)
        code, out = self.run_it("check", sample("repo/com.politedroid_6.apk"),
                                sample("urzip-release-unsigned.apk"))
        self.assertEqual(code, 1)
        self.assertIn("is not one of the Store's apps", out)

    def test_first_publish_then_update(self):
        code, out = self.publish(5)
        self.assertEqual(code, 0, out)
        self.assertIn("Polite Droid: new, version 1.4", out)
        self.assertEqual(self.questions, ["Publish this? [y/N] "])
        self.assertIn("fdroid/repo/entry.jar", self.files())
        self.assertIn(".nojekyll", self.files())
        self.assertFalse([f for f in self.files() if f.endswith((".p12", ".yml", "password"))])

        code, out = self.publish(6)
        self.assertEqual(code, 0, out)
        self.assertIn("Polite Droid: 1.4 to 1.5", out)
        for version in (5, 6):
            self.assertIn(f"fdroid/repo/com.politedroid_{version}.apk", self.files())
        self.assertEqual(
            git("--git-dir", self.remote, "rev-list", "--count", "gh-pages"), "1")

        before = self.head()
        code, out = self.publish(6)
        self.assertEqual(code, 1)
        self.assertIn("must be higher than", out)
        self.assertEqual(self.head(), before)

    def test_texts_can_be_published_without_a_new_app_file(self):
        self.publish(6)
        before = self.head()
        code, out = self.publish()
        self.assertEqual(code, 0, out)
        self.assertNotEqual(self.head(), before)
        self.assertIn("fdroid/repo/com.politedroid_6.apk", self.files())

    def test_saying_no(self):
        for answer in ("", "n", "maybe"):
            code, out = self.publish(6, answer=answer)
            self.assertEqual((code, self.head()), (1, ""))
            self.assertIn("Nothing was published", out)

    def test_one_bad_file_stops_everything(self):
        code, _ = self.run_it(
            "publish", sample("repo/com.politedroid_6.apk"),
            sample("urzip-release-unsigned.apk"), "--remote", self.remote)
        self.assertEqual((code, self.head(), self.questions), (1, "", []))

    def test_same_version_twice(self):
        copy = self.tmp / "copy.apk"
        shutil.copy(sample("repo/com.politedroid_6.apk"), copy)
        code, out = self.run_it("publish", sample("repo/com.politedroid_6.apk"), copy,
                                "--remote", self.remote)
        self.assertEqual(code, 1)
        self.assertIn("must be higher than", out)

    def test_failed_upload_can_be_repeated(self):
        hook = self.remote / "hooks/pre-receive"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        code, out = self.publish(6)
        self.assertEqual((code, self.head()), (1, ""))
        self.assertIn("Nothing was published", out)
        hook.unlink()
        self.assertEqual(self.publish(6)[0], 0)

    def test_someone_published_in_the_meantime(self):
        self.publish(5)
        other = self.tmp / "other"
        git("clone", "-q", "-b", "gh-pages", self.remote, other)

        def ask(_):
            git("-c", "user.name=x", "-c", "user.email=x@example.org", "commit", "-q",
                "--allow-empty", "-m", "other", cwd=other)
            git("push", "-q", cwd=other)
            return "y"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = publish.main(["publish", str(sample("repo/com.politedroid_6.apk")),
                                 "--remote", str(self.remote)], ask=ask)
        self.assertEqual(code, 1)
        self.assertEqual(self.head(), git("rev-parse", "HEAD", cwd=other))

    def test_changed_published_list_is_not_trusted(self):
        self.publish(5)
        other = self.tmp / "other"
        git("clone", "-q", "-b", "gh-pages", self.remote, other)
        (other / "fdroid/repo/index-v2.json").write_text("{}")
        git("-c", "user.name=x", "-c", "user.email=x@example.org", "commit", "-qam", "x",
            cwd=other)
        git("push", "-q", cwd=other)
        before = self.head()
        code, out = self.publish(6)
        self.assertEqual((code, self.head()), (1, before))
        self.assertIn("published list", out)

    def test_unreachable_remote(self):
        code, out = self.run_it("publish", sample("repo/com.politedroid_6.apk"),
                                "--remote", self.tmp / "missing.git")
        self.assertEqual(code, 1)
        self.assertIn("could not be reached", out)

    def test_no_key(self):
        missing = self.tmp / "nokeys"
        with mock.patch.dict(os.environ, {"YIU_STORE_KEYS": str(missing)}):
            code, out = self.publish(6)
        self.assertEqual(code, 1)
        self.assertIn("Run setup first", out)
        self.assertFalse(missing.exists())

    def test_setup(self):
        keys = self.tmp / "new"
        with mock.patch.dict(os.environ, {"YIU_STORE_KEYS": str(keys)}):
            code, out = self.run_it("setup")
            self.assertEqual(code, 0)
            self.assertIn((keys / "fingerprint").read_text(), out)
            self.assertNotIn((keys / "password").read_text(), out)
            self.assertIn("backup", out)
            self.assertEqual(self.run_it("setup")[0], 1)

    def test_new_permission_is_shown(self):
        self.publish(4)
        app = CATALOG.apps["com.politedroid"]
        self.assertTrue(app.permissions)
        changes = publish.changes(
            CATALOG, [dataclasses.replace(self.facts(6), permissions=frozenset(
                {"android.permission.CAMERA", "android.permission.READ_CALENDAR"}))],
            {"com.politedroid": dataclasses.replace(
                self.facts(5), permissions=frozenset({"android.permission.READ_CALENDAR"}))})
        self.assertEqual(changes, ["Polite Droid: 1.4 to 1.5",
                                   "  Now also asks for android.permission.CAMERA"])

    def facts(self, version):
        return publish.inspect(sample(f"repo/com.politedroid_{version}.apk"))

    def test_key_file_in_the_apps_public_project(self):
        project = self.tmp / "projects/polite"
        (project / "signing").mkdir(parents=True)
        (project / "signing/release.jks").write_text("key")
        git("init", "-q", cwd=project)
        git("add", "-A", cwd=project)
        apk = sample("repo/com.politedroid_6.apk")
        code, out = self.run_it("check", apk, "--projects", self.tmp / "projects")
        self.assertEqual(code, 1)
        self.assertIn("signing/release.jks", out)
        code, out = self.run_it("check", apk, "--projects", self.tmp)
        self.assertEqual(code, 0)
        self.assertIn("was not checked for key files", out)

    def test_key_file_with_an_unusual_name(self):
        project = self.tmp / "projects/polite"
        (project / "clés").mkdir(parents=True)
        (project / "clés/release.jks").write_text("key")
        git("init", "-q", cwd=project)
        git("add", "-A", cwd=project)
        code, out = self.run_it("check", sample("repo/com.politedroid_6.apk"),
                                "--projects", self.tmp / "projects")
        self.assertEqual(code, 1)
        self.assertIn("clés/release.jks", out)

    def test_published_app_whose_key_is_not_confirmed(self):
        self.publish(6)
        before = self.head()
        for signer in (None, "b" * 64):
            app = dataclasses.replace(CATALOG.apps["com.politedroid"], signer=signer)
            catalog = dataclasses.replace(CATALOG, apps={app.id: app})
            with mock.patch.object(publish, "load", lambda c=catalog: c):
                code, out = self.publish()
            self.assertEqual((code, self.head()), (1, before))
            self.assertIn("key", out)

    def test_published_list_went_back_or_disappeared(self):
        self.publish(5)
        old = self.head()
        self.publish(6)
        git("--git-dir", self.remote, "update-ref", "refs/heads/gh-pages", old)
        code, out = self.publish()
        self.assertEqual((code, self.head()), (1, old))
        self.assertIn("older than", out)
        git("--git-dir", self.remote, "update-ref", "-d", "refs/heads/gh-pages")
        code, out = self.publish(5)
        self.assertEqual((code, self.head()), (1, ""))
        self.assertIn("is gone", out)

    def test_connection_lost_after_the_upload_arrived(self):
        real = publish._git

        def run(*args, **options):
            result = real(*args, **options)
            if args[0] == "push":
                result.returncode = 1
            return result
        with mock.patch.object(publish, "_git", run):
            code, out = self.publish(5)
        self.assertEqual(code, 0, out)
        self.assertNotIn("Nothing was published", out)
        self.assertEqual(self.publish(6)[0], 0)

    def test_stopped_after_the_upload_arrived(self):
        real = publish._git

        def run(*args, **options):
            result = real(*args, **options)
            if args[0] == "push":
                raise KeyboardInterrupt
            return result
        with mock.patch.object(publish, "_git", run):
            code, out = self.publish(5)
        self.assertEqual(code, 0, out)
        self.assertIn("Published", out)

    def test_not_known_if_the_upload_arrived(self):
        real = publish._git
        pushed = []

        def run(*args, **options):
            if args[0] == "push":
                pushed.append(True)
            result = real(*args, **options)
            if pushed:
                result.returncode = 1
            return result
        with mock.patch.object(publish, "_git", run):
            code, out = self.publish(5)
        self.assertEqual(code, 1)
        self.assertIn("may or may not", out)
        self.assertNotIn("Nothing was published", out)

    def test_ordinary_mistakes_have_a_message(self):
        with mock.patch.dict(os.environ, {"PATH": ""}):
            code, out = self.run_it("check", sample("repo/com.politedroid_6.apk"))
        self.assertEqual(code, 1)
        self.assertIn("apksigner is not installed", out)

        def closed(_):
            raise EOFError
        with contextlib.redirect_stdout(io.StringIO()) as output:
            code = publish.main(["publish", str(sample("repo/com.politedroid_6.apk")),
                                 "--remote", str(self.remote)], ask=closed)
        self.assertEqual((code, self.head()), (1, ""))
        self.assertIn("Nothing was published", output.getvalue())


if __name__ == "__main__":
    unittest.main()
