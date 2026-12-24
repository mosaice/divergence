"""Release tooling tests: version parity and POSIX scripts/install.sh."""
import functools
import hashlib
import http.server
import os
import platform
import re
import subprocess
import tarfile
import tempfile
import threading
import unittest

from tests.helpers import ROOT

try:
    import tomllib  # type: ignore[import-not-found]
except ImportError:  # Python < 3.11
    tomllib = None


def _parse_toml_version(path: str, section: str) -> str:
    if tomllib is not None:
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
        return str(data[section]["version"])
    cur = None
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            m_sec = re.match(r"^\s*\[([^\]]+)\]\s*$", line)
            if m_sec:
                cur = m_sec.group(1).strip()
                continue
            if cur == section:
                m_ver = re.match(r'^\s*version\s*=\s*"([^"]+)"\s*$', line)
                if m_ver:
                    return m_ver.group(1)
    raise AssertionError(f"version not found in [{section}] of {path}")


def _current_target() -> str:
    sysname = platform.system()
    machine = platform.machine().lower()
    mapping = {
        ("Darwin", "arm64"): "aarch64-apple-darwin",
        ("Darwin", "aarch64"): "aarch64-apple-darwin",
        ("Darwin", "x86_64"): "x86_64-apple-darwin",
        ("Darwin", "amd64"): "x86_64-apple-darwin",
        ("Linux", "x86_64"): "x86_64-unknown-linux-gnu",
        ("Linux", "amd64"): "x86_64-unknown-linux-gnu",
        ("Linux", "aarch64"): "aarch64-unknown-linux-gnu",
        ("Linux", "arm64"): "aarch64-unknown-linux-gnu",
    }
    return mapping[(sysname, machine)]


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


class ReleaseToolingTest(unittest.TestCase):
    def test_cargo_and_pyproject_versions_match(self) -> None:
        cargo_ver = _parse_toml_version(os.path.join(ROOT, "rust", "Cargo.toml"), "package")
        py_ver = _parse_toml_version(os.path.join(ROOT, "pyproject.toml"), "project")
        self.assertRegex(cargo_ver, r"^\d+\.\d+\.\d+$")
        self.assertEqual(cargo_ver, py_ver)

    def test_install_script_posix_syntax(self) -> None:
        script = os.path.join(ROOT, "scripts", "install.sh")
        self.assertTrue(os.path.isfile(script))
        self.assertTrue(os.access(script, os.X_OK), "scripts/install.sh must be executable")
        res = subprocess.run(["sh", "-n", script], capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr)

    @unittest.skipIf(os.name == "nt", "POSIX shell installer test")
    def test_install_script_downloads_verifies_sha256_and_installs(self) -> None:
        script = os.path.join(ROOT, "scripts", "install.sh")
        target = _current_target()
        asset = f"dv-{target}.tar.gz"
        with tempfile.TemporaryDirectory() as tmp:
            serve_dir = os.path.join(tmp, "serve")
            os.makedirs(serve_dir)
            dummy_bin = os.path.join(tmp, "dv")
            with open(dummy_bin, "w", encoding="utf-8") as fh:
                fh.write("#!/bin/sh\necho 'dv 0.0.0-test'\n")
            os.chmod(dummy_bin, 0o755)

            tar_path = os.path.join(serve_dir, asset)
            with tarfile.open(tar_path, "w:gz") as tf:
                tf.add(dummy_bin, arcname="dv")
            with open(tar_path, "rb") as fh:
                digest = hashlib.sha256(fh.read()).hexdigest()
            sums_path = os.path.join(serve_dir, "SHA256SUMS")
            with open(sums_path, "w", encoding="utf-8") as fh:
                fh.write(f"{digest}  {asset}\n")

            handler = functools.partial(_QuietHandler, directory=serve_dir)
            server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                install_dir = os.path.join(tmp, "bin")
                env = os.environ.copy()
                env["DV_BASE_URL"] = f"http://127.0.0.1:{port}"
                env["DV_INSTALL_DIR"] = install_dir
                ok = subprocess.run(
                    ["sh", script], env=env, capture_output=True, text=True, check=False
                )
                self.assertEqual(ok.returncode, 0, ok.stderr + ok.stdout)
                installed = os.path.join(install_dir, "dv")
                ver = subprocess.run(
                    [installed, "--version"], capture_output=True, text=True, check=True
                )
                self.assertEqual(ver.stdout.strip(), "dv 0.0.0-test")

                # Corrupted checksum must fail loudly and NOT overwrite/install
                bad_dir = os.path.join(tmp, "bad-bin")
                with open(sums_path, "w", encoding="utf-8") as fh:
                    fh.write(f"{'0' * 64}  {asset}\n")
                env["DV_INSTALL_DIR"] = bad_dir
                bad = subprocess.run(
                    ["sh", script], env=env, capture_output=True, text=True, check=False
                )
                self.assertNotEqual(bad.returncode, 0)
                self.assertIn("SHA256 mismatch", bad.stderr)
                self.assertFalse(os.path.exists(os.path.join(bad_dir, "dv")))
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
