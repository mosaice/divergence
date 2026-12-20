import json
import os
import shutil
import tempfile
import unittest

from tests.helpers import SRC, copy_tiny, dv  # noqa: F401


class BenchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dv_bench_")
        self.repo = copy_tiny(os.path.join(self.tmp, "repo"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _bench(self, *args):
        return dv(self.repo, "bench", "--index", "index.json", "--quiet", *args)

    def test_report_structure_and_recall(self):
        p = self._bench("--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        report = json.loads(p.stdout)
        self.assertEqual(report["seed"], 0)
        self.assertGreaterEqual(report["clone_units"], 2)
        self.assertEqual(report["clone_docs"], report["clone_units"] * 2)
        self.assertEqual(set(report["recall"]), {"fieldset@1", "samename@1"})
        same = report["recall"]["samename@1"]
        self.assertEqual(same["by_variant"]["rename"], 0.0)   # 同名层抓不到改名
        self.assertGreater(same["by_variant"]["copy"], 0.0)
        fs = report["recall"]["fieldset@1"]
        self.assertGreater(fs["by_variant"]["copy"], 0.0)
        self.assertGreater(fs["overall"], 0.0)
        for label in report["recall"]:
            self.assertIn("seconds", report["cost"][label])
            self.assertIn("diagnostics", report["cost"][label])
        self.assertEqual(report["labels"]["ai_judged"], 0)
        self.assertIsNone(report["labels"]["ai_fork_rate"])

    def test_deterministic(self):
        a = json.loads(self._bench("--json").stdout)
        b = json.loads(self._bench("--json").stdout)
        self.assertEqual(a["recall"], b["recall"])
        self.assertEqual({k: v["groups"] for k, v in a["cost"].items()},
                         {k: v["groups"] for k, v in b["cost"].items()})

    def test_layers_subset_and_clone_count(self):
        p = self._bench("--json", "--layers", "samename@1", "--clones", "2", "--seed", "1")
        self.assertEqual(p.returncode, 0, p.stderr)
        report = json.loads(p.stdout)
        self.assertEqual(set(report["recall"]), {"samename@1"})
        self.assertEqual(report["clone_units"], 2)
        self.assertEqual(report["seed"], 1)

    def test_out_file_and_text_output(self):
        out = os.path.join(self.tmp, "bench.json")
        p = self._bench("--out", out)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("bench（seed=0", p.stdout)
        with open(out, encoding="utf-8") as fh:
            report = json.load(fh)
        self.assertIn("recall", report)

    def test_errors(self):
        p = dv(self.repo, "bench", "--index", "nope.json", "--quiet")
        self.assertEqual(p.returncode, 2)
        self.assertIn("索引不存在", p.stderr)
        p = self._bench("--layers", "nope@1")
        self.assertEqual(p.returncode, 2)
        self.assertIn("未知算法", p.stderr)


if __name__ == "__main__":
    unittest.main()
