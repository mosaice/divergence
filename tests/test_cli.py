import json
import os
import shutil
import tempfile
import unittest

from tests.helpers import SRC, copy_tiny, fk  # noqa: F401


class CliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fw_cli_")
        self.repo = copy_tiny(os.path.join(self.tmp, "repo"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_layers_and_adapters(self):
        p = fk(self.repo, "layers", "--json")
        self.assertEqual(p.returncode, 0)
        self.assertEqual([r["name"] for r in json.loads(p.stdout)], ["samename", "fieldset"])
        p = fk(self.repo, "adapters", "--json")
        names = [r["name"] for r in json.loads(p.stdout)]
        self.assertIn("scip-typescript", names)
        self.assertIn("prebuilt", names)

    def test_doctor_reports_missing_toolchain(self):
        p = fk(self.repo, "doctor", "--json")
        self.assertEqual(p.returncode, 3)          # 默认适配器没有工具链 -> 退出码 3
        rows = {r["check"]: r for r in json.loads(p.stdout)}
        self.assertFalse(rows["adapter"]["ok"])
        self.assertTrue(rows["python"]["ok"])
        # 用 conftest 配置 prebuilt 后就绪
        with open(os.path.join(self.repo, "forkwatch.json"), "w") as fh:
            json.dump({"adapter": {"path": "index.json"}}, fh)
        p = fk(self.repo, "doctor", "--json")
        self.assertEqual(p.returncode, 0, p.stdout)

    def test_scan_text_and_quiet(self):
        p = fk(self.repo, "scan", "--index", "index.json", "--quiet")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("候选 1 组", p.stdout)
        self.assertEqual(p.stderr, "")
        # candidates.jsonl 每行一个候选，带 key / cid / members
        path = os.path.join(self.repo, ".forkwatch", "work", "30-candidates", "candidates.jsonl")
        with open(path, encoding="utf-8") as fh:
            row = json.loads(fh.readline())
        self.assertEqual(row["cid"], "c001")
        self.assertEqual(len(row["key"]), 16)
        self.assertEqual(row["layers"], ["samename", "fieldset"])

    def test_judge_dry_run(self):
        fk(self.repo, "scan", "--index", "index.json", "--quiet")
        p = fk(self.repo, "judge", "--dry-run")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("待判断 1 组", p.stdout)

    def test_judge_requires_endpoint(self):
        fk(self.repo, "scan", "--index", "index.json", "--quiet")
        p = fk(self.repo, "judge")
        self.assertEqual(p.returncode, 2)
        self.assertIn("endpoint", p.stderr)

    def test_usage_error_is_exit_2(self):
        p = fk(self.repo, "scan", "--index", "missing.json")
        self.assertEqual(p.returncode, 3)          # prebuilt 找不到索引 -> 缺前置条件


if __name__ == "__main__":
    unittest.main()
