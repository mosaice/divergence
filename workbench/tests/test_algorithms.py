import os
import shutil
import tempfile
import unittest
from unittest import mock

from divergence import algorithms
from divergence.algorithms import contract
from divergence.algorithms.fieldset import core as fieldset_core
from divergence.config import Config
from divergence.dataset import Dataset, ListDataset
from divergence.params import ParamError, Spec

from tests.helpers import SRC, copy_tiny  # noqa: F401


class RegistryTest(unittest.TestCase):
    def test_layers_and_merge_registered(self):
        self.assertEqual(algorithms.names("layer"), ["ast_shape", "fieldset", "name_sim", "samename"])
        self.assertEqual(algorithms.names("merge"), ["overlap"])
        rows = algorithms.describe("layer") + algorithms.describe("merge")
        names_ = {(r["name"], r["version"]) for r in rows}
        # 只注册当前（最新）版本，不保留旧版本实现
        self.assertEqual(names_, {("samename", 1), ("fieldset", 8),
                                  ("ast_shape", 1), ("name_sim", 2),
                                  ("overlap", 8)})
        for r in rows:
            self.assertEqual(len(r["impl_sha"]), 12)
            self.assertTrue(r["title"])
            self.assertIsInstance(r["params"], dict)
        # 每个参数声明都是 Spec
        for kind, name, version in (("layer", "samename", 1), ("layer", "fieldset", 8),
                                    ("layer", "ast_shape", 1), ("layer", "name_sim", 2),
                                    ("merge", "overlap", 8)):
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
        self.assertEqual(res.label, "fieldset@8")       # 名字省略 → 当前版本
        with self.assertRaises(algorithms.AlgorithmError):
            algorithms.resolve_layer({"name": "fieldset", "version": 1})
        self.assertEqual(len(res.meta()["impl_sha"]), 12)

    def test_only_latest_versions_registered(self):
        # 行为版本仍记录在注册项里，但旧实现不注册、不兼容
        self.assertEqual(algorithms.get("layer", "samename").VERSION, 1)
        self.assertEqual(algorithms.get("layer", "fieldset").VERSION, 8)
        self.assertEqual(algorithms.get("layer", "ast_shape").VERSION, 1)
        self.assertEqual(algorithms.get("merge", "overlap").VERSION, 8)
        with self.assertRaises(algorithms.AlgorithmError):
            algorithms.get("merge", "overlap", 7)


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
            contract.normalize_group({"members": ["src/a.ts:1-3:f", "src/b.ts:1-3:g"],
                                      "score": float("nan")})
        with self.assertRaises(contract.ContractError):
            contract.normalize_group({"members": ["src/a.ts:abc-xyz:f", "src/b.ts:1-3:g"],
                                      "score": 0.5})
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
        bad = self._cand(); bad["members"] = ["src/a.ts:1-2:f", "src/a.ts:2-3:f"]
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
        self.data = Dataset(os.path.join(self.repo, "index.scip"), self.cfg.kept,
                            repo=self.repo)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, name, params=None, version=None):
        entry = {"name": name, "params": params or {}}
        if version is not None:
            entry["version"] = version
        res = algorithms.resolve_layer(entry)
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

    def test_samename_deterministic_group_sorting(self):
        # alpha has 3 files (score 0.6667), beta and zeta have 2 files (score 1.0)
        docs = [
            _syn_doc("src/f1.ts", [("alpha", [], 0, 2), ("zeta", [], 5, 7)]),
            _syn_doc("src/f2.ts", [("alpha", [], 0, 2), ("zeta", [], 5, 7)]),
            _syn_doc("src/f3.ts", [("alpha", [], 0, 2), ("beta", [], 5, 7)]),
            _syn_doc("src/f4.ts", [("beta", [], 0, 2)]),
        ]
        ds = ListDataset(docs, lambda p: True)
        res = algorithms.resolve_layer({"name": "samename"})
        groups = res.algo.run(ds, res.params)["groups"]
        # score desc: zeta (1.0, src/f1..f2) < beta (1.0, src/f3..f4) by members asc, then alpha (0.6667)
        names = [g["members"][0].rsplit(":", 1)[-1] for g in groups]
        self.assertEqual(names, ["zeta", "beta", "alpha"])

    def test_fieldset(self):
        groups, out = self._run("fieldset")
        self.assertEqual(len(groups), 1)
        members = groups[0]["members"]
        self.assertIn("src/rules.ts:3-7:rowHeightPx", members)
        self.assertIn("src/panel.ts:3-7:rowHeightPx", members)
        self.assertNotIn("src/extra.ts:4-6:rowHeightPx", members)
        self.assertIn("fields:heightRule,heightTwips", groups[0]["evidence"])
        self.assertIn("literals:num:12700", groups[0]["evidence"])
        diag = out["diagnostics"]
        self.assertEqual(diag["units"], 3)          # 3 个函数；字段不再算单元
        self.assertEqual(diag["groups"], 1)
        self.assertEqual(diag["output_pairs"], 1)
        self.assertEqual(diag["features_total"], 4)
        self.assertEqual(diag["literal_features"], 2)
        self.assertEqual(out["artifacts"], {})

    def test_fieldset_params_change_output(self):
        groups, _ = self._run("fieldset", {"min_shared": 5})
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
        return {"source": {"name": name, "version": 3},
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
        self.assertEqual(top["score"], 0.5)   # 有 fieldset 来源时 score=证据强度
        self.assertEqual(top["size"], 2)
        self.assertEqual(top["cid"], "c001")
        self.assertEqual(len(top["key"]), 16)
        self.assertEqual(cands[1]["cid"], "c002")
        self.assertEqual(out["diagnostics"]["groups_in"], 3)

    def test_merge_params_cap_and_truncation(self):
        members = ["src/f%d.ts:1-2:f" % i for i in range(5)]
        groups = [self._g("samename", members, 0.2, "name:f")]
        res = algorithms.resolve_merge({"name": "overlap",
                                        "params": {"max_members": 2}})
        out = res.algo.run(groups, res.params)
        cand = contract.validate_candidates(out["candidates"])[0]
        self.assertEqual(cand["size"], 2)
        self.assertNotIn("成员并集截断", cand["evidence"])
        self.assertNotIn("省略:", cand["evidence"])
        self.assertNotIn("omitted", cand)
        self.assertEqual(len(cand["extra"]["omitted"]), 3)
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
        with self.assertRaises(ParamError):
            algorithms.resolve_merge({"name": "overlap",
                                      "params": {"overlap_mode": "min"}})


# ---------- v2 专项：字面量 / complete-link / 同文件 / merge ----------

_SYN_PKG = "scip-typescript npm t 0.1.0"


def _syn_sym(path, name):
    return "%s src/`%s`/%s()." % (_SYN_PKG, path, name)


def _syn_feat(name):
    return "%s src/`src/types.ts`/%s." % (_SYN_PKG, name)


def _syn_doc(path, units):
    """units: [(名字, [特征名], 起始行0基, 结束行0基)]。"""
    occs = []
    for name, feats, s0, e0 in units:
        occs.append({"symbol": _syn_sym(path, name), "symbol_roles": 1,
                     "range": [s0, 0, s0, len(name)],
                     "enclosing_range": [s0, 0, e0, 1]})
        for k, feat in enumerate(feats):
            occs.append({"symbol": _syn_feat(feat), "symbol_roles": 0,
                         "range": [s0 + 1 + k, 4, s0 + 1 + k, 4 + len(feat)]})
    for feat in sorted({f for _n, fs, _s, _e in units for f in fs}):
        occs.append({"symbol": _syn_feat(feat), "symbol_roles": 1,
                     "range": [0, 0, 0, len(feat)]})
    return {"relative_path": path, "occurrences": occs}


def _syn_dataset(docs, sources=None):
    paths = {d["relative_path"] for d in docs}
    return ListDataset(docs, lambda p: True,
                       sources={p: [] for p in paths} if sources is None else sources)


class FieldsetV5Test(unittest.TestCase):
    def _run(self, data, **params):
        p = {"min_shared": 2, "max_df": 0.0002, "max_df_abs": 500,
             "df_floor": 8, "top": 2000, "max_group": 30, "ast_gate": True}
        p.update(params)
        from divergence.algorithms.fieldset import v8 as v8mod
        specs = v8mod.FieldsetV8.PARAMS
        resolved = {k: spec.check(p[k], k) for k, spec in specs.items()}
        out = v8mod.FieldsetV8().run(data, resolved)
        return contract.normalize_groups(out["groups"], where="fieldset@8"), out

    def test_single_field_plus_literal_becomes_candidate(self):
        a = "if (k === \"CN\") return 0.13;"
        b = "if (k === \"CN\") return 0.15;"
        docs = [
            _syn_doc("src/a.ts", [("calcA", ["onlyField"], 0, 2)]),
            _syn_doc("src/b.ts", [("calcB", ["onlyField"], 0, 2)]),
            _syn_doc("src/c.ts", [("other", [], 0, 2)]),   # 让 df < n，idf > 0
        ]
        data = _syn_dataset(docs, {"src/a.ts": [a], "src/b.ts": [b], "src/c.ts": []})
        groups, _ = self._run(data)
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0]["members"]), 2)
        self.assertIn("fields:onlyField", groups[0]["evidence"])
        self.assertIn("literals:", groups[0]["evidence"])
        self.assertIn("str:CN", groups[0]["evidence"])
        # 只有同一个字段、字面量不同 → literal_diff 也算证据（1 符号 + 字面量差异）
        diff = _syn_dataset([
            _syn_doc("src/a.ts", [("calcA", ["onlyField"], 0, 2)]),
            _syn_doc("src/b.ts", [("calcB", ["onlyField"], 0, 2)]),
            _syn_doc("src/c.ts", [("other", [], 0, 2)]),
        ], {"src/a.ts": [a],
            "src/b.ts": ["if (k === \"US\") return 0.15;"],
            "src/c.ts": []})
        dgroups, _ = self._run(diff)
        self.assertEqual(len(dgroups), 1)
        self.assertTrue(dgroups[0]["extra"]["literal_diff"])
        self.assertGreater(dgroups[0]["extra"]["literal_diff_signal"], 0)

    def test_complete_link_prevents_chain_merge(self):
        docs = [
            _syn_doc("src/a.ts", [("A", ["f1", "f2"], 0, 3)]),
            _syn_doc("src/b.ts", [("B", ["f1", "f2", "f3", "f4"], 0, 5)]),
            _syn_doc("src/c.ts", [("C", ["f3", "f4"], 0, 3)]),
        ]
        data = _syn_dataset(docs)
        groups, _ = self._run(data)
        for g in groups:
            names = [m.rsplit(":", 1)[-1] for m in g["members"]]
            self.assertFalse("A" in names and "C" in names, names)  # A 和 C 没有共同特征
        self.assertTrue(groups)

    def test_score_not_saturated_and_distinguishes(self):
        a = "if (k === \"CN\") return 0.13;"
        docs = [
            _syn_doc("src/a.ts", [("a", ["f1", "f2"], 0, 2)]),
            _syn_doc("src/b.ts", [("b", ["f1", "f2"], 0, 2)]),
            _syn_doc("src/c.ts", [("c", ["f3", "f4", "f5", "f6"], 0, 2)]),
            _syn_doc("src/d.ts", [("d", ["f3", "f4", "f5", "f6"], 0, 2)]),
        ]
        data = _syn_dataset(docs, {"src/a.ts": ["", ""], "src/b.ts": ["", ""],
                                   "src/c.ts": [a], "src/d.ts": [a]})
        groups, _ = self._run(data)
        self.assertEqual(len(groups), 2)
        scores = {g["score"] for g in groups}
        self.assertEqual(len(scores), 2)
        self.assertTrue(all(s < 1.0 for s in scores), scores)
        by_name = {g["members"][0].rsplit(":", 1)[-1]: g for g in groups}
        self.assertFalse(by_name["a"]["extra"]["has_literals"])
        self.assertTrue(by_name["c"]["extra"]["has_literals"])
        self.assertGreater(by_name["c"]["score"], by_name["a"]["score"])
        self.assertGreater(by_name["c"]["extra"]["shared"], by_name["a"]["extra"]["shared"])

    def test_one_sided_literal_diff_does_not_bypass_min_shared(self):
        docs = [
            _syn_doc("src/a.ts", [("calcA", ["onlyField"], 0, 2)]),
            _syn_doc("src/b.ts", [("calcB", ["onlyField"], 0, 2)]),
            _syn_doc("src/c.ts", [("other", [], 0, 2)]),
        ]
        data = _syn_dataset(docs, {"src/a.ts": ['return "CN";'], "src/b.ts": [""], "src/c.ts": []})
        groups, _ = self._run(data)
        self.assertEqual(groups, [])

    def test_literal_only_pair_not_double_counted_to_80pct(self):
        docs = [
            _syn_doc("src/a.ts", [("a", [], 0, 2)]),
            _syn_doc("src/b.ts", [("b", [], 0, 2)]),
            _syn_doc("src/c.ts", [("other", [], 0, 2)]),
        ]
        data = _syn_dataset(docs, {
            "src/a.ts": ['return "utf-8", 200;'],
            "src/b.ts": ['return "utf-8", 200;'],
            "src/c.ts": [],
        })
        groups, _ = self._run(data)
        self.assertEqual(len(groups), 1)
        self.assertLess(groups[0]["score"], 0.70)

    def test_same_file_pairs_are_found(self):
        docs = [_syn_doc("src/one.ts", [("f", ["s1", "s2"], 0, 3),
                                         ("g", ["s1", "s2"], 5, 8)]),
                _syn_doc("src/two.ts", [("other", [], 0, 2)])]
        data = _syn_dataset(docs)
        groups, _ = self._run(data)
        self.assertEqual(len(groups), 1)
        self.assertEqual({m.rsplit(":", 1)[-1] for m in groups[0]["members"]},
                         {"f", "g"})

    def test_producer_consumer_flagged_by_fieldset_v6(self):
        docs = [
            _syn_doc("src/w.py", [("make", [], 0, 4)]),
            _syn_doc("src/r.py", [("read", [], 0, 5)]),
            _syn_doc("src/o.py", [("other", [], 0, 2)]),
        ]
        w_src = [
            "def make(a, b, c, d):",
            "    if a > 2:",
            "        return {'alpha': a, 'beta': b, 'gamma': c, 'delta': d}",
            "    return {'alpha': 0, 'beta': 0, 'gamma': 0, 'delta': 0}",
        ]
        r_src = [
            "def read(x):",
            "    if x['alpha'] and x['beta']:",
            "        return x['gamma'] + x['delta'] + 6",
            "    return 0",
        ]
        data = _syn_dataset(docs, {"src/w.py": w_src, "src/r.py": r_src, "src/o.py": []})
        groups, out = self._run(data)
        self.assertEqual(len(groups), 1)
        self.assertTrue(groups[0]["extra"]["producer_consumer"])
        self.assertEqual(out["diagnostics"]["producer_consumer_groups"], 1)

    def test_deterministic_sym_interning_and_feat_name_tie_breaks(self):
        # Two datasets with identical symbols encountered in opposite order
        doc_za = [
            _syn_doc("src/a.ts", [("fA", ["zField", "aField"], 0, 3)]),
            _syn_doc("src/b.ts", [("fB", ["zField", "aField"], 0, 3)]),
            _syn_doc("src/c.ts", [("fC", ["zField", "aField"], 0, 3)]),
            _syn_doc("src/d.ts", [("other", [], 0, 2)]),
        ]
        doc_az = [
            _syn_doc("src/a.ts", [("fA", ["aField", "zField"], 0, 3)]),
            _syn_doc("src/b.ts", [("fB", ["aField", "zField"], 0, 3)]),
            _syn_doc("src/c.ts", [("fC", ["aField", "zField"], 0, 3)]),
            _syn_doc("src/d.ts", [("other", [], 0, 2)]),
        ]
        d1 = fieldset_core.build_features(fieldset_core.extract(lambda: iter(doc_za), lambda p: True))
        d2 = fieldset_core.build_features(fieldset_core.extract(lambda: iter(doc_az), lambda p: True))
        self.assertEqual(d1["feat_name"], d2["feat_name"])
        self.assertEqual(d1["feat_name"], ["aField", "zField"])

        # Both shared (2-unit group) and comp_feats (3-unit clique) tie-break by feat_name asc
        g3, _ = self._run(_syn_dataset(doc_za))
        self.assertEqual(len(g3), 1)
        self.assertEqual(g3[0]["evidence"], "fields:aField,zField")

        doc_pair = [
            _syn_doc("src/a.ts", [("fA", ["zField", "aField"], 0, 3)]),
            _syn_doc("src/b.ts", [("fB", ["zField", "aField"], 0, 3)]),
            _syn_doc("src/d.ts", [("other", [], 0, 2)]),
        ]
        g2, _ = self._run(_syn_dataset(doc_pair))
        self.assertEqual(len(g2), 1)
        self.assertEqual(g2[0]["evidence"], "fields:aField,zField")

        # score_pairs tie-break by (a, b) asc when score, len(shared), sidf are all equal
        data_tied = {
            "units": [(0, 0, 1, "u0", "u0()."), (0, 2, 3, "u1", "u1()."),
                      (0, 4, 5, "u2", "u2()."), (0, 6, 7, "u3", "u3()."),
                      (0, 8, 9, "u4", "u4().")],
            "feat_name": ["z_feat", "a_feat"],
            "feat_kind": ["sym", "sym"],
            # u0 & u2 share (1, 2); u1 & u3 share (1, 2); u4 empty so idf > 0;
            # post[1] encounters (0,1,2,3) -> all pairs have identical score/len/sidf
            "unit_feats": [[1, 2], [1, 2], [1, 2], [1, 2], []],
        }
        st = fieldset_core.score_pairs(
            data_tied,
            {"min_shared": 2, "max_df": 0.9, "max_df_abs": 100, "df_floor": 8, "top": 10},
        )
        ab_order = [(p[2], p[3]) for p in st["pairs"]]
        self.assertEqual(ab_order, [(0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)])
        # shared inside each pair must also be sorted by feat_name asc: a_feat (id 2) before z_feat (id 1)
        self.assertEqual(st["pairs"][0][4], (2, 1))

    def test_neg_zero_literal_normalizes_to_num_zero(self):
        self.assertEqual(fieldset_core._norm_number("-0.0"), "0")
        self.assertEqual(fieldset_core._norm_number("-0.0e5"), "0")
        self.assertEqual(fieldset_core.literal_tokens(["return -0.0;"]), set())
        with mock.patch.object(fieldset_core, "COMMON_LITERALS", frozenset()):
            self.assertEqual(fieldset_core.literal_tokens(["return -0.0;"]), {"num:0"})

    def test_h1a_strict_direct_call_unidirectional_mutual_and_three_member_majority(self):
        # Unit-level has_direct_call boundary checks
        # 2-member: unidirectional -> True; mutual recursion -> False; none -> False
        self.assertTrue(fieldset_core.has_direct_call({(0, 1)}, [0, 1]))
        self.assertFalse(fieldset_core.has_direct_call({(0, 1), (1, 0)}, [0, 1]))
        self.assertFalse(fieldset_core.has_direct_call(set(), [0, 1]))
        # 3-member (total_pairs=3): 1/3 unidir -> False; 2/3 unidir -> True; 2 mutual + 1 unidir -> False
        self.assertFalse(fieldset_core.has_direct_call({(0, 1)}, [0, 1, 2]))
        self.assertTrue(fieldset_core.has_direct_call({(0, 1), (1, 2)}, [0, 1, 2]))
        self.assertFalse(
            fieldset_core.has_direct_call({(0, 1), (1, 0), (1, 2)}, [0, 1, 2])
        )

        # End-to-end Pass-2 call_edges extraction + extra["direct_call"] omission when False
        sym_caller = _syn_sym("src/a.ts", "caller")
        sym_callee = _syn_sym("src/b.ts", "callee")
        sym_ma = _syn_sym("src/a.ts", "mutualA")
        sym_mb = _syn_sym("src/b.ts", "mutualB")
        sym_f1 = _syn_feat("f1")
        sym_f2 = _syn_feat("f2")
        sym_g1 = _syn_feat("g1")
        sym_g2 = _syn_feat("g2")
        docs = [
            {
                "relative_path": "src/a.ts",
                "occurrences": [
                    {"symbol": sym_f1, "symbol_roles": 1, "range": [0, 0, 0, 2]},
                    {"symbol": sym_f2, "symbol_roles": 1, "range": [0, 0, 0, 2]},
                    {"symbol": sym_g1, "symbol_roles": 1, "range": [0, 0, 0, 2]},
                    {"symbol": sym_g2, "symbol_roles": 1, "range": [0, 0, 0, 2]},
                    {"symbol": sym_caller, "symbol_roles": 1, "range": [1, 0, 1, 6],
                     "enclosing_range": [1, 0, 5, 1]},
                    {"symbol": sym_f1, "symbol_roles": 0, "range": [2, 4, 2, 6]},
                    {"symbol": sym_f2, "symbol_roles": 0, "range": [3, 4, 3, 6]},
                    {"symbol": sym_callee, "symbol_roles": 0, "range": [4, 4, 4, 10]},
                    {"symbol": sym_ma, "symbol_roles": 1, "range": [7, 0, 7, 7],
                     "enclosing_range": [7, 0, 11, 1]},
                    {"symbol": sym_g1, "symbol_roles": 0, "range": [8, 4, 8, 6]},
                    {"symbol": sym_g2, "symbol_roles": 0, "range": [9, 4, 9, 6]},
                    {"symbol": sym_mb, "symbol_roles": 0, "range": [10, 4, 10, 11]},
                ],
            },
            {
                "relative_path": "src/b.ts",
                "occurrences": [
                    {"symbol": sym_callee, "symbol_roles": 1, "range": [1, 0, 1, 6],
                     "enclosing_range": [1, 0, 4, 1]},
                    {"symbol": sym_f1, "symbol_roles": 0, "range": [2, 4, 2, 6]},
                    {"symbol": sym_f2, "symbol_roles": 0, "range": [3, 4, 3, 6]},
                    {"symbol": sym_mb, "symbol_roles": 1, "range": [7, 0, 7, 7],
                     "enclosing_range": [7, 0, 11, 1]},
                    {"symbol": sym_g1, "symbol_roles": 0, "range": [8, 4, 8, 6]},
                    {"symbol": sym_g2, "symbol_roles": 0, "range": [9, 4, 9, 6]},
                    {"symbol": sym_ma, "symbol_roles": 0, "range": [10, 4, 10, 11]},
                ],
            },
            _syn_doc("src/c.ts", [("other", [], 0, 2)]),
        ]
        groups, _ = self._run(_syn_dataset(docs))
        by_first = {g["members"][0].rsplit(":", 1)[-1]: g for g in groups}
        self.assertEqual(set(by_first), {"caller", "mutualA"})
        self.assertIs(by_first["caller"]["extra"].get("direct_call"), True)
        self.assertNotIn("direct_call", by_first["mutualA"]["extra"])

    def test_h2a_soft2_single_lit_only_flag_and_omission(self):
        # Single shared literal + literal_diff -> single_lit_only=True; two shared literals -> omitted
        docs = [
            _syn_doc("src/a.ts", [("oneA", [], 0, 2)]),
            _syn_doc("src/b.ts", [("oneB", [], 0, 2)]),
            _syn_doc("src/c.ts", [("twoA", [], 0, 2)]),
            _syn_doc("src/d.ts", [("twoB", [], 0, 2)]),
            _syn_doc("src/e.ts", [("other", [], 0, 2)]),
        ]
        sources = {
            "src/a.ts": ['return "shared_tok", 101;'],
            "src/b.ts": ['return "shared_tok", 202;'],
            "src/c.ts": ['return "pair_tok1", "pair_tok2";'],
            "src/d.ts": ['return "pair_tok1", "pair_tok2";'],
            "src/e.ts": [],
        }
        groups, _ = self._run(_syn_dataset(docs, sources))
        by_first = {g["members"][0].rsplit(":", 1)[-1]: g for g in groups}
        self.assertEqual(set(by_first), {"oneA", "twoA"})
        self.assertIs(by_first["oneA"]["extra"].get("single_lit_only"), True)
        self.assertNotIn("single_lit_only", by_first["twoA"]["extra"])


