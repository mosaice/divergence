import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.helpers import ROOT, copy_tiny

SCRIPT = os.path.join(ROOT, "scripts", "synthetic_eval.py")


class SyntheticEvalTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dv_synth_")
        self.repo = copy_tiny(os.path.join(self.tmp, "repo"))
        # tiny 索引放在 work/10-index/index.scip，脚本默认读取该路径
        os.makedirs(os.path.join(self.repo, ".divergence", "work", "10-index"))
        shutil.copyfile(os.path.join(self.repo, "index.scip"),
                        os.path.join(self.repo, ".divergence", "work", "10-index",
                                     "index.scip"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_synthetic_recall_at_k(self):
        p = subprocess.run([sys.executable, SCRIPT, "--repo", self.repo,
                            "--samples", "2", "--seed", "0", "--json"],
                           cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        doc = json.loads(p.stdout)
        self.assertEqual(doc["samples"], 2)
        self.assertGreaterEqual(doc["planted"], doc["samples"])
        self.assertEqual(set(doc["recall_at"]), {"10", "25", "50"})
        self.assertIn("error_analysis", doc)
        self.assertIn("copy", doc["error_analysis"]["10"]["by_variant"])
        self.assertEqual(set(doc["error_analysis"]["10"]["by_variant"]["copy"]),
                         {"hit", "ranked_low", "not_candidate"})
        for k in ("10", "25", "50"):
            self.assertIn("copy", doc["recall_at"][k]["by_variant"])
            self.assertIn("branch_change", doc["recall_at"][k]["by_variant"])
        # 同名 copy 克隆应能被当前排序抓到（tiny 候选很少）
        self.assertGreater(doc["recall_at"]["10"]["by_variant"]["copy"], 0.0)

    def test_missing_index_fails(self):
        os.remove(os.path.join(self.repo, ".divergence", "work", "10-index", "index.scip"))
        p = subprocess.run([sys.executable, SCRIPT, "--repo", self.repo],
                           cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True)
        self.assertEqual(p.returncode, 2)
        self.assertIn("找不到索引", p.stderr)


if __name__ == "__main__":
    unittest.main()
