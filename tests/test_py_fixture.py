"""Python（scip-python 形状）夹具：prebuilt 索引 + profile=py → 候选 + 类型定义一节。"""
import json
import os
import shutil
import tempfile
import unittest

from tests.helpers import SRC, copy_tiny, dv  # noqa: F401

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "tiny_py")


def _make_repo(dest):
    os.makedirs(dest, exist_ok=True)
    shutil.copytree(os.path.join(FIXTURE, "src"), os.path.join(dest, "src"))
    shutil.copyfile(os.path.join(FIXTURE, "index.json"), os.path.join(dest, "index.json"))
    with open(os.path.join(dest, ".gitignore"), "w", encoding="utf-8") as fh:
        fh.write(".divergence/\n")
    import subprocess
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    for cmd in (["git", "init", "-q"], ["git", "add", "-A"], ["git", "commit", "-qm", "init"]):
        subprocess.run(cmd, cwd=dest, env=env, check=True)
    return dest


class PyFixtureTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dv_py_")
        self.repo = _make_repo(os.path.join(self.tmp, "repo"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_scan_with_py_profile_and_types(self):
        with open(os.path.join(self.repo, "divergence.json"), "w", encoding="utf-8") as fh:
            json.dump({"index": {"profile": "py"}}, fh)
        p = dv(self.repo, "scan", "--index", "index.json", "--json", "--quiet")
        self.assertEqual(p.returncode, 0, p.stderr)
        info = json.loads(p.stdout)
        self.assertEqual(info["candidates"], 1)
        self.assertEqual(info["bundles"], 1)
        bdir = os.path.join(self.repo, ".divergence", "work", "40-bundles")
        names = [n for n in os.listdir(bdir) if n.endswith(".md")]
        with open(os.path.join(bdir, names[0]), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("src/rules.py", text)
        self.assertIn("src/panel.py", text)
        self.assertIn("## 类型定义", text)
        self.assertIn("class Row:", text)

    def test_no_types_skips_type_section(self):
        with open(os.path.join(self.repo, "divergence.json"), "w", encoding="utf-8") as fh:
            json.dump({"index": {"profile": "py"}, "bundle": {"types": False}}, fh)
        p = dv(self.repo, "scan", "--index", "index.json", "--quiet", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        bdir = os.path.join(self.repo, ".divergence", "work", "40-bundles")
        names = [n for n in os.listdir(bdir) if n.endswith(".md")]
        with open(os.path.join(bdir, names[0]), encoding="utf-8") as fh:
            self.assertNotIn("## 类型定义", fh.read())


if __name__ == "__main__":
    unittest.main()
