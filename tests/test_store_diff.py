import json
import os
import shutil
import tempfile
import unittest

from tests.helpers import SRC, commit, copy_tiny, dv, make_index  # noqa: F401

from divergence import diff as diff_mod
from divergence import store
from divergence.layout import Layout


class StoreDiffTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fw_diff_")
        self.repo = copy_tiny(os.path.join(self.tmp, "repo"))
        self.lay = Layout(self.repo)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _scan(self, index=None):
        args = ["scan", "--json", "--index", "index.json"]
        p = dv(self.repo, *args)
        self.assertEqual(p.returncode, 0, p.stderr)

    def _snapshot(self):
        p = dv(self.repo, "snapshot", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)["snapshot"]["name"]

    def test_snapshot_requires_scan_and_matching_head(self):
        p = dv(self.repo, "snapshot")
        self.assertEqual(p.returncode, 2)
        self._scan()
        # 扫描后来又加了提交而没有重扫 -> 拒绝
        with open(os.path.join(self.repo, "src", "new.ts"), "w") as fh:
            fh.write("export const x = 1;\n")
        commit(self.repo, "later commit")
        p = dv(self.repo, "snapshot")
        self.assertEqual(p.returncode, 2)
        self.assertIn("不一致", p.stderr)
        p = dv(self.repo, "snapshot", "--force", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(json.loads(p.stdout)["meta"]["forced"])

    def test_verdict_flow_and_report_exit_codes(self):
        self._scan()
        # AI 判 fork 且不一致（直接写判断文件模拟 judge 结果）
        verdict = {
            "verdict": "fork", "consistent": "no", "severity": "high",
            "confidence": "high", "title": "行高取整不一致",
            "impact": "同一行在列表和属性面板差 1px",
            "fact": "行高换算各写一份",
            "diff_points": [{"when": "301 twips", "a": {"ref": "src/rules.ts:6", "result": "401"},
                             "b": {"ref": "src/panel.ts:6", "result": "401"}}],
            "divergence": "src/rules.ts:6 round vs src/panel.ts:6 floor",
            "evidence": ["src/rules.ts:4 读 heightTwips", "src/panel.ts:4 读 heightTwips"],
            "extra_reads": 0, "bundle_sha": "",
        }
        hashes = store.read_bundles_hashes(self.lay)
        verdict["bundle_sha"] = hashes["c001"]
        from divergence.judge import write_json
        write_json(self.lay.verdict_path("c001"), verdict)

        self._snapshot()
        self.assertEqual(store.resolve_snapshot(self.lay)["counts"].get("要处理"), 1)

        p = dv(self.repo, "report", "--format", "json")
        self.assertEqual(p.returncode, 1)        # 有要处理
        doc = json.loads(p.stdout)
        self.assertEqual(doc["forks"][0]["state"], "要处理")
        self.assertEqual(doc["forks"][0]["ai"]["title"], "行高取整不一致")

        # 人工覆盖：判成 unrelated -> 非分叉 -> 退出码回 0
        p = dv(self.repo, "verdict", "c001", "--verdict", "unrelated",
               "--consistent", "unknown", "--note", "人工核对：不是同一条规则")
        self.assertEqual(p.returncode, 0, p.stderr)
        self._snapshot()
        p = dv(self.repo, "report", "--format", "json")
        self.assertEqual(p.returncode, 0)
        doc = json.loads(p.stdout)
        self.assertEqual(doc["forks"][0]["state"], "非分叉")
        self.assertEqual(doc["forks"][0]["human"]["verdict"], "unrelated")

    def test_diff_new_and_vanished(self):
        self._scan()
        a = self._snapshot()

        # 第二个提交：加入一对新的同名函数，并重写索引
        files = {}
        for dirpath, _dirs, names in os.walk(os.path.join(self.repo, "src")):
            for n in names:
                full = os.path.join(dirpath, n)
                rel = os.path.relpath(full, self.repo).replace(os.sep, "/")
                with open(full, encoding="utf-8") as fh:
                    files[rel] = fh.read()
        files["src/w1.ts"] = "export function clampWidth(v: number) {\n  return v > 0 ? v : 0;\n}\n"
        files["src/w2.ts"] = "export function clampWidth(v: number) {\n  return v < 0 ? 0 : v;\n}\n"
        for rel, text in files.items():
            full = os.path.join(self.repo, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as fh:
                fh.write(text)
        with open(os.path.join(self.repo, "index.json"), "w", encoding="utf-8") as fh:
            json.dump(make_index(files), fh, ensure_ascii=False)
        commit(self.repo, "add clampWidth in two files")

        self._scan()
        b = self._snapshot()

        p = dv(self.repo, "diff", a, b, "--format", "json")
        self.assertEqual(p.returncode, 0, p.stderr)
        doc = json.loads(p.stdout)
        self.assertTrue(doc["comparable"])
        d = doc["diff"]
        self.assertEqual(len(d["new"]), 1)
        self.assertEqual(d["new"][0]["members"],
                         ["src/w1.ts:1-3:clampWidth", "src/w2.ts:1-3:clampWidth"])
        self.assertEqual(len(d["vanished"]), 0)
        self.assertEqual(len(d["changed"]), 0)
        self.assertEqual(len(d["unchanged"]), 1)
        # 同一天里多个快照：resolve 取最新存档（按存档顺序，不按提交号字典序）
        self.assertEqual(store.resolve_snapshot(self.lay)["name"], b)

    def test_diff_text_output(self):
        self._scan()
        a = self._snapshot()
        self._scan()
        b = self._snapshot()
        p = dv(self.repo, "diff", a, b)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("对比", p.stdout)
        self.assertIn("新增 0", p.stdout)

    def test_comparability(self):
        ok, notes = diff_mod.comparability(
            {"schema_version": 1, "adapter": "a", "adapter_version": "1", "fingerprint": "f"},
            {"schema_version": 1, "adapter": "a", "adapter_version": "2", "fingerprint": "f"})
        self.assertTrue(ok)
        self.assertTrue(any("版本" in n for n in notes))
        ok, notes = diff_mod.comparability(
            {"schema_version": 1, "adapter": "a", "adapter_version": "1", "fingerprint": "f1"},
            {"schema_version": 1, "adapter": "a", "adapter_version": "1", "fingerprint": "f2"})
        self.assertFalse(ok)
        self.assertTrue(any("口径" in n for n in notes))

    def test_member_change_is_detected(self):
        fa = [{"key": "k1", "cid": "c001", "state": "未判断", "members":
               ["src/a.ts:1-3:f", "src/b.ts:1-3:f"], "layers": ["samename"], "ai": {}}]
        fb = [{"key": "k2", "cid": "c001", "state": "未判断", "members":
               ["src/a.ts:1-3:f", "src/b.ts:1-3:f", "src/c.ts:1-3:f"],
               "layers": ["samename"], "ai": {}}]
        r = diff_mod.diff_forks(fa, fb)
        self.assertEqual(len(r["changed"]), 1)
        self.assertEqual(len(r["new"]), 0)
        self.assertEqual(len(r["vanished"]), 0)


if __name__ == "__main__":
    unittest.main()
