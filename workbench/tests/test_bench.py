import json
import os
import shutil
import tempfile
import unittest

from divergence import store
from divergence.jsonio import write_json
from divergence.judge import provider as judge_provider
from divergence.layout import Layout

from tests.helpers import SRC, copy_tiny, dv  # noqa: F401


class BenchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dv_bench_")
        self.repo = copy_tiny(os.path.join(self.tmp, "repo"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _bench(self, *args):
        return dv(self.repo, "bench", "--index", "index.scip", "--quiet", *args)

    def test_report_structure_and_recall(self):
        p = self._bench("--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        report = json.loads(p.stdout)
        self.assertEqual(report["seed"], 0)
        self.assertGreaterEqual(report["clone_units"], 2)
        self.assertEqual(report["clone_docs"],
                         report["clone_units"] * len(report["variants"]))
        self.assertEqual(set(report["recall"]), {"fieldset@8", "samename@1"})
        same = report["recall"]["samename@1"]
        self.assertEqual(same["by_variant"]["rename"], 0.0)   # 同名层抓不到改名
        self.assertGreater(same["by_variant"]["copy"], 0.0)
        fs = report["recall"]["fieldset@8"]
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

    def test_fixture_recall_values(self):
        """字段不算单元后：夹具里 3 个函数单元；预期精确分数。"""
        report = json.loads(self._bench("--json").stdout)
        self.assertEqual(report["clone_units"], 3)
        self.assertEqual(report["clone_docs"],
                         report["clone_units"] * len(report["variants"]))
        self.assertEqual(report["recall"]["samename@1"]["by_variant"],
                         {"copy": 1.0, "rename": 0.0, "rename_fields": 0.0,
                          "const_change": 0.0, "rename_fields_const": 0.0})
        self.assertEqual(report["recall"]["fieldset@8"]["by_variant"],
                         {"copy": 0.6667, "rename": 0.6667, "rename_fields": 0.6667,
                          "const_change": 0.6667, "rename_fields_const": 0.6667})

    def test_labels_ignore_orphan_and_stale(self):
        p = dv(self.repo, "scan", "--index", "index.scip", "--quiet")
        self.assertEqual(p.returncode, 0, p.stderr)
        lay = Layout(self.repo)
        cand = store.read_candidates(lay)[0]
        key = cand["key"]
        sha = store.read_bundles_hashes(lay)[key]
        write_json(lay.verdict_path(key), {
            "key": key, "cid": cand["cid"], "bundle_sha": sha,
            "prompt_sha": judge_provider.prompt_sha(),
            "verdict": "fork", "consistent": "no"})
        write_json(os.path.join(lay.judge_dir, "deadbeefdeadbeef.json"),
                   {"key": "deadbeefdeadbeef", "verdict": "unrelated"})
        report = json.loads(self._bench("--json").stdout)
        labels = report["labels"]
        self.assertEqual(labels["ai_judged"], 1)
        self.assertEqual(labels["ai_verdicts"], {"fork": 1})
        self.assertEqual(labels["ai_fork_rate"], 1.0)
        self.assertEqual(labels["orphan_ignored"], 1)
        self.assertEqual(labels["stale_ignored"], 0)
        self.assertEqual(labels["verdict_files_total"], 2)
        # 过期的判断（bundle_sha 不符）不计入，只计 stale
        write_json(lay.verdict_path(key), {
            "key": key, "cid": cand["cid"], "bundle_sha": "0" * 40,
            "prompt_sha": judge_provider.prompt_sha(),
            "verdict": "fork", "consistent": "no"})
        labels = json.loads(self._bench("--json").stdout)["labels"]
        self.assertEqual(labels["ai_judged"], 0)
        self.assertIsNone(labels["ai_fork_rate"])
        self.assertEqual(labels["stale_ignored"], 1)
        self.assertEqual(labels["orphan_ignored"], 1)

    def test_cli_layers_keep_config_params(self):
        with open(os.path.join(self.repo, "divergence.json"), "w", encoding="utf-8") as fh:
            json.dump({"layers": [{"name": "fieldset",
                                   "params": {"min_shared": 5}}]}, fh)
        p = self._bench("--json", "--layers", "fieldset@8")
        self.assertEqual(p.returncode, 0, p.stderr)
        report = json.loads(p.stdout)
        self.assertEqual(report["recall"]["fieldset@8"]["overall"], 0.0)

    def test_errors(self):
        p = dv(self.repo, "bench", "--index", "nope.json", "--quiet")
        self.assertEqual(p.returncode, 2)
        self.assertIn("索引不存在", p.stderr)
        p = self._bench("--layers", "nope@1")
        self.assertEqual(p.returncode, 2)
        self.assertIn("未知算法", p.stderr)


if __name__ == "__main__":
    unittest.main()
