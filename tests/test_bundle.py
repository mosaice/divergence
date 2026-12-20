import json
import os
import shutil
import tempfile
import unittest

from tests.helpers import SRC, copy_tiny, dv  # noqa: F401

from divergence import bundle


class BundleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fw_bundle_")
        self.repo = copy_tiny(os.path.join(self.tmp, "repo"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_scan_writes_bundle_with_types(self):
        p = dv(self.repo, "scan", "--index", "index.json", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        info = json.loads(p.stdout)
        self.assertEqual(info["candidates"], 1)
        self.assertEqual(info["bundles"], 1)
        path = os.path.join(self.repo, ".divergence", "work", "40-bundles", "c001.md")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("# c001 分叉候选", text)
        self.assertIn("layers: samename, fieldset", text)
        self.assertIn("## 1/3 `src/panel.ts:3-7`:rowHeightPx", text)
        self.assertIn("3>export function rowHeightPx", text)   # 本体行标 >
        self.assertIn("    1|import type", text)               # 上下文行标 |
        self.assertIn("## 类型定义", text)
        self.assertIn("export interface Row {", text)

    def test_no_types_flag_and_member_limit(self):
        p = dv(self.repo, "scan", "--index", "index.json", "--no-types",
               "--bundles", "1", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        path = os.path.join(self.repo, ".divergence", "work", "40-bundles", "c001.md")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertNotIn("## 类型定义", text)

    def test_render_truncation_notes(self):
        cand = {"cid": "c009", "layers": ["samename"], "score": 0.5, "size": 2,
                "evidence": "name:x",
                "members": ["src/rules.ts:3-7:rowHeightPx", "src/panel.ts:3-7:rowHeightPx"]}
        opt = dict(bundle.DEFAULTS)
        opt.update({"context": 0, "member_lines": 2, "max_members": 1})
        text = bundle.render(self.repo, cand, opt)
        self.assertIn("（共 2 个成员，下面只列前 1 个）", text)
        self.assertIn("片段截断", text)

    def test_missing_source_is_noted(self):
        cand = {"cid": "c010", "layers": ["samename"], "score": 0.5, "size": 2,
                "evidence": "", "members": ["src/nope.ts:1-2:x", "src/rules.ts:3-7:rowHeightPx"]}
        text = bundle.render(self.repo, cand, {"types": False})
        self.assertIn("（读不到源码）", text)


    def test_write_bundles_limit_and_stale_cleanup(self):
        cands = [
            {"cid": "c001", "layers": ["samename"], "score": 0.5, "size": 2,
             "evidence": "name:f", "members": ["src/rules.ts:3-7:rowHeightPx",
                                               "src/panel.ts:3-7:rowHeightPx"]},
            {"cid": "c002", "layers": ["samename"], "score": 0.4, "size": 2,
             "evidence": "name:g", "members": ["src/rules.ts:3-7:rowHeightPx",
                                               "src/panel.ts:3-7:rowHeightPx"]},
        ]
        out_dir = os.path.join(self.tmp, "bundles")
        # 先写两份，再只写一份：旧的 c002.md 应被清掉
        hashes = bundle.write_bundles(self.repo, out_dir, cands, {"types": False})
        self.assertEqual(sorted(hashes), ["c001", "c002"])
        hashes = bundle.write_bundles(self.repo, out_dir, cands, {"types": False, "limit": 1})
        self.assertEqual(sorted(hashes), ["c001"])
        names = [n for n in os.listdir(out_dir) if n.endswith(".md")]
        self.assertEqual(names, ["c001.md"])


if __name__ == "__main__":
    unittest.main()