class MergeV2Test(unittest.TestCase):
    def _v2(self, groups, **params):
        res = algorithms.resolve_merge({"name": "overlap", "params": params})
        return res.algo.run(groups, res.params), res.params

    def _g(self, name, members, score=0.5):
        return {"source": {"name": name, "version": 3},
                "group": {"members": members, "score": score, "evidence": "x"}}

    def test_balanced_truncation_reports_omitted_members(self):
        members = ["src/f%d.ts:1-2:f" % i for i in range(5)]
        out, _ = self._v2([self._g("samename", members, 0.2)], max_members=2)
        cand = contract.validate_candidates(out["candidates"])[0]
        self.assertEqual(cand["size"], 2)
        self.assertTrue(cand["extra"]["truncated"])
        self.assertEqual(len(cand["extra"]["omitted"]), 3)
        self.assertNotIn("omitted", cand)
        self.assertNotIn("成员并集截断", cand["evidence"])
        self.assertNotIn("省略:", cand["evidence"])

    def test_overlap_v8_presort_sources_layers_and_sorted_union_members(self):
        # 1) Pre-sorting items makes tied complete-link clustering invariant to input order
        g1 = {"source": {"name": "fieldset", "version": 8},
              "group": {"members": ["src/a.ts:1-2:a", "src/b.ts:1-2:b"], "score": 0.7, "evidence": "fields:x"}}
        g2 = {"source": {"name": "samename", "version": 1},
              "group": {"members": ["src/b.ts:1-2:b", "src/c.ts:1-2:c"], "score": 0.7, "evidence": "name:f"}}
        g3 = {"source": {"name": "ast_shape", "version": 1},
              "group": {"members": ["src/c.ts:1-2:c", "src/d.ts:1-2:d"], "score": 0.7, "evidence": "ast_skel:0.90"}}
        # g1~g2 Jaccard=1/3, g2~g3 Jaccard=1/3, g1~g3=0 -> tied edges at 1/3
        c_fwd = self._v2([g1, g2, g3], cross_layer_overlap_min=0.3)[0]["candidates"]
        c_rev = self._v2([g3, g2, g1], cross_layer_overlap_min=0.3)[0]["candidates"]
        self.assertEqual(c_fwd, c_rev)

        # 2) Alphabetical sources/layers, cluster-size ascending evidence, sorted union_members
        small_sn = {"source": {"name": "samename", "version": 1},
                    "group": {"members": ["src/b.ts:1-2:f", "src/c.ts:1-2:f"],
                              "score": 0.9, "evidence": "name:f"}}
        big_fs = {"source": {"name": "fieldset", "version": 8},
                  "group": {"members": ["src/a.ts:1-2:f", "src/b.ts:1-2:f", "src/c.ts:1-2:f"],
                            "score": 0.6, "evidence": "fields:x,y"}}
        out, _ = self._v2([big_fs, small_sn])
        cand = contract.validate_candidates(out["candidates"])[0]
        self.assertEqual(cand["layers"], ["fieldset", "samename"])
        self.assertEqual([s["name"] for s in cand["sources"]], ["fieldset", "samename"])
        self.assertEqual(cand["evidence"], "samename:name:f | fieldset:fields:x,y")
        self.assertEqual(cand["members"],
                         ["src/a.ts:1-2:f", "src/b.ts:1-2:f", "src/c.ts:1-2:f"])

    def test_overlap_v8_diff_numbers_uses_cluster_order_and_evidence_tie_break(self):
        # 2-member fieldset (["5"]) + 3-member ast_shape (["7"]) -> cluster order is fieldset then ast_shape,
        # whereas alphabetical sources order is ast_shape then fieldset. diff_numbers must follow cluster order.
        fs_small = {
            "source": {"name": "fieldset", "version": 8},
            "group": {
                "members": ["src/a.ts:1-2:f", "src/b.ts:1-2:f"],
                "score": 0.7,
                "evidence": "fields:x,y",
                "extra": {"numeric_diff": True, "diff_numbers": ["5"]},
            },
        }
        ast_big = {
            "source": {"name": "ast_shape", "version": 1},
            "group": {
                "members": ["src/a.ts:1-2:f", "src/b.ts:1-2:f", "src/c.ts:1-2:f"],
                "score": 0.8,
                "evidence": "ast_skel:0.90",
                "extra": {"numeric_diff": True, "diff_numbers": ["7"]},
            },
        }
        out, _ = self._v2([ast_big, fs_small])
        cand = contract.validate_candidates(out["candidates"])[0]
        self.assertEqual(cand["layers"], ["ast_shape", "fieldset"])
        self.assertEqual(cand["extra"]["diff_numbers"], ["5", "7"])

        # Pre-sort tie-break by evidence keeps output invariant when source, score, and members tie
        ev_a = {
            "source": {"name": "fieldset", "version": 8},
            "group": {"members": ["src/a.ts:1-2:f", "src/b.ts:1-2:f"], "score": 0.7, "evidence": "fields:a"},
        }
        ev_b = {
            "source": {"name": "fieldset", "version": 8},
            "group": {"members": ["src/a.ts:1-2:f", "src/b.ts:1-2:f"], "score": 0.7, "evidence": "fields:b"},
        }
        out_ab = self._v2([ev_a, ev_b])[0]["candidates"]
        out_ba = self._v2([ev_b, ev_a])[0]["candidates"]
        self.assertEqual(out_ab, out_ba)
        self.assertEqual(out_ab[0]["evidence"], "fieldset:fields:a")

    def test_overlap_v8_h3_perf_inverted_postings_parity_and_zero_threshold(self):
        groups = [
            {"source": {"name": "samename", "version": 1},
             "group": {"members": ["a.py:1-5:f", "b.py:1-5:f"], "score": 1.0,
                       "evidence": "name:f;files:2"}},
            {"source": {"name": "fieldset", "version": 8},
             "group": {"members": ["a.py:1-5:f", "b.py:1-5:f", "c.py:1-5:g"], "score": 0.82,
                       "evidence": "fields:x,y",
                       "extra": {"numeric_diff": True, "diff_numbers": ["10", "20"]}}},
            {"source": {"name": "ast_shape", "version": 1},
             "group": {"members": ["b.py:1-5:f", "c.py:1-5:g"], "score": 0.91,
                       "evidence": "ast_skel:0.91;shingles:12"}},
            {"source": {"name": "fieldset", "version": 8},
             "group": {"members": ["d.py:1-5:h", "e.py:1-5:i"], "score": 0.75,
                       "evidence": "fields:z"}},
        ]
        # min_overlap > 0 uses inverted postings; disjoint d/e group must remain separate
        for thr in (0.5, 0.3):
            out, _ = self._v2(groups, cross_layer_overlap_min=thr)
            cands = contract.validate_candidates(out["candidates"])
            self.assertTrue(any("d.py:1-5:h" in c["members"] and len(c["members"]) == 2 for c in cands))
            # Order invariance under reversed input
            out_rev, _ = self._v2(list(reversed(groups)), cross_layer_overlap_min=thr)
            self.assertEqual(out["candidates"], out_rev["candidates"])

        # min_overlap == 0.0 falls back to brute-force and merges cross-layer disjoint groups
        disjoint = [
            {"source": {"name": "samename", "version": 1},
             "group": {"members": ["a.py:1-5:f", "b.py:1-5:f"], "score": 0.9, "evidence": "name:f"}},
            {"source": {"name": "fieldset", "version": 8},
             "group": {"members": ["c.py:1-5:g", "d.py:1-5:h"], "score": 0.8, "evidence": "fields:x"}},
        ]
        out_zero, _ = self._v2(disjoint, cross_layer_overlap_min=0.0)
        self.assertEqual(len(out_zero["candidates"]), 1)
        self.assertEqual(out_zero["candidates"][0]["size"], 4)
        out_pos, _ = self._v2(disjoint, cross_layer_overlap_min=0.01)
        self.assertEqual(len(out_pos["candidates"]), 2)

    def test_overlap_v8_h1a_strict_and_h2a_soft2_ranking_and_exemptions(self):
        # 1) h1a_strict: direct_call demotes -0.14 and disables effective_num_diff (+0.08)
        caller_callee = {
            "source": {"name": "fieldset", "version": 8},
            "group": {
                "members": ["a.rs:1-10:caller", "b.rs:1-10:callee"],
                "score": 0.92,
                "evidence": "fields:x,y",
                "extra": {"numeric_diff": True, "direct_call": True},
            },
        }
        parallel_rule = {
            "source": {"name": "fieldset", "version": 8},
            "group": {
                "members": ["c.rs:1-10:r1", "d.rs:1-10:r2"],
                "score": 0.80,
                "evidence": "fields:x,y",
                "extra": {"numeric_diff": True},
            },
        }
        cands = self._v2([caller_callee, parallel_rule])[0]["candidates"]
        self.assertEqual(cands[0]["members"][0], "c.rs:1-10:r1")
        self.assertNotIn("direct_call", cands[0]["extra"])
        self.assertIs(cands[1]["extra"].get("direct_call"), True)
        # 0.92 - 0.14 = 0.78 (no +0.08), while parallel is 0.80 + 0.08 = 0.88
        self.assertEqual(cands[0]["extra"]["rank_strength"], 0.88)
        self.assertEqual(cands[1]["extra"]["rank_strength"], 0.78)

        # 2) h2a_soft2: uncorroborated single_lit_only demoted (-0.14 & no +0.08);
        #    corroborated (ast_skel_sim >= 0.65 & ast_dec_shared >= 2) exempted;
        #    boundary negative (0.64 / 1) still demoted; multi-layer exempted.
        uncorr = {
            "source": {"name": "fieldset", "version": 8},
            "group": {
                "members": ["a.rs:1-10:f1", "b.rs:1-10:f2"],
                "score": 0.90,
                "evidence": "literals:str:only_one",
                "extra": {"numeric_diff": True, "single_lit_only": True,
                          "ast_skel_sim": 0.64, "ast_dec_shared": 2},
            },
        }
        corr = {
            "source": {"name": "fieldset", "version": 8},
            "group": {
                "members": ["c.rs:1-10:g1", "d.rs:1-10:g2"],
                "score": 0.85,
                "evidence": "literals:str:only_one_good",
                "extra": {"numeric_diff": True, "single_lit_only": True,
                          "ast_skel_sim": 0.65, "ast_dec_shared": 2},
            },
        }
        uncorr_dec = {
            "source": {"name": "fieldset", "version": 8},
            "group": {
                "members": ["x.rs:1-10:h1", "y.rs:1-10:h2"],
                "score": 0.90,
                "evidence": "literals:str:only_one_low_dec",
                "extra": {"numeric_diff": True, "single_lit_only": True,
                          "ast_skel_sim": 0.70, "ast_dec_shared": 1},
            },
        }
        cands_h2a = self._v2([uncorr, uncorr_dec, corr])[0]["candidates"]
        self.assertEqual(cands_h2a[0]["members"][0], "c.rs:1-10:g1")
        self.assertIs(cands_h2a[0]["extra"].get("single_lit_only"), True)
        self.assertIs(cands_h2a[1]["extra"].get("single_lit_only"), True)
        self.assertIs(cands_h2a[2]["extra"].get("single_lit_only"), True)
        # corr: 0.85 + 0.08 + 0.065 = 0.995;
        # uncorr_dec (ast_dec_shared=1 < 2): 0.90 + 0.07 - 0.14 = 0.83;
        # uncorr (ast_skel_sim=0.64 < 0.65): 0.90 + 0.064 - 0.14 = 0.824
        self.assertEqual(cands_h2a[0]["extra"]["rank_strength"], 0.995)
        self.assertEqual(cands_h2a[1]["extra"]["rank_strength"], 0.83)
        self.assertEqual(cands_h2a[2]["extra"]["rank_strength"], 0.824)

        # Multi-layer exemption: single_lit_only fieldset merged with samename is NOT demoted
        ml_fs = {
            "source": {"name": "fieldset", "version": 8},
            "group": {
                "members": ["e.rs:1-10:m1", "f.rs:1-10:m2"],
                "score": 0.80,
                "evidence": "literals:str:only_one",
                "extra": {"numeric_diff": True, "single_lit_only": True},
            },
        }
        ml_sn = {
            "source": {"name": "samename", "version": 1},
            "group": {
                "members": ["e.rs:1-10:m1", "f.rs:1-10:m2"],
                "score": 1.0,
                "evidence": "name:m",
            },
        }
        cands_ml = self._v2([ml_fs, ml_sn])[0]["candidates"]
        self.assertEqual(len(cands_ml), 1)
        self.assertIs(cands_ml[0]["extra"].get("single_lit_only"), True)
        # 0.80 + 0.04 (multi_layer) + 0.08 (effective_num_diff) = 0.92 (no -0.14 penalty)
        self.assertEqual(cands_ml[0]["extra"]["rank_strength"], 0.92)

    def test_complete_link_group_merge_avoids_chain_pollution(self):
        # G1~G2 (3/5=.6)、G2~G3 (3/5=.6)，但 G1~G3=2/6=.33 < .5；
        # 旧连通分量会把三组合并成 {a..f}（引入无关 a/f），complete-link 不会。
        def grp(name, mems):
            return {"source": {"name": name, "version": 1},
                    "group": {"members": mems, "score": 0.7, "evidence": "x"}}
        groups = [
            grp("fieldset", ["src/a.ts:1-2:a", "src/b.ts:1-2:b", "src/c.ts:1-2:c",
                             "src/d.ts:1-2:d"]),
            grp("samename", ["src/b.ts:1-2:b", "src/c.ts:1-2:c", "src/d.ts:1-2:d",
                             "src/e.ts:1-2:e"]),
            grp("name_sim", ["src/c.ts:1-2:c", "src/d.ts:1-2:d", "src/e.ts:1-2:e",
                             "src/f.ts:1-2:f"]),
        ]
        out, _ = self._v2(groups)
        cands = contract.validate_candidates(out["candidates"])
        for cand in cands:
            names = {m.rsplit(":", 1)[-1] for m in cand["members"]}
            self.assertFalse("a" in names and "f" in names, names)
        self.assertEqual(len(cands), 2)

    def test_duplicate_keys_are_dropped_and_output_stays_valid(self):
        # 同一文件多个同名定义（不同行号）会得到相同 member_key/key：只保留排序靠前的一条
        g1 = self._g("fieldset", ["src/a.py:10-12:__init__", "src/b.py:10-12:__init__"], 0.5)
        g2 = self._g("fieldset", ["src/a.py:20-22:__init__", "src/b.py:20-22:__init__"], 0.9)
        out, _ = self._v2([g1, g2])
        cands = contract.validate_candidates(out["candidates"])
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0]["score"], 0.9)
        self.assertEqual(cands[0]["members"], ["src/a.py:20-22:__init__",
                                               "src/b.py:20-22:__init__"])
        self.assertEqual(out["diagnostics"]["duplicate_keys_dropped"], 1)

    def test_single_member_after_key_dedupe_is_dropped(self):
        # 同文件同名不同行号的 2 个成员在 member_key 下等价，去重后只剩 1 个 → 不产出非法候选
        g = self._g("fieldset", ["src/a.py:10-12:__init__", "src/a.py:20-22:__init__"], 0.8)
        out, _ = self._v2([g])
        self.assertEqual(out["candidates"], [])
        self.assertEqual(out["diagnostics"]["dropped_small"], 1)

    def test_jaccard_avoids_subset_swallowing(self):
        big = ["src/a.ts:1-2:f", "src/b.ts:1-2:f", "src/c.ts:1-2:f", "src/d.ts:1-2:f"]
        small = ["src/a.ts:1-2:f", "src/e.ts:1-2:f"]
        groups = [self._g("samename", big, 0.9), self._g("fieldset", small, 0.4)]
        out, _ = self._v2(groups)                      # jaccard: 1/5 < 0.5 → 不合并
        self.assertEqual(len(out["candidates"]), 2)
        merged, _ = self._v2(groups, cross_layer_overlap_min=0.2)
        self.assertEqual(len(merged["candidates"]), 1)

    def test_sort_prefers_fieldset_over_samename_only(self):
        groups = [
            self._g("samename", ["src/a.ts:1-2:f", "src/b.ts:1-2:f"], 1.0),
            self._g("fieldset", ["src/c.ts:1-2:g", "src/d.ts:1-2:g"], 0.3),
        ]
        out, _ = self._v2(groups)
        self.assertEqual(out["candidates"][0]["layers"], ["fieldset"])
        self.assertEqual(out["candidates"][0]["score"], 0.3)
        self.assertEqual(out["candidates"][1]["layers"], ["samename"])

    def test_sort_prefers_cross_file_and_smaller_groups(self):
        groups = [
            self._g("fieldset", ["src/a.ts:1-2:f", "src/a.ts:3-4:g"], 0.9),
            self._g("fieldset", ["src/b.ts:1-2:f", "src/c.ts:1-2:f",
                                 "src/d.ts:1-2:f"], 0.8),
            self._g("fieldset", ["src/e.ts:1-2:h", "src/f.ts:1-2:h"], 0.8),
        ]
        out, _ = self._v2(groups)
        cands = out["candidates"]
        self.assertEqual(cands[0]["members"], ["src/e.ts:1-2:h", "src/f.ts:1-2:h"])
        self.assertFalse(cands[0]["extra"]["same_file"])
        same = [c for c in cands if c["extra"]["same_file"]]
        self.assertEqual(len(same), 1)
        self.assertEqual(cands[-1]["key"], same[0]["key"])
        self.assertIn("strength", same[0]["extra"])
        self.assertIn("rank_strength", same[0]["extra"])
        self.assertIn("has_literals", same[0]["extra"])

    def test_score_normalization_per_source(self):
        groups = [
            self._g("a", ["src/a1.ts:1-2:x", "src/a2.ts:1-2:x"], 0.9),
            self._g("a", ["src/a3.ts:1-2:x", "src/a4.ts:1-2:x"], 0.1),
            self._g("b", ["src/b1.ts:1-2:y", "src/b2.ts:1-2:y"], 0.4),
            self._g("b", ["src/b3.ts:1-2:y", "src/b4.ts:1-2:y"], 0.2),
        ]
        out, _ = self._v2(groups)
        norms = {(c["layers"][0], c["score"]): c["extra"]["norm_score"]
                 for c in out["candidates"]}
        # <5 组：百分位与绝对分各半（避免小样本过度放大）
        self.assertEqual(norms[("a", 0.9)], 0.95)
        self.assertEqual(norms[("a", 0.1)], 0.05)
        self.assertEqual(norms[("b", 0.4)], 0.7)
        self.assertEqual(norms[("b", 0.2)], 0.1)

    def test_single_group_source_uses_absolute_score(self):
        # 复现评审场景：samename 只有 1 组 0.2，不应靠 norm=1.0 排在 fieldset 0.98 前
        groups = [
            self._g("samename", ["src/s1.ts:1-2:x", "src/s2.ts:1-2:x"], 0.2),
            self._g("fieldset", ["src/f1.ts:1-2:a", "src/f2.ts:1-2:a"], 0.97),
            self._g("fieldset", ["src/f3.ts:1-2:b", "src/f4.ts:1-2:b"], 0.98),
            self._g("fieldset", ["src/f5.ts:1-2:c", "src/f6.ts:1-2:c"], 0.99),
            self._g("fieldset", ["src/f7.ts:1-2:d", "src/f8.ts:1-2:d"], 1.0),
        ]
        out, _ = self._v2(groups)
        cands = out["candidates"]
        self.assertEqual(cands[0]["layers"], ["fieldset"])
        single = [c for c in cands if c["layers"] == ["samename"]][0]
        self.assertEqual(single["extra"]["norm_score"], 0.2)

    def test_name_sim_layer_is_opt_in_and_finds_token_overlap(self):
        res = algorithms.resolve_layer({"name": "name_sim", "version": 2})
        data = _syn_dataset([
            _syn_doc("src/cart.ts", [("cartTax", ["s"], 0, 2)]),
            _syn_doc("src/invoice.ts", [("cartTaxPanel", ["s"], 0, 2)]),
            _syn_doc("src/zap.ts", [("handleClick", ["s"], 0, 2)]),
        ])
        out = res.algo.run(data, res.params)
        groups = contract.normalize_groups(out["groups"], where="name_sim@2")
        self.assertEqual(len(groups), 1)
        names = {m.rsplit(":", 1)[-1] for m in groups[0]["members"]}
        self.assertEqual(names, {"cartTax", "cartTaxPanel"})
        self.assertIn("tokens:", groups[0]["evidence"])
        self.assertNotIn("handleClick", groups[0]["evidence"])

    def test_name_sim_default_params_match_docstring_examples(self):
        res = algorithms.resolve_layer({"name": "name_sim", "version": 2})
        data = _syn_dataset([
            _syn_doc("src/a.ts", [("cartTax", ["s"], 0, 2)]),
            _syn_doc("src/b.ts", [("checkoutTax", ["s"], 0, 2)]),
            _syn_doc("src/c.ts", [("rowHeightPx", ["s"], 0, 2)]),
            _syn_doc("src/d.ts", [("panelHeightPx", ["s"], 0, 2)]),
        ])
        out = res.algo.run(data, res.params)
        groups = contract.normalize_groups(out["groups"], where="name_sim@2")
        pairs = {frozenset(m.rsplit(":", 1)[-1] for m in g["members"]) for g in groups}
        self.assertEqual(pairs, {
            frozenset({"cartTax", "checkoutTax"}),
            frozenset({"rowHeightPx", "panelHeightPx"}),
        })

    def test_name_sim_max_group_counts_unique_members(self):
        res = algorithms.resolve_layer({"name": "name_sim", "version": 2,
                                        "params": {"max_group": 3}})
        # 三个名字两两共享 tax，containment >= 0.5；组应是 3 个唯一成员
        data = _syn_dataset([
            _syn_doc("src/a.ts", [("cartTax", ["s"], 0, 2)]),
            _syn_doc("src/b.ts", [("checkoutTax", ["s"], 0, 2)]),
            _syn_doc("src/c.ts", [("taxRate", ["s"], 0, 2)]),
        ])
        out = res.algo.run(data, res.params)
        groups = contract.normalize_groups(out["groups"], where="name_sim@2")
        self.assertEqual(len(groups), 1)
        members = groups[0]["members"]
        self.assertEqual(len(members), len(set(members)))
        self.assertLessEqual(len(members), 3)


