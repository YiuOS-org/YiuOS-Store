"""Real app files for the tests, from fdroidserver's own published source."""

import hashlib
import pathlib
import shutil
import subprocess
import tarfile
import urllib.request

URL = (
    "https://files.pythonhosted.org/packages/source/f/fdroidserver/"
    "fdroidserver-2.4.6.tar.gz"
)
SHA256 = "7670265ee239665eb8cbaa98839e6e863aca9f2f13a41fd1c26a2cc379e22984"
CACHE = pathlib.Path.home() / ".cache" / "yiuos-tests"


def _archive():
    path = CACHE / "fdroidserver-2.4.6.tar.gz"
    if not path.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".part")
        with urllib.request.urlopen(URL, timeout=60) as reply, part.open("wb") as out:
            shutil.copyfileobj(reply, out)
        part.rename(path)
    if hashlib.sha256(path.read_bytes()).hexdigest() != SHA256:
        path.unlink()
        raise RuntimeError("The test files are not the expected ones")
    return path


def sample(name):
    out = CACHE / "files" / name
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        with tarfile.open(_archive()) as tar:
            data = tar.extractfile(f"fdroidserver-2.4.6/tests/{name}").read()
        out.write_bytes(data)
    return out


def signed(name, dname, out):
    """A copy of an unsigned sample, signed with a new throwaway key."""
    store = out.with_suffix(".p12")
    subprocess.run(
        ["keytool", "-genkeypair", "-keystore", store, "-storetype", "PKCS12",
         "-alias", "k", "-keyalg", "RSA", "-keysize", "2048", "-validity", "10000",
         "-storepass", "testpass", "-dname", dname],
        check=True, capture_output=True)
    subprocess.run(
        ["apksigner", "sign", "--ks", store, "--ks-pass", "pass:testpass",
         "--out", out, sample(name)],
        check=True, capture_output=True)
    return out
