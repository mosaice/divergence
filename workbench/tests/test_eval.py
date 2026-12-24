import json
import os
import shutil
import tempfile
import unittest

from divergence import eval as eval_mod

from tests.helpers import copy_tiny, dv


def _fork(key, state="未判断", layers=None, score=0.5, ai=None, human=None):
    return {"key": key, "cid": "c" + key[-2:], "state": state,
            "layers": layers or ["fieldset"], "sources": [],
            "score": score, "members": [], "stale": False,
            "ai": ai or {}, "human": human or {}}


class EvalTest(unittest.TestCase):
    def test_precision_and_unlabeled(self):
        forks = [_fork("k%02d" % i, state="要处理" if i < 2 else "一致")
                 for i in range(12)]
        labels = {
            "k00": {"key": "k00", "label": "inconsistent", "origin": "ai"},
            "k01": {"key": "k01", "label": "inconsistent", "origin": "human"},
            "k02": {"key": "k02", "label": "consistent", "origin": "human"},
            "k03": {"key": "k03", "label": "not_fork", "origin": "ai"},
        }
        rep = eval_mod.evaluate(forks, labels, ks=(10, 25, 50))
        self.assertEqual(rep["total"], 12)
        self.assertEqual(rep["labeled"], 4)
        self.assertEqual(rep["unlabeled"], 8)
        p10 = rep["precision"][0]
        self.assertEqual((p10["k"], p10["labeled"], p10["positive"]), (10, 4, 2))
        self.assertEqual(p10["precision"], 0.5)
        self.assertEqual(p10["precision_strict"], 0.2)
        self.assertEqual(rep["by_origin"]["ai"], {"labeled": 2, "positive": 1, "rate": 0.5})
        self.assertEqual(rep["by_origin"]["human"], {"labeled": 2, "positive": 1, "rate": 0.5})
        self.assertEqual(rep["labels_outside_snapshot"], 0)

    def test_override_buckets(self):
        forks = [
            _fork("k01", state="要处理", layers=["fieldset", "samename"], score=0.9,
                  ai={"verdict": "fork", "consistent": "no"},
                  human={"verdict": "shared-shape", "consistent": "unknown"}),
            _fork("k02", state="要处理", layers=["fieldset"], score=0.6,
                  ai={"verdict": "fork", "consistent": "no"},
                  human={"verdict": "fork", "consistent": "yes"}),
            _fork("k03", state="待复核", layers=["samename"], score=0.2,
                  ai={"verdict": "fork", "consistent": "unknown"}),
            _fork("k04", state="非分叉", layers=["fieldset"], score=0.9,
                  ai={"verdict": "shared-shape", "consistent": "unknown"},
                  human={"verdict": "not_fork", "consistent": "yes"}),
        ]
        rep = eval_mod.evaluate(forks, {})
        ov = rep["override"]
        self.assertEqual(ov["ai_fork"], 3)
        self.assertEqual(ov["human_reviewed"], 2)
        self.assertEqual(ov["overridden"], 2)
        self.assertEqual(ov["override_rate"], 1.0)
        self.assertEqual(ov["unreviewed_ai_fork"], 1)
        self.assertEqual(ov["by_layers"]["fieldset"]["human_reviewed"], 1)
        self.assertEqual(ov["by_layers"]["fieldset+samename"]["overridden"], 1)
        self.assertEqual(ov["by_score"][">=0.8"]["override_rate"], 1.0)
        self.assertEqual(rep["pending_backlog"], 3)
        self.assertEqual(rep["states"]["要处理"], 2)
        self.assertAlmostEqual(rep["action_ratio"], 0.5)

    def test_strata_and_same_file_buckets(self):
        forks = [
            _fork("k01", layers=["fieldset", "samename"], score=0.9),
            _fork("k02", layers=["fieldset"], score=0.6),
            _fork("k03", layers=["samename"], score=0.4),
            dict(_fork("k04", layers=["fieldset"], score=0.9),
                 extra={"same_file": True}, members=["src/a.ts:1-2:f", "src/a.ts:4-5:g"]),
        ]
        labels = {
            "k01": {"key": "k01", "label": "inconsistent"},
            "k02": {"key": "k02", "label": "not_fork"},
            "k03": {"key": "k03", "label": "not_fork"},
            "k04": {"key": "k04", "label": "consistent"},
        }
        rep = eval_mod.evaluate(forks, labels)
        self.assertEqual(rep["by_layers"]["both"]["labeled"], 1)
        self.assertEqual(rep["by_layers"]["both"]["precision"], 1.0)
        self.assertEqual(rep["by_layers"]["fieldset-only"]["labeled"], 2)
        self.assertEqual(rep["by_layers"]["samename-only"]["labeled"], 1)
        self.assertEqual(rep["by_same_file"]["same_file"]["labeled"], 1)
        self.assertEqual(rep["by_same_file"]["cross_file"]["labeled"], 3)
        self.assertTrue(any(k.startswith("both|>=0.8|2-3|cross_file")
                            for k in rep["strata"]))

    def test_agreement_kappa(self):
        a = {"k1": {"label": "consistent"}, "k2": {"label": "consistent"},
             "k3": {"label": "not_fork"}, "k4": {"label": "not_fork"}}
        b = {"k1": {"label": "consistent"}, "k2": {"label": "not_fork"},
             "k3": {"label": "not_fork"}, "k4": {"label": "not_fork"}}
        ag = eval_mod.agreement(a, b)
        self.assertEqual(ag["common"], 4)
        self.assertEqual(ag["agree"], 3)
        self.assertEqual(ag["agree_rate"], 0.75)
        self.assertIsNotNone(ag["kappa"])
        self.assertEqual(eval_mod.agreement({}, {})["common"], 0)

    def test_load_labels_validation(self):
        tmp = tempfile.mkdtemp(prefix="dv_eval_labels_")
        try:
            path = os.path.join(tmp, "labels.jsonl")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(json.dumps({"key": "k1", "label": None}) + "\n")
                fh.write(json.dumps({"key": "k2", "label": "inconsistent"}) + "\n")
                fh.write(json.dumps({"key": "k2", "label": "not_fork"}) + "\n")
            rows, by_key = eval_mod.load_labels(path)
            self.assertEqual(len(rows), 3)
            self.assertEqual(set(by_key), {"k2"})
            self.assertEqual(by_key["k2"]["label"], "not_fork")   # 后写覆盖
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(json.dumps({"key": "k1", "label": "bogus"}) + "\n")
            with self.assertRaises(eval_mod.EvalError):
                eval_mod.load_labels(path)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("{not json}\n")
            with self.assertRaises(eval_mod.EvalError):
                eval_mod.load_labels(path)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class EvalCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dv_eval_cli_")
        self.repo = copy_tiny(os.path.join(self.tmp, "repo"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_eval_cli_reads_snapshot_and_labels(self):
        p = dv(self.repo, "scan", "--index", "index.scip", "--quiet")
        self.assertEqual(p.returncode, 0, p.stderr)
        p = dv(self.repo, "snapshot", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        cands_path = os.path.join(self.repo, ".divergence", "work",
                                  "30-candidates", "candidates.jsonl")
        with open(cands_path, encoding="utf-8") as fh:
            key = json.loads(fh.readline())["key"]
        labels = os.path.join(self.repo, ".divergence", "eval", "labels.jsonl")
        os.makedirs(os.path.dirname(labels), exist_ok=True)
        with open(labels, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"key": key, "label": "inconsistent",
                                 "origin": "human"}) + "\n")
        p = dv(self.repo, "eval", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        doc = json.loads(p.stdout)
        self.assertEqual(doc["total"], 1)
        self.assertEqual(doc["labeled"], 1)
        self.assertEqual(doc["precision"][0]["precision"], 1.0)
        self.assertEqual(doc["by_origin"]["human"]["positive"], 1)
        self.assertEqual(doc["snapshot"]["commit"][:7],
                         os.popen("git -C %s rev-parse --short=7 HEAD" % self.repo).read().strip())
        p = dv(self.repo, "eval")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("precision P@10=100.0%", p.stdout)
        self.assertIn("eval（真实标注精度", p.stdout)
        second = os.path.join(self.tmp, "second.jsonl")
        with open(second, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"key": key, "label": "not_fork"}) + "\n")
        p = dv(self.repo, "eval", "--second-labels", second, "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        ag = json.loads(p.stdout)["label_agreement"]
        self.assertEqual(ag["common"], 1)
        self.assertEqual(ag["agree"], 0)
        self.assertEqual(ag["kappa"], 0.0)

    def test_eval_cli_readonly_and_missing_labels(self):
        p = dv(self.repo, "eval")
        self.assertEqual(p.returncode, 2)
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".divergence")))
        p = dv(self.repo, "scan", "--index", "index.scip", "--quiet")
        self.assertEqual(p.returncode, 0, p.stderr)
        p = dv(self.repo, "snapshot", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        p = dv(self.repo, "eval")
        self.assertEqual(p.returncode, 2)
        self.assertIn("labels", p.stderr)


if __name__ == "__main__":
    unittest.main()
