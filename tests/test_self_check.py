"""scripts/self_check.py 自测：基线更新/通过/新增失败、消失报告、缺工具跳过。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.helpers import ROOT
from tests.test_py_fixture import _make_repo

SCRIPT = os.path.join(ROOT, "scripts", "self_check.py")


def _env(**extra):
    env = {k: v for k, v in os.environ.items()
           if k not in ("DIVERGENCE_TOOLCHAIN", "DV_TOOLCHAIN")}
    env.update(extra)
    return env


class SelfCheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dv_selfcheck_")
        self.repo = _make_repo(os.path.join(self.tmp, "repo"))
        self.baseline = os.path.join(self.tmp, "baseline.json")
        with open(os.path.join(self.repo, "divergence.json"), "w", encoding="utf-8") as fh:
            json.dump({"index": {"profile": "py"}}, fh)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, *args, env=None):
        return subprocess.run([sys.executable, SCRIPT, "--repo", self.repo,
                               "--config", os.path.join(self.repo, "divergence.json"),
                               "--index", os.path.join(self.repo, "index.json"),
                               "--baseline", self.baseline] + list(args),
                              cwd=ROOT, env=env or _env(), stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True)

    def test_update_baseline_then_pass_then_new_candidate_fails(self):
        p = self._run("--update-baseline", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(os.path.isfile(self.baseline))
        p = self._run("--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        doc = json.loads(p.stdout)
        self.assertTrue(doc["ok"])
        self.assertEqual(doc["candidates"], 1)
        self.assertEqual(doc["unchanged"], 1)
        self.assertEqual(doc["new"], [])
        # 清空基线 -> 出现新候选 -> 退出码 1
        with open(self.baseline, "w", encoding="utf-8") as fh:
            json.dump({"accept": {}}, fh)
        p = self._run("--json")
        self.assertEqual(p.returncode, 1)
        doc = json.loads(p.stdout)
        self.assertFalse(doc["ok"])
        self.assertEqual(len(doc["new"]), 1)
        self.assertIn("src/rules.py", doc["new"][0]["members"][0] + doc["new"][0]["members"][1])
        # 文本输出提示
        p = self._run()
        self.assertEqual(p.returncode, 1)
        self.assertIn("新候选", p.stdout)
        self.assertIn("--update-baseline", p.stdout)

    def test_member_change_with_same_members_is_not_new(self):
        """基线 key 不同但成员重叠 ≥0.5（如不同平台/索引器）→ 记成员变化，不算新候选。"""
        self._run("--update-baseline")
        with open(self.baseline, encoding="utf-8") as fh:
            doc = json.load(fh)
        accept = doc["accept"]
        old_key, old_val = list(accept.items())[0]
        # 换成不同 key 但成员完全一样（模拟 key 漂移）
        accept = {"0000000000000000": {"members": old_val["members"]}}
        with open(self.baseline, "w", encoding="utf-8") as fh:
            json.dump({"accept": accept}, fh)
        p = self._run("--json")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        out = json.loads(p.stdout)
        self.assertEqual(out["new"], [])
        self.assertEqual(len(out["changed"]), 1)
        self.assertEqual(out["changed"][0]["baseline_key"], "0000000000000000")
        self.assertEqual(out["unchanged"], 0)

    def test_removed_candidate_is_reported_not_failure(self):
        self._run("--update-baseline")
        with open(self.baseline, encoding="utf-8") as fh:
            doc = json.load(fh)
        doc["accept"]["deadbeefdeadbeef"] = {"members": ["src/old.py:1-2:old"]}
        with open(self.baseline, "w", encoding="utf-8") as fh:
            json.dump(doc, fh)
        p = self._run("--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout)
        self.assertEqual([r["key"] for r in out["removed"]], ["deadbeefdeadbeef"])
        self.assertEqual(out["new"], [])

    def test_missing_tools_skip_with_allow_missing(self):
        env = _env(PATH="")
        p = subprocess.run([sys.executable, SCRIPT, "--repo", self.repo,
                            "--config", os.path.join(self.repo, "divergence.json"),
                            "--baseline", self.baseline, "--allow-missing", "--json"],
                           cwd=ROOT, env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(json.loads(p.stdout)["skipped"])
        # 不加 --allow-missing -> 缺工具退出 3
        p = subprocess.run([sys.executable, SCRIPT, "--repo", self.repo,
                            "--config", os.path.join(self.repo, "divergence.json"),
                            "--baseline", self.baseline],
                           cwd=ROOT, env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(p.returncode, 3)
        self.assertIn("不可用", p.stderr)

    def test_bad_config_is_usage_error(self):
        bad = os.path.join(self.tmp, "bad.json")
        with open(bad, "w", encoding="utf-8") as fh:
            fh.write("{not json")
        p = subprocess.run([sys.executable, SCRIPT, "--repo", self.repo,
                            "--config", bad, "--index",
                            os.path.join(self.repo, "index.json")],
                           cwd=ROOT, env=_env(), stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(p.returncode, 2)


if __name__ == "__main__":
    unittest.main()
