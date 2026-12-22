import json
import os
import unittest

from tests.helpers import ROOT  # noqa: F401
from divergence.eval import agreement

REPOS = ("saleor", "oscar", "pandera", "actual", "keystone", "refine")
VALID_LABELS = {"inconsistent", "consistent", "not_fork"}


def _rows(path):
    with open(path, encoding="utf-8") as fh:
        return [json.loads(l) for l in fh if l.strip()]


def _json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


class RealArtifactsTest(unittest.TestCase):
    def test_top10_double_annotation_schema_and_consistency(self):
        base = os.path.join(ROOT, "examples", "real", "consistency", "top10")
        a = {r["key"]: r for r in _rows(os.path.join(base, "worker-a.jsonl"))}
        b = {r["key"]: r for r in _rows(os.path.join(base, "worker-b.jsonl"))}
        adj = _rows(os.path.join(base, "adjudicated.jsonl"))
        self.assertTrue(adj)
        self.assertEqual(set(a), set(b))
        self.assertEqual({r["key"] for r in adj}, set(a))
        for r in adj:
            self.assertIn(r["label"], VALID_LABELS)
            self.assertIn(r["repo"], REPOS)
        ag = agreement(a, b)
        self.assertEqual(ag["common"], len(adj))
        self.assertGreaterEqual(ag["agree_rate"], 0.0)
        self.assertLessEqual(ag["agree_rate"], 1.0)

    def test_top10_cross_file_key_and_metric_consistency(self):
        base = os.path.join(ROOT, "examples", "real")
        adj = _rows(os.path.join(base, "consistency", "top10", "adjudicated.jsonl"))
        p10 = _rows(os.path.join(base, "historical", "precision10.jsonl"))
        adj_map = {(r["repo"], r["key"]): r["label"] for r in adj}
        p10_map = {(r["repo"], r["key"]): r["label"] for r in p10}
        self.assertEqual(p10_map, adj_map)
        for repo in REPOS:
            ev = _json(os.path.join(base, repo, "eval.json"))
            top = ev["precision"][0]
            repo_keys = {k for r, k in adj_map if r == repo}
            labels = {r["key"]: r for r in _rows(os.path.join(base, repo, "labels.jsonl"))}
            self.assertTrue(repo_keys.issubset(set(labels)))
            self.assertEqual(top["labeled"], len(repo_keys), repo)
            m = _json(os.path.join(base, repo, "metrics.json"))
            self.assertEqual(m["eval"]["precision"][0]["positive"], top["positive"])
            self.assertEqual(m["top10_double"]["labeled"], len(repo_keys))
