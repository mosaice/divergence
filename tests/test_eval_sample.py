import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.helpers import ROOT, copy_tiny, dv

SCRIPT = os.path.join(ROOT, "scripts", "eval_sample.py")


class EvalSampleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dv_sample_")
        self.repo = copy_tiny(os.path.join(self.tmp, "repo"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_sample_is_stratified_deterministic_and_keeps_top(self):
        p = dv(self.repo, "scan", "--index", "index.json", "--quiet")
        self.assertEqual(p.returncode, 0, p.stderr)
        p = dv(self.repo, "snapshot", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        out1 = os.path.join(self.tmp, "sample1.jsonl")
        out2 = os.path.join(self.tmp, "sample2.jsonl")
        for out in (out1, out2):
            p = subprocess.run([sys.executable, SCRIPT, "--repo", self.repo,
                                "--out", out, "--total", "1", "--include-top", "1",
                                "--seed", "0", "--json"],
                               cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               universal_newlines=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            doc = json.loads(p.stdout)
            self.assertEqual(doc["total"], 1)   # tiny 只有 1 个候选，top 已覆盖
            self.assertEqual(doc["snapshot"], json.loads(dv(self.repo, "snapshot", "--json").stdout)["meta"]["name"])
        with open(out1, encoding="utf-8") as fh:
            row1 = json.loads(fh.readline())
        with open(out2, encoding="utf-8") as fh:
            row2 = json.loads(fh.readline())
        self.assertEqual(row1, row2)
        self.assertIn("stratum", row1)
        self.assertIsNone(row1["label"])
        self.assertIn("same_file", row1)

    def test_missing_snapshot_fails(self):
        out = os.path.join(self.tmp, "s.jsonl")
        p = subprocess.run([sys.executable, SCRIPT, "--repo", self.repo, "--out", out],
                           cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True)
        self.assertEqual(p.returncode, 2)
        self.assertFalse(os.path.exists(out))


if __name__ == "__main__":
    unittest.main()
