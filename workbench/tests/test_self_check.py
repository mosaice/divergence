"""scripts/self_check.py 自测：基线/成员变化/消失报告/缺工具跳过（使用 fake dv stub）。"""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

from tests.helpers import ROOT

SCRIPT = os.path.join(ROOT, "scripts", "self_check.py")

FAKE_DV = """\
#!/usr/bin/env python3
import json, os, sys

args = sys.argv[1:]
mode = os.environ.get("FAKE_DV_MODE", "ok")
if mode == "missing":
    sys.stderr.write("missing tool: rust-analyzer\\n")
    raise SystemExit(3)
cfg = ""
out = ""
for i, a in enumerate(args):
    if a == "--config" and i + 1 < len(args):
        cfg = args[i + 1]
    if a == "--out" and i + 1 < len(args):
        out = args[i + 1]
if cfg and os.path.isfile(cfg):
    try:
        with open(cfg, encoding="utf-8") as fh:
            json.load(fh)
    except Exception as exc:
        sys.stderr.write(f"bad config: {exc}\\n")
        raise SystemExit(2)
cdir = os.path.join(out, "30-candidates")
os.makedirs(cdir, exist_ok=True)
cpath = os.path.join(cdir, "candidates.jsonl")
cand = {
    "key": "1111111111111111",
    "members": ["src/rules.py:1-5:calc_a", "src/panel.py:1-5:calc_b"],
}
with open(cpath, "w", encoding="utf-8") as fh:
    fh.write(json.dumps(cand) + "\\n")
print(json.dumps({"candidates_path": cpath}))
"""


class SelfCheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dv_selfcheck_")
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo, exist_ok=True)
        self.baseline = os.path.join(self.tmp, "baseline.json")
        self.cfg = os.path.join(self.repo, "polyglot.json")
        with open(self.cfg, "w", encoding="utf-8") as fh:
            json.dump({"index": {"profile": "auto"}}, fh)
        self.fake_dv = os.path.join(self.tmp, "fake-dv")
        with open(self.fake_dv, "w", encoding="utf-8") as fh:
            fh.write(FAKE_DV)
        os.chmod(self.fake_dv, os.stat(self.fake_dv).st_mode | stat.S_IEXEC)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, *args, dv_bin=None, env=None):
        merged = dict(os.environ)
        if env:
            merged.update(env)
        cmd = [
            sys.executable,
            SCRIPT,
            "--repo",
            self.repo,
            "--config",
            self.cfg,
            "--baseline",
            self.baseline,
            "--bin",
            dv_bin if dv_bin is not None else self.fake_dv,
            *args,
        ]
        return subprocess.run(
            cmd,
            cwd=ROOT,
            env=merged,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
        )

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
        old_val = list(doc["accept"].values())[0]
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
        # 1) dv 返回退出码 3（缺索引器）
        p = self._run("--allow-missing", "--json", env={"FAKE_DV_MODE": "missing"})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(json.loads(p.stdout)["skipped"])
        p = self._run(env={"FAKE_DV_MODE": "missing"})
        self.assertEqual(p.returncode, 3)
        self.assertIn("不可用", p.stderr)

        # 2) dv 二进制本身不存在
        missing_bin = os.path.join(self.tmp, "does-not-exist-dv")
        p = self._run("--allow-missing", "--json", dv_bin=missing_bin)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(json.loads(p.stdout)["skipped"])
        p = self._run(dv_bin=missing_bin)
        self.assertEqual(p.returncode, 3)
        self.assertIn("不可用", p.stderr)

    def test_bad_config_is_usage_error(self):
        bad = os.path.join(self.tmp, "bad.json")
        with open(bad, "w", encoding="utf-8") as fh:
            fh.write("{not json")
        p = subprocess.run(
            [
                sys.executable,
                SCRIPT,
                "--repo",
                self.repo,
                "--config",
                bad,
                "--bin",
                self.fake_dv,
            ],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
        )
        self.assertEqual(p.returncode, 2)

    def test_update_baseline_does_not_steal_note_from_disappeared_overlap(self):
        # 1) 已有 key 无 note，重叠的已消失 key 带 note -> 不能把 note 串到已有 key 上
        baseline_doc = {
            "accept": {
                "1111111111111111": {
                    "members": ["src/rules.py:1-5:calc_a", "src/panel.py:1-5:calc_b"],
                },
                "2222222222222222": {
                    "members": ["src/rules.py:1-5:calc_a", "src/panel.py:1-5:calc_b", "src/extra.py:1-2:x"],
                    "note": "linux-only note",
                },
            }
        }
        with open(self.baseline, "w", encoding="utf-8") as fh:
            json.dump(baseline_doc, fh)
        p = self._run("--update-baseline", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        with open(self.baseline, encoding="utf-8") as fh:
            updated = json.load(fh)["accept"]
        self.assertNotIn("note", updated["1111111111111111"])

        # 2) 全新 key 重叠了带 note 的已消失 key -> 允许继承 note
        baseline_doc2 = {
            "accept": {
                "9999999999999999": {
                    "members": ["src/rules.py:1-5:calc_a", "src/panel.py:1-5:calc_b"],
                    "note": "migrated note",
                },
            }
        }
        with open(self.baseline, "w", encoding="utf-8") as fh:
            json.dump(baseline_doc2, fh)
        p2 = self._run("--update-baseline", "--json")
        self.assertEqual(p2.returncode, 0, p2.stderr)
        with open(self.baseline, encoding="utf-8") as fh:
            updated2 = json.load(fh)["accept"]
        self.assertEqual(updated2["1111111111111111"].get("note"), "migrated note")


if __name__ == "__main__":
    unittest.main()
