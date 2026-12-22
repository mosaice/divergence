import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest

from tests.helpers import SRC, ROOT  # noqa: F401

from divergence.judge import provider


def _load_script():
    path = os.path.join(ROOT, "scripts", "judge_calib.py")
    spec = importlib.util.spec_from_file_location("judge_calib_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    scripts = os.path.dirname(path)
    sys.path.insert(0, scripts)
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.path.remove(scripts)
    return mod


class JudgeCalibTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dv_calib_")
        self.mod = _load_script()
        self.bundle = os.path.join(self.tmp, "b.md")
        with open(self.bundle, "w", encoding="utf-8") as fh:
            fh.write("# 分叉候选 k1\n")
        self.rows = [{
            "id": "actual:c075", "repo": "actual", "cid": "c075", "key": "k1",
            "members": ["src/a.ts:1-2:getSyncError"],
            "label": "inconsistent", "sources": ["independent50", "c075"],
            "bundle": self.bundle,
        }]

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_no_endpoint_is_explicit_placeholder(self):
        report = self.mod.run_calibration(self.rows, self.tmp)
        self.assertFalse(report["verified"])
        self.assertEqual(report["reason"], "judge 未验证（缺端点）")
        self.assertEqual(report["manifest"]["total"], 1)
        self.assertEqual(report["manifest"]["labels"]["inconsistent"], 1)
        self.assertEqual(report["prompt_sha"], provider.prompt_sha())
        self.assertEqual(report["judged"], 0)
        self.assertIsNone(report["validate_pass_rate"])
        self.assertEqual(report["tokens"]["total"], 0)
        self.assertIsNone(report["c075"])

    def test_fake_endpoint_outputs_confusion_tokens_and_validate(self):
        calls = []

        def fake(ep, key, model, system, user, timeout=120):
            calls.append((model, system, user, timeout))
            doc = {
                "verdict": "fork", "consistent": "no", "severity": "high",
                "confidence": "high", "title": "getSyncError 分支不一致",
                "impact": "缺少 invalid-schema 分支", "fact": "同函数两处实现",
                "diff_points": [{"when": "invalid-schema",
                                 "a": {"ref": "src/a.ts:1", "result": "x"},
                                 "b": {"ref": "src/a.ts:2", "result": "y"}}],
                "divergence": "src/a.ts:1 有分支，src/a.ts:2 缺失",
                "evidence": ["src/a.ts:1 实现", "src/a.ts:2 实现"],
                "extra_reads": 0,
            }
            return "```json\n%s\n```" % json.dumps(doc), {
                "prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}
        report = self.mod.run_calibration(
            self.rows, self.tmp, endpoint="http://x/v1", model="m1",
            api_key="k", timeout=7, completer=fake)
        self.assertTrue(report["verified"])
        self.assertEqual(report["model"], "m1")
        self.assertEqual(report["prompt_sha"], provider.prompt_sha())
        self.assertEqual(report["judged"], 1)
        self.assertEqual(report["validate_pass_rate"], 1.0)
        self.assertEqual(report["tokens"], {"prompt": 100, "completion": 20, "total": 120})
        self.assertEqual(report["confusion"], {"inconsistent->inconsistent": 1})
        self.assertEqual(report["agreement"]["agree_rate"], 1.0)
        self.assertEqual(report["c075"]["label"], "inconsistent")
        self.assertEqual(report["c075"]["verdict"], "fork")
        self.assertEqual(calls[0][0], "m1")
        self.assertEqual(calls[0][3], 7)
        self.assertIn("R-A 组边界", calls[0][1])
        self.assertIn("# 分叉候选 k1", calls[0][2])

    def test_missing_bundle_is_reported_not_crash(self):
        rows = [dict(self.rows[0], bundle=os.path.join(self.tmp, "nope.md"))]
        report = self.mod.run_calibration(rows, self.tmp, endpoint="http://x/v1",
                                          model="m1", api_key="k",
                                          completer=lambda *a, **k: ("{}", {}))
        self.assertEqual(report["judged"], 0)
        self.assertFalse(report["verified"])
        self.assertEqual(report["missing_bundles"][0]["key"], "k1")

    def test_verdict_to_label(self):
        self.assertEqual(self.mod.verdict_to_label(
            {"verdict": "fork", "consistent": "no"}), "inconsistent")
        self.assertEqual(self.mod.verdict_to_label(
            {"verdict": "fork", "consistent": "yes"}), "consistent")
        self.assertEqual(self.mod.verdict_to_label(
            {"verdict": "fork", "consistent": "unknown"}), "consistent")
        self.assertEqual(self.mod.verdict_to_label(
            {"verdict": "shared-shape"}), "not_fork")
        self.assertEqual(self.mod.verdict_to_label({"verdict": "unsure"}), "unsure")



class CommittedArtifactsTest(unittest.TestCase):
    def test_manifest_and_placeholder_report_present(self):
        mod = _load_script()
        root = ROOT
        manifest = os.path.join(root, "examples", "real", "consistency",
                                "judge_calib", "manifest.jsonl")
        rows = mod.load_manifest(manifest)
        self.assertEqual(len(rows), 106)
        self.assertTrue(any("c075" in r.get("sources", []) for r in rows))
        self.assertEqual(sum(1 for r in rows if "independent50" in r.get("sources", [])), 50)
        self.assertEqual(sum(1 for r in rows if "top10" in r.get("sources", [])), 60)
        report = json.load(open(os.path.join(
            root, "examples", "real", "consistency", "judge_calib", "report.json"),
            encoding="utf-8"))
        self.assertTrue(report["verified"])
        self.assertEqual(report["model"], "group/standard")
        self.assertEqual(report["endpoint"], "http://127.0.0.1:3425/v1")
        self.assertEqual(report["prompt_sha"], provider.prompt_sha())
        self.assertEqual(report["counts"]["judged"], 106)
        self.assertEqual(report["counts"]["validate_passed"], 106)
        self.assertEqual(report["per_split"]["union"]["agreement"], 73)
        self.assertEqual(report["per_split"]["union"]["kappa"], 0.5213)
        self.assertEqual(report["per_split"]["top10"]["agreement"], 46)
        self.assertEqual(report["per_split"]["top10"]["kappa"], 0.649)
        self.assertEqual(report["per_split"]["top10"]["inconsistent"]["precision"], 0.75)
        self.assertEqual(report["per_split"]["top10"]["inconsistent"]["recall"], 0.9231)
        self.assertEqual(report["per_split"]["indep50"]["agreement"], 29)
        self.assertEqual(report["per_split"]["indep50"]["kappa"], 0.2527)
        self.assertEqual(report["per_split"]["indep50"]["fork_binary"]["precision"], 0.2963)
        self.assertEqual(report["c075"]["verdict"], "fork")
        self.assertEqual(report["c075"]["consistent"], "no")
        self.assertEqual(report["c075"]["judge"], "inconsistent")
        self.assertGreaterEqual(len(report["c075"]["diff_points"]), 3)
        jroot = os.path.join(root, "examples", "real", "consistency",
                             "judge_calib", "judgments")
        files = []
        for dirpath, _dirs, names in os.walk(jroot):
            files.extend(n for n in names if n.endswith(".json"))
        self.assertEqual(len(files), 106)
        self.assertTrue(os.path.isfile(os.path.join(
            root, "examples", "real", "consistency", "judge_calib", "summary.md")))

if __name__ == "__main__":
    unittest.main()
