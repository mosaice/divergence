import json
import os
import shutil
import tempfile
import unittest

from tests.helpers import SRC, copy_tiny  # noqa: F401

from divergence import algorithms
from divergence.algorithms import contract
from divergence.algorithms.merge import overlap_v1 as merge_mod
from divergence.config import Config
from divergence.dataset import Dataset, ListDataset
from divergence.params import ParamError, Spec


class RegistryTest(unittest.TestCase):
    def test_layers_and_merge_registered(self):
        self.assertEqual(algorithms.names("layer"), ["fieldset", "samename"])
        self.assertEqual(algorithms.names("merge"), ["overlap"])
        rows = algorithms.describe("layer") + algorithms.describe("merge")
        for r in rows:
            self.assertEqual(len(r["impl_sha"]), 12)
            self.assertTrue(r["title"])
            self.assertIsInstance(r["params"], dict)
        names_ = {(r["name"], r["version"]) for r in rows}
        self.assertEqual(names_, {("samename", 1), ("fieldset", 1), ("overlap", 1)})
        # 每个参数声明都是 Spec
        for kind, name, version in (("layer", "samename", 1), ("layer", "fieldset", 1),
                                    ("merge", "overlap", 1)):
            algo = algorithms.get(kind, name, version)
            for key, spec in algo.PARAMS.items():
                self.assertIsInstance(spec, Spec, "%s.%s" % (name, key))

    def test_get_and_resolve_errors(self):
        self.assertEqual(algorithms.get("layer", "fieldset").NAME, "fieldset")
        with self.assertRaises(algorithms.AlgorithmError) as ctx:
            algorithms.get("layer", "nope")
        self.assertIn("fieldset", str(ctx.exception))
        with self.assertRaises(algorithms.AlgorithmError) as ctx:
            algorithms.get("layer", "fieldset", 9)
        self.assertIn("可用版本", str(ctx.exception))
        with self.assertRaises(algorithms.AlgorithmError):
            algorithms.resolve_layer("fieldset")            # 必须是对象
        with self.assertRaises(algorithms.AlgorithmError):
            algorithms.resolve_layer({"name": "fieldset", "bogus": 1})
        with self.assertRaises(ParamError) as ctx:
            algorithms.resolve_layer({"name": "fieldset", "params": {"nope": 1}})
        self.assertIn("未知参数", str(ctx.exception))
        with self.assertRaises(ParamError) as ctx:
            algorithms.resolve_layer({"name": "fieldset", "params": {"top": 0}})
        self.assertIn("小于下限", str(ctx.exception))
        with self.assertRaises(ParamError):
            algorithms.resolve_layer({"name": "fieldset", "params": {"top": "x"}})
        res = algorithms.resolve_layer({"name": "fieldset", "params": {"top": 5}})
        self.assertEqual(res.params["top"], 5)
        self.assertEqual(res.params["min_shared"], 2)
        self.assertEqual(res.label, "fieldset@1")
        self.assertEqual(len(res.meta()["impl_sha"]), 12)

    def test_versions_resolve_highest(self):
        # 注册表按 name 取最高版本；显式 version 取指定版本
        algo = algorithms.get("layer", "samename")
        self.assertEqual(algo.VERSION, 1)


class ContractTest(unittest.TestCase):
    def test_group_normalization(self):
        g = contract.normalize_group({
            "members": ["src/b.ts:2-4:f", "src/a.ts:1-3:f", "src/b.ts:2-4:f"],
            "score": 1.5, "evidence": "e"})
        self.assertEqual(g["members"], ["src/a.ts:1-3:f", "src/b.ts:2-4:f"])
        self.assertEqual(g["score"], 1.0)
        with self.assertRaises(contract.ContractError):
            contract.normalize_group({"members": ["src/a.ts:1-3:f"], "score": 0.5})
        with self.assertRaises(contract.ContractError):
            contract.normalize_group({"members": ["bad", "src/a.ts:1-3:f"], "score": 0.5})
        with self.assertRaises(contract.ContractError):
            contract.normalize_group({"members": ["src/a.ts:1-3:f", "src/b.ts:1-3:g"],
                                      "score": "x"})
        with self.assertRaises(contract.ContractError):
            contract.normalize_group({"members": ["src/a.ts:1-3:f", "src/b.ts:1-3:g"],
                                      "score": 0.5, "nope": 1})
        with self.assertRaises(contract.ContractError):
            contract.normalize_groups("not-list")

    def _cand(self):
        return {
            "cid": "c001", "key": "0123456789abcdef",
            "layers": ["samename"],
            "sources": [{"kind": "layer", "name": "samename", "version": 1,
                         "score": 0.7, "evidence": "name:f"}],
            "score": 0.7, "size": 2, "evidence": "samename:name:f",
            "members": ["src/a.ts:1-2:f", "src/b.ts:1-2:f"],
        }

    def test_candidate_validation(self):
        c = contract.validate_candidate(self._cand())
        self.assertEqual(c["cid"], "c001")
        bad = self._cand(); bad.pop("sources")
        with self.assertRaises(contract.ContractError):
            contract.validate_candidate(bad)
        bad = self._cand(); bad["layers"] = []
        with self.assertRaises(contract.ContractError):
            contract.validate_candidate(bad)
        bad = self._cand(); bad["size"] = 3
        with self.assertRaises(contract.ContractError):
            contract.validate_candidate(bad)
        bad = self._cand(); bad["key"] = "short"
        with self.assertRaises(contract.ContractError):
            contract.validate_candidate(bad)
        bad = self._cand(); bad["sources"][0]["version"] = 0
        with self.assertRaises(contract.ContractError):
            contract.validate_candidate(bad)
        bad = self._cand(); bad["cid"] = "x001"
        with self.assertRaises(contract.ContractError):
            contract.validate_candidates([bad])
        dup = [self._cand(), dict(self._cand(), cid="c002")]
        with self.assertRaises(contract.ContractError):
            contract.validate_candidates(dup)


class LayerRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dv_algo_")
        self.repo = copy_tiny(os.path.join(self.tmp, "repo"))
        self.cfg = Config()
        self.data = Dataset(os.path.join(self.repo, "index.json"), self.cfg.kept)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, name, params=None):
        res = algorithms.resolve_layer({"name": name, "params": params or {}})
        out = res.algo.run(self.data, res.params)
        groups = contract.normalize_groups(out.get("groups"), where=name)
        return groups, out

    def test_samename(self):
        groups, out = self._run("samename")
        self.assertEqual(len(groups), 1)
        g = groups[0]
        self.assertEqual(len(g["members"]), 3)
        self.assertEqual(g["score"], round(2.0 / 3, 4))
        self.assertTrue(g["evidence"].startswith("name:rowHeightPx"))
        self.assertIn("src/rules.ts:3-7:rowHeightPx", g["members"])
        self.assertEqual(out["diagnostics"],
                         {"documents": 4, "definitions": 5, "groups": 1})
        self.assertEqual(out["artifacts"], {})

    def test_samename_params(self):
        groups, _ = self._run("samename", {"min_files": 4})
        self.assertEqual(groups, [])

    def test_fieldset(self):
        groups, out = self._run("fieldset")
        self.assertEqual(len(groups), 1)
        members = groups[0]["members"]
        self.assertIn("src/rules.ts:3-7:rowHeightPx", members)
        self.assertIn("src/panel.ts:3-7:rowHeightPx", members)
        self.assertNotIn("src/extra.ts:4-6:rowHeightPx", members)
        self.assertEqual(groups[0]["evidence"], "fields:heightTwips,heightRule")
        diag = out["diagnostics"]
        self.assertEqual(diag["units"], 3)          # 3 个函数；字段不再算单元
        self.assertEqual(diag["groups"], 1)
        self.assertEqual(diag["output_pairs"], 1)
        self.assertEqual(diag["features_total"], 2)
        self.assertIn("pairs.tsv", out["artifacts"])
        self.assertIn("groups.tsv", out["artifacts"])
        self.assertIn("units.tsv", out["artifacts"])
        self.assertIn("score\tshared_idf\tshared\ta\tb", out["artifacts"]["pairs.tsv"])

    def test_fieldset_params_change_output(self):
        groups, _ = self._run("fieldset", {"min_shared": 3})
        self.assertEqual(groups, [])

    def test_deterministic(self):
        a = self._run("fieldset")[0]
        b = self._run("fieldset")[0]
        self.assertEqual(a, b)

    def test_list_dataset(self):
        docs = [{"relative_path": "a.ts", "occurrences": []}]
        ds = ListDataset(docs, lambda p: p.endswith(".ts"))
        self.assertEqual(list(ds.documents()), docs)
        self.assertTrue(ds.kept("x.ts"))
        self.assertFalse(ds.kept("x.py"))


class MergeAlgoTest(unittest.TestCase):
    def setUp(self):
        self.algo = algorithms.resolve_merge({"name": "overlap"})

    def _g(self, name, members, score=0.5, evidence=""):
        return {"source": {"name": name, "version": 1},
                "group": {"members": members, "score": score, "evidence": evidence}}

    def test_merge_cross_layer(self):
        groups = [
            self._g("samename", ["src/a.ts:1-3:f", "src/b.ts:1-3:f"], 0.9, "name:f"),
            self._g("fieldset", ["src/a.ts:1-3:f", "src/b.ts:1-3:f"], 0.5, "fields:x,y"),
            self._g("samename", ["src/c.ts:1-3:g", "src/d.ts:1-3:g"], 0.4, "name:g"),
        ]
        out = self.algo.algo.run(groups, self.algo.params)
        cands = contract.validate_candidates(out["candidates"])
        self.assertEqual(len(cands), 2)
        top = cands[0]
        self.assertEqual([s["name"] for s in top["sources"]], ["fieldset", "samename"])
        self.assertEqual(top["layers"], ["fieldset", "samename"])
        self.assertEqual(top["score"], 0.9)
        self.assertEqual(top["size"], 2)
        self.assertEqual(top["cid"], "c001")
        self.assertEqual(len(top["key"]), 16)
        self.assertEqual(cands[1]["cid"], "c002")
        self.assertEqual(out["diagnostics"]["groups_in"], 3)

    def test_merge_params_cap_and_truncation(self):
        members = ["src/f%d.ts:1-2:f" % i for i in range(5)]
        groups = [self._g("samename", members, 0.2, "name:f")]
        res = algorithms.resolve_merge({"name": "overlap", "params": {"max_members": 2}})
        out = res.algo.run(groups, res.params)
        cand = contract.validate_candidates(out["candidates"])[0]
        self.assertEqual(cand["size"], 2)
        self.assertIn("成员并集截断:5->2", cand["evidence"])
        self.assertTrue(cand["extra"]["truncated"])
        self.assertEqual(out["diagnostics"]["truncated"], 1)

    def test_merge_bad_input(self):
        with self.assertRaises(ValueError):
            self.algo.algo.run([{"group": {"members": []}}], self.algo.params)

    def test_merge_params_validation(self):
        with self.assertRaises(ParamError):
            algorithms.resolve_merge({"name": "overlap",
                                      "params": {"cross_layer_overlap_min": 2.0}})
        with self.assertRaises(ParamError):
            algorithms.resolve_merge({"name": "overlap", "params": {"nope": 1}})


if __name__ == "__main__":
    unittest.main()
