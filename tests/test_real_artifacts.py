import json
import os
import unittest

from tests.helpers import ROOT  # noqa: F401
from divergence.eval import agreement

REPOS = ("saleor", "oscar", "pandera", "actual", "keystone", "refine")


def _rows(path):
    return [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]


class RealArtifactsTest(unittest.TestCase):
    def test_top10_double_annotation_counts_and_agreement(self):
        base = os.path.join(ROOT, "examples", "real", "consistency", "top10")
        a = {r["key"]: r for r in _rows(os.path.join(base, "worker-a.jsonl"))}
        b = {r["key"]: r for r in _rows(os.path.join(base, "worker-b.jsonl"))}
        adj = _rows(os.path.join(base, "adjudicated.jsonl"))
        self.assertEqual(len(a), 60)
        self.assertEqual(len(b), 60)
        self.assertEqual(len(adj), 60)
        ag = agreement(a, b)
        self.assertEqual(ag["common"], 60)
        self.assertEqual(ag["agree"], 50)
        self.assertEqual(ag["agree_rate"], 0.8333)
        self.assertEqual(ag["kappa"], 0.7453)
        counts = {}
        for r in adj:
            counts[r["label"]] = counts.get(r["label"], 0) + 1
        self.assertEqual(counts, {"inconsistent": 13, "consistent": 21, "not_fork": 26})

    def test_top10_labels_coverage_and_precision(self):
        base = os.path.join(ROOT, "examples", "real")
        p10 = _rows(os.path.join(base, "historical", "precision10.jsonl"))
        self.assertEqual(len(p10), 60)
        labeled = [r for r in p10 if r["label"] in ("inconsistent", "consistent", "not_fork")]
        self.assertEqual(len(labeled), 60)
        pos = [r for r in labeled if r["label"] == "inconsistent"]
        self.assertEqual(len(pos), 13)
        adj_keys = {(r["repo"], r["key"]) for r in _rows(os.path.join(
            base, "consistency", "top10", "adjudicated.jsonl"))}
        self.assertEqual({(r["repo"], r["key"]) for r in p10}, adj_keys)
        for repo in REPOS:
            ev = json.load(open(os.path.join(base, repo, "eval.json"), encoding="utf-8"))
            top = ev["precision"][0]
            self.assertEqual(top["labeled"], 10, repo)
            labels = {r["key"]: r for r in _rows(os.path.join(base, repo, "labels.jsonl"))}
            self.assertTrue(all(k in labels for _repo, k in adj_keys if _repo == repo))
            m = json.load(open(os.path.join(base, repo, "metrics.json"), encoding="utf-8"))
            self.assertEqual(m["eval"]["precision"][0]["positive"], top["positive"])
            self.assertEqual(m["top10_double"]["labeled"], 10)