class LiteralTokensTest(unittest.TestCase):
    def test_ts_private_field_is_not_a_comment(self):
        from divergence.algorithms.fieldset.core import literal_tokens
        self.assertIn("num:0.13", literal_tokens(["if (this.#flag) return 0.13;"]))
        self.assertEqual(literal_tokens(["# comment 0.99", "x = 0.13"],
                                        hash_comments=True), {"num:0.13"})

    def test_regex_with_quote_does_not_swallow_line(self):
        from divergence.algorithms.fieldset.core import literal_tokens
        toks = literal_tokens(['const re = /"/; return 0.13;'])
        self.assertIn("num:0.13", toks)
        self.assertFalse(any("return" in t for t in toks))

    def test_number_formats(self):
        from divergence.algorithms.fieldset.core import literal_tokens
        self.assertEqual(literal_tokens(["const a = 1e3; const b = 0xFF; const c = 1_000;"]),
                         {"num:1000", "num:255"})
        self.assertEqual(literal_tokens(["const c = 0b101_0;"]), {"num:10"})

    def test_multiline_template_string_is_skipped_consistently(self):
        from divergence.algorithms.fieldset.core import literal_tokens
        lines = ["const s = `start", "line 0.13 inside", "end 0.15`; return 0.14;"]
        self.assertEqual(literal_tokens(lines), {"num:0.14"})
        self.assertEqual(literal_tokens(["const s = `inline 0.13`; return 0.14;"]),
                         {"num:0.14"})

    def test_negative_sign_preserved_and_subtraction_not_misread(self):
        from divergence.algorithms.fieldset.core import literal_tokens
        self.assertIn("num:-0.13", literal_tokens(["return -0.13;"]))
        self.assertNotIn("num:-0.13", literal_tokens(["return 0.13;"]))
        toks = literal_tokens(["const x = a-7;"])
        self.assertNotIn("num:-7", toks)
        self.assertIn("num:7", toks)

    def test_python_triple_quoted_docstring_skipped(self):
        from divergence.algorithms.fieldset.core import literal_tokens
        lines = [
            "def f():",
            '    """docstring with 123 and foo',
            "    more docstring 456",
            '    """',
            "    return 789",
        ]
        self.assertEqual(literal_tokens(lines, hash_comments=True), {"num:789"})

    def test_leading_dot_float_and_huge_exponent_decimal(self):
        from divergence.algorithms.fieldset.core import literal_tokens
        self.assertEqual(literal_tokens(["const x = .5; const y = -.25;"]),
                         {"num:0.5", "num:-0.25"})
        toks = literal_tokens(["const big = 1e10000;"])
        self.assertEqual(len(toks), 1)
        self.assertLess(len(next(iter(toks))), 30)

    def test_merge_truncation_dedupes_by_member_key(self):
        res = algorithms.resolve_merge({"name": "overlap", "params": {"max_members": 2}})
        groups = [
            {"source": {"name": "fieldset", "version": 5},
             "group": {"members": ["src/a.ts:1-5:foo", "src/b.ts:1-5:bar", "src/c.ts:1-5:baz"],
                       "score": 0.9, "evidence": "fields:x"}},
            {"source": {"name": "samename", "version": 1},
             "group": {"members": ["src/a.ts:2-6:foo", "src/b.ts:2-6:bar", "src/c.ts:2-6:baz"],
                       "score": 0.8, "evidence": "name:foo"}},
        ]
        out = res.algo.run(groups, res.params)
        cands = contract.validate_candidates(out["candidates"])
        self.assertEqual(len(cands), 1)
        keys = [m.split(":")[0] + ":" + m.rsplit(":", 1)[-1] for m in cands[0]["members"]]
        self.assertEqual(len(keys), len(set(keys)))

    def test_extract_diagnostics_for_missing_literals_and_truncation(self):
        long_lines = ["line"] * 402
        long_lines[1] = 'if (k === "TOP") return 0.13;'
        long_lines[401] = "return 0.99;"
        docs = [
            _syn_doc("src/a.ts", [("f", ["f1", "f2"], 0, 405)]),
            _syn_doc("src/b.ts", [("g", ["f1", "f2"], 0, 2)]),
            _syn_doc("src/c.ts", [("h", [], 0, 2)]),
        ]
        data = _syn_dataset(docs, {"src/a.ts": long_lines, "src/b.ts": ["", "", ""]})
        _, out = FieldsetV5Test("test_same_file_pairs_are_found")._run(data)
        diag = out["diagnostics"]
        self.assertEqual(diag["literals_truncated_units"], 1)
        self.assertIn("src/c.ts", diag["literals_missing_files"])


if __name__ == "__main__":
    unittest.main()
