"""统一 AST 引擎、SCIP method_owners/is_implementation、ast_shape@1 与 overlap@8 测试。"""
import ast as py_ast
import json
import math
import os
import unittest
from unittest import mock

from divergence import algorithms, bundle, langs, scipdesc
from divergence.algorithms import ast_engine
from divergence.algorithms.ast_shape import v1 as ast_shape_v1
from divergence.dataset import ListDataset
from divergence.params import resolve as resolve_params

from tests.helpers import ROOT, require_ast_backend

AST_CASES_FIXTURE = os.path.join(ROOT, "fixtures", "ast_cases.json")


class ScipMethodOwnersTest(unittest.TestCase):
    def test_method_owners_preserves_full_prefix_no_collision(self):
        sym_a = "scip-python python pkg 1.0 a/Handler#handle()."
        sym_b = "scip-python python pkg 1.0 b/Handler#handle()."
        self.assertEqual(scipdesc.method_owners(sym_a),
                         ["scip-python python pkg 1.0 a/Handler#"])
        self.assertEqual(scipdesc.method_owners(sym_b),
                         ["scip-python python pkg 1.0 b/Handler#"])
        self.assertNotEqual(scipdesc.method_owners(sym_a), scipdesc.method_owners(sym_b))
        self.assertEqual(scipdesc.method_owners("local 1"), [])
        self.assertEqual(scipdesc.method_owners("scip-python python pkg 1.0 a/fn()."), [])


class AstEngineUnitTest(unittest.TestCase):
    def test_rule_logic_and_non_rule_detection_python(self):
        src = [
            "def calc_tax(base, region):",
            "    rate = 0.13 if region == 'CN' else 0.08",
            "    return round(base * rate)",
            "",
            "def pure_formula(quota, limit):",
            "    return quota * limit",
            "",
            "def getter(self):",
            "    return self.judge_dir",
            "",
            "def wire_cli(parser):",
            "    parser.add_argument('--a')",
            "    parser.add_argument('--b')",
            "    parser.add_argument('--c')",
        ]
        f_tax = ast_engine.extract_function("src/a.py", src, 1, 3, "calc_tax")
        f_form = ast_engine.extract_function("src/a.py", src, 5, 6, "pure_formula")
        f_get = ast_engine.extract_function("src/a.py", src, 8, 9, "getter")
        f_cli = ast_engine.extract_function("src/a.py", src, 11, 14, "wire_cli")
        self.assertIsNotNone(f_tax)
        assert f_tax is not None and f_form is not None and f_get is not None and f_cli is not None
        self.assertTrue(f_tax["has_rule_logic"])
        self.assertTrue(f_form["has_rule_logic"])
        self.assertFalse(f_get["has_rule_logic"])
        self.assertFalse(f_cli["has_rule_logic"])

    def test_empty_and_invalid_slice_returns_none(self):
        self.assertIsNone(ast_engine.extract_function("src/a.py", [], 1, 2, "f"))
        self.assertIsNone(ast_engine.extract_function("src/a.py", ["return 1"], 1, 1, "f"))
        self.assertIsNone(ast_engine.extract_function("src/a.go", ["func f() {}"], 1, 1, "f"))

    def test_extract_function_overlap_beyond_five_lines(self):
        src = [
            "def long_rule(x):",
            "    a = 1",
            "    b = 2",
            "    c = 3",
            "    d = 4",
            "    e = 5",
            "    f = 6",
            "    if x > 10:",
            "        return x * 0.8",
            "    return x",
        ]
        # Overlaps [1..10] at [8..10] even though abs(1 - 8) == 7 > 5
        feat = ast_engine.extract_function("src/long.py", src, 8, 10, "unknown_alias")
        self.assertIsNotNone(feat)
        assert feat is not None
        self.assertEqual(feat["binops"], 1)

    def test_extract_function_non_overlap_span_dist_tie_break(self):
        # 5..6 (|5-10|+|6-10| = 9) must beat 14..40 (|14-10|+|40-10| = 34) for query 10..10
        lines = [""] * 40
        lines[4] = "def foo(x):"
        lines[5] = "    return x + 1"
        lines[13] = "def foo(x):"
        for idx in range(14, 39):
            lines[idx] = "    y = x"
        lines[39] = "    return x * 2"
        feat = ast_engine.extract_function("src/tie.py", lines, 10, 10, "foo")
        self.assertIsNotNone(feat)
        assert feat is not None
        self.assertEqual(sorted(feat["dec_nums"]), [1.0])

    def test_collect_decision_isolates_nested_closures_both_backends(self):
        py_src = (
            "def check_py(xs):\n"
            "    if any(filter(lambda item: item.age > 18, xs)):\n"
            "        return 1\n"
            "    return 0\n"
        )
        py_funcs = ast_engine._py_parse_functions(py_src.encode("utf-8"))
        assert py_funcs is not None
        py_feat = py_funcs[0]["feat"]
        self.assertNotIn(18.0, py_feat["dec_nums"])
        self.assertNotIn("item", py_feat["dec_syms"])
        self.assertNotIn("age", py_feat["dec_syms"])

        require_ast_backend(self, "ts")
        ts_src = (
            "function checkSome(xs: any[]) {\n"
            "  if (xs.some(x => x > 99)) { return 1; }\n"
            "  return 0;\n"
            "}\n"
            "function checkFilter(items: any[]) {\n"
            "  if (items.filter(x => x.age > 18).length > 0) { return 1; }\n"
            "  return 0;\n"
            "}\n"
            "function checkIife(a: number) {\n"
            "  return a + (function() { return 99; })();\n"
            "}\n"
        )
        ts_funcs = ast_engine._ts_parse_functions("ts", ts_src.encode("utf-8"))
        assert ts_funcs is not None
        by_name = {f["name"]: f["feat"] for f in ts_funcs}
        self.assertNotIn(99.0, by_name["checkSome"]["dec_nums"])
        self.assertNotIn("x", by_name["checkSome"]["dec_syms"])
        self.assertEqual(sorted(by_name["checkFilter"]["dec_nums"]), [0.0])
        self.assertNotIn("age", by_name["checkFilter"]["dec_syms"])
        self.assertNotIn("x", by_name["checkFilter"]["dec_syms"])
        self.assertNotIn(99.0, by_name["checkIife"]["dec_nums"])

    def test_fmt_diff_num_matches_rust_canonical_format(self):
        expected = [
            (0.0, "0"),
            (-0.0, "0"),
            (1e-6, "0.000001"),
            (1e-5, "0.00001"),
            (2.5e-5, "0.000025"),
            (0.000123456, "0.000123"),
            (3.14159265, "3.141593"),
            (123.456789, "123.456789"),
            (1234.5678, "1234.5678"),
            (1000000.0, "1000000"),
            (1234567.0, "1234567"),
            (1e-7, "1e-07"),
            (1e16, "1e+16"),
            (1.2345678e-7, "1.23457e-07"),
            (1.23456789e16, "1.23457e+16"),
            (float("inf"), "inf"),
            (float("-inf"), "-inf"),
            (float("nan"), "nan"),
        ]
        for val, want in expected:
            self.assertEqual(ast_engine._fmt_diff_num(val), want, repr(val))

        f1 = {"dec_syms": frozenset(["x"]), "dec_nums": frozenset([1e-5, 1000000.0]),
              "dec_strs": frozenset(), "skel": frozenset()}
        f2 = {"dec_syms": frozenset(["x"]), "dec_nums": frozenset([3.14159265]),
              "dec_strs": frozenset(), "skel": frozenset()}
        _ds, _ss, nd, dn = ast_engine.pair_ast_metrics(f1, f2)
        self.assertTrue(nd)
        self.assertEqual(dn, ["0.00001", "1000000", "3.141593"])

    def test_python_match_statement_subject_only(self):
        require_ast_backend(self, "py")
        src = (
            "def tier_rate(tier):\n"
            "    match tier:\n"
            "        case 'gold':\n"
            "            return 0.8\n"
            "        case _:\n"
            "            return 1.0\n"
        ).encode("utf-8")
        ts_funcs = ast_engine._ts_parse_functions("py", src)
        assert ts_funcs is not None
        feat = ts_funcs[0]["feat"]
        self.assertEqual(feat["branches"], 1)
        self.assertEqual(sorted(feat["dec_syms"]), ["tier"])
        self.assertEqual(sorted(feat["dec_nums"]), [])
        self.assertEqual(sorted(feat["dec_strs"]), [])

    def test_subscript_callee_multi_delete_and_in_str_nodes(self):
        py_callee = "def run_cmd(handlers, x):\n    return handlers['save'](x)\n".encode("utf-8")
        py_py = ast_engine._py_parse_functions(py_callee)
        assert py_py is not None
        self.assertNotIn("save", py_py[0]["feat"]["read_keys"])

        py_del = "def purge(d):\n    del d['alpha'], d['beta']\n    return d['kept']\n".encode("utf-8")
        py_del_ast = ast_engine._py_parse_functions(py_del)
        assert py_del_ast is not None
        self.assertEqual(sorted(py_del_ast[0]["feat"]["read_keys"]), ["kept"])

        require_ast_backend(self, "py")
        require_ast_backend(self, "ts")
        require_ast_backend(self, "js")

        ts_py = ast_engine._ts_parse_functions("py", py_callee)
        assert ts_py is not None
        self.assertNotIn("save", ts_py[0]["feat"]["read_keys"])

        ts_callee = 'function runCmd(handlers: any, x: number) { return handlers["save"](x); }\n'.encode("utf-8")
        ts_res = ast_engine._ts_parse_functions("ts", ts_callee)
        assert ts_res is not None
        self.assertNotIn("save", ts_res[0]["feat"]["read_keys"])

        ts_del = ast_engine._ts_parse_functions("py", py_del)
        assert ts_del is not None
        self.assertEqual(sorted(ts_del[0]["feat"]["read_keys"]), ["kept"])

        js_str = 'function hasFlag(obj) { return "promo" in obj; }\n'.encode("utf-8")
        js_str_res = ast_engine._ts_parse_functions("js", js_str)
        assert js_str_res is not None
        self.assertIn("promo", js_str_res[0]["feat"]["read_keys"])

        js_tpl = "function hasPromo(obj) { return `promo` in obj; }\n".encode("utf-8")
        # Default spec/ast_ir.json excludes template_string; with _TS_STR_NODES extended it must be recognized
        with mock.patch.object(ast_engine, "_TS_STR_NODES", ast_engine._TS_STR_NODES | {"template_string"}):
            js_res = ast_engine._ts_parse_functions("js", js_tpl)
            assert js_res is not None
            self.assertIn("promo", js_res[0]["feat"]["read_keys"])

    def test_rust_line_and_block_comments_ignored_in_stmts_and_args(self):
        require_ast_backend(self, "rs")
        rs_src = (
            "pub fn get_rate(m: &Map) -> f64 {\n"
            "    // leading line comment\n"
            "    let v = m.get(/* k */ \"rate\");\n"
            "    /* trailing block comment */\n"
            "    if v > 0.0 {\n"
            "        return v;\n"
            "    }\n"
            "    0.0\n"
            "}\n"
        ).encode("utf-8")
        rs_funcs = ast_engine._ts_parse_functions("rs", rs_src)
        assert rs_funcs is not None
        feat = rs_funcs[0]["feat"]
        self.assertEqual(feat["stmt_count"], 3)
        self.assertIn("rate", feat["read_keys"])

    def test_numeric_diff_detected_on_diverged_pair(self):
        src_a = [
            "def tax_a(base, region):",
            "    if region == 'CN':",
            "        return base * 0.13",
            "    return base * 0.08",
        ]
        src_b = [
            "def tax_b(base, region):",
            "    if region == 'CN':",
            "        return base * 0.13",
            "    return base * 0.15",
        ]
        fa = ast_engine.extract_function("src/a.py", src_a, 1, 4, "tax_a")
        fb = ast_engine.extract_function("src/b.py", src_b, 1, 4, "tax_b")
        dec_shared, skel_sim, num_diff, diff_nums = ast_engine.pair_ast_metrics(fa, fb)
        self.assertGreaterEqual(dec_shared, 2)
        self.assertEqual(skel_sim, 1.0)
        self.assertTrue(num_diff)
        self.assertIn("0.08", diff_nums)
        self.assertIn("0.15", diff_nums)

    def test_dual_backend_canonical_ir_parity_when_treesitter_available(self):
        require_ast_backend(self, "py")
        src = [
            "def discount(price, tier, d, obj):",
            "    if tier == 'vip':",
            "        out = {'rate': 0.8, 'label': tier}",
            "        d['code'] = tier",
            "        d.setdefault('flag', True)",
            "        obj.total = price * 0.8",
            "        val = d.get('mode')",
            "        if 'extra' in d:",
            "            return dict(amount=val)",
            "        return out",
            "    return obj.fallback(price * 0.95)",
        ]
        raw = "\n".join(src).encode("utf-8")
        ts_funcs = ast_engine._ts_parse_functions("py", raw)
        py_funcs = ast_engine._py_parse_functions(raw)
        assert ts_funcs is not None and py_funcs is not None
        self.assertEqual(len(ts_funcs), 1)
        self.assertEqual(len(py_funcs), 1)
        ft, fp = ts_funcs[0]["feat"], py_funcs[0]["feat"]
        self.assertEqual(ft["has_rule_logic"], fp["has_rule_logic"])
        self.assertEqual(ft["dec_syms"], fp["dec_syms"])
        self.assertEqual(ft["dec_nums"], fp["dec_nums"])
        self.assertEqual(ft["dec_strs"], fp["dec_strs"])
        self.assertEqual(ft["write_keys"], fp["write_keys"])
        self.assertEqual(ft["read_keys"], fp["read_keys"])
        self.assertIn("rate", ft["write_keys"])
        self.assertIn("code", ft["write_keys"])
        self.assertIn("flag", ft["write_keys"])
        self.assertIn("total", ft["write_keys"])
        self.assertIn("amount", ft["write_keys"])
        self.assertIn("mode", ft["read_keys"])
        self.assertIn("extra", ft["read_keys"])
        self.assertNotIn("fallback", ft["read_keys"])
        inter = len(ft["skel"] & fp["skel"])
        union = len(ft["skel"] | fp["skel"])
        self.assertGreaterEqual(inter / float(union), 0.75)

    def test_write_read_keys_and_producer_consumer_grouping(self):
        py_w = [
            "def make_feat(a, b, c, d):",
            "    return {'dec_syms': a, 'dec_nums': b, 'dec_strs': c, 'skel': d}",
        ]
        py_r = [
            "def pair_metrics(f1, f2):",
            "    if f1['dec_syms'] and f2['dec_strs']:",
            "        return len(f1['dec_nums']) + len(f2['skel'])",
            "    return 0",
        ]
        fw = ast_engine.extract_function("src/w.py", py_w, 1, 2, "make_feat")
        fr = ast_engine.extract_function("src/r.py", py_r, 1, 4, "pair_metrics")
        assert fw is not None and fr is not None
        self.assertTrue({"dec_syms", "dec_nums", "dec_strs", "skel"}.issubset(fw["write_keys"]))
        self.assertEqual(fw["read_keys"], frozenset())
        self.assertTrue({"dec_syms", "dec_nums", "dec_strs", "skel"}.issubset(fr["read_keys"]))
        self.assertTrue(ast_engine.group_producer_consumer([fw, fr]))
        # 两个并行读方 -> 不是生产者-消费者
        self.assertFalse(ast_engine.group_producer_consumer([fr, fr]))
        # 两个并行写方 -> 不是生产者-消费者
        self.assertFalse(ast_engine.group_producer_consumer([fw, fw]))
        # 1 写方 + 4 读方链 -> 判定为生产者-消费者
        self.assertTrue(ast_engine.group_producer_consumer([fw, fr, fr, fr, fr]))

        require_ast_backend(self, "ts")
        ts_src = [
            "function produce(obj: any, tier: string) {",
            "  if (tier === 'vip') return { rate: 0.8, label: tier, code: 'V' };",
            "  obj.total = 1;",
            "  return { rate: 0.9, label: tier, code: 'N' };",
            "}",
            "function consume(x: any) {",
            "  if (x.rate > 0 && x.label && x.code) return x.total;",
            "  return 0;",
            "}",
        ]
        fp = ast_engine.extract_function("src/p.ts", ts_src, 1, 5, "produce")
        fc = ast_engine.extract_function("src/c.ts", ts_src, 6, 9, "consume")
        assert fp is not None and fc is not None
        self.assertTrue({"rate", "label", "code", "total"}.issubset(fp["write_keys"]))
        self.assertTrue({"rate", "label", "code", "total"}.issubset(fc["read_keys"]))
        self.assertTrue(ast_engine.group_producer_consumer([fp, fc]))

    def test_h1b_destructuring_read_keys_rust_and_ts(self):
        require_ast_backend(self, "rs")
        require_ast_backend(self, "ts")
        rs_src = (
            "fn read_cfg(cfg: Cfg) -> i32 {\n"
            "    let Cfg { timeout, retries: local_r, .. } = cfg;\n"
            "    timeout + local_r\n"
            "}\n"
        ).encode("utf-8")
        rs_funcs = ast_engine._ts_parse_functions("rs", rs_src)
        assert rs_funcs is not None
        self.assertEqual(len(rs_funcs), 1)
        rrk = rs_funcs[0]["feat"]["read_keys"]
        self.assertIn("timeout", rrk)
        self.assertIn("retries", rrk)
        self.assertNotIn("local_r", rrk)

        ts_src = (
            "function readOpts({ alpha, beta: renameB, 'content-type': hdrVal, gamma = 1, ...rest }: Opts) {\n"
            "    return alpha + renameB + hdrVal + gamma;\n"
            "}\n"
        ).encode("utf-8")
        ts_funcs = ast_engine._ts_parse_functions("ts", ts_src)
        assert ts_funcs is not None
        self.assertEqual(len(ts_funcs), 1)
        trk = ts_funcs[0]["feat"]["read_keys"]
        self.assertTrue({"alpha", "beta", "content-type", "gamma"}.issubset(trk))
        self.assertNotIn("renameB", trk)
        self.assertNotIn("hdrVal", trk)
        self.assertNotIn("rest", trk)

    def test_h1c_guard_decision_scoped_rust_byte_strings_and_match_arm(self):
        require_ast_backend(self, "rs")
        require_ast_backend(self, "py")
        rs_src = (
            'fn handle(tok: Token, flag: bool, map: &mut Map, arr: &Arr) -> i32 {\n'
            '    let _a = map.get(b"container_read_key");\n'
            '    map.insert(b"container_write_key", 1);\n'
            '    let _b = arr[b"subscript_key"];\n'
            '    if tok.raw == b"__proto__" || tok.raw == br#"constructor"# {\n'
            '        return 0;\n'
            '    }\n'
            '    match tok {\n'
            '        Token::Raw(b"match_pat_bytes") => 1,\n'
            '        Token::Code(404) => 2,\n'
            '        Token::Count(item) if item > 10 && flag => 3,\n'
            '        Token::BareVariant => 4,\n'
            '    }\n'
            '}\n'
        ).encode("utf-8")
        rs_funcs = ast_engine._ts_parse_functions("rs", rs_src)
        assert rs_funcs is not None
        self.assertEqual(len(rs_funcs), 1)
        f = rs_funcs[0]["feat"]
        self.assertIn("__proto__", f["dec_strs"])
        self.assertIn("constructor", f["dec_strs"])
        self.assertIn("match_pat_bytes", f["dec_strs"])
        self.assertIn(404.0, f["dec_nums"])
        self.assertIn(10.0, f["dec_nums"])
        self.assertIn("item", f["dec_syms"])
        self.assertIn("flag", f["dec_syms"])
        # Negative: bare enum identifiers never enter dec_syms
        self.assertNotIn("BareVariant", f["dec_syms"])
        self.assertNotIn("Token", f["dec_syms"])
        # Negative: container/call/subscript b"..." never leaks into read_keys/write_keys
        self.assertNotIn("container_read_key", f["read_keys"])
        self.assertNotIn("container_write_key", f["write_keys"])
        self.assertNotIn("subscript_key", f["read_keys"])

        # Negative: Python b"..." stays excluded in both tree-sitter and stdlib ast
        py_src = 'def f(k):\n    if k == b"__proto__":\n        return 1\n    return 0\n'.encode("utf-8")
        py_ts = ast_engine._ts_parse_functions("py", py_src)
        py_std = ast_engine._py_parse_functions(py_src)
        assert py_ts is not None and py_std is not None
        self.assertNotIn("__proto__", py_ts[0]["feat"]["dec_strs"])
        self.assertNotIn("__proto__", py_std[0]["feat"]["dec_strs"])


class AstShapeAndOverlapV8Test(unittest.TestCase):
    def test_ast_shape_finds_fully_renamed_python_clone(self):
        src_a = [
            "def calc_tax(base, region):",
            "    if region == 'CN':",
            "        rate = 0.13",
            "    else:",
            "        rate = 0.08",
            "    return round(base * rate)",
        ]
        src_b = [
            "def compute_duty(amount, country):",
            "    if country == 'JP':",
            "        pct = 0.10",
            "    else:",
            "        pct = 0.05",
            "    return round(amount * pct)",
        ]
        docs = [
            {"relative_path": "src/a.py", "occurrences": [{
                "symbol": "scip-python python p 1.0 a/calc_tax().",
                "symbol_roles": 1, "range": [0, 4, 0, 12], "enclosing_range": [0, 0, 5, 29],
            }]},
            {"relative_path": "src/b.py", "occurrences": [{
                "symbol": "scip-python python p 1.0 b/compute_duty().",
                "symbol_roles": 1, "range": [0, 4, 0, 16], "enclosing_range": [0, 0, 5, 31],
            }]},
        ]
        ds = ListDataset(docs, lambda p: True, sources={"src/a.py": src_a, "src/b.py": src_b})
        algo = algorithms.get("layer", "ast_shape")
        out = algo.run(ds, resolve_params(algo.PARAMS, {"min_shingles": 6, "min_sim": 0.65}))
        self.assertEqual(len(out["groups"]), 1)
        g = out["groups"][0]
        self.assertEqual(g["extra"]["ast_skel_sim"], 1.0)
        self.assertFalse(g["extra"]["numeric_diff"])  # 全改名且常量在赋值行，不误报决策数值分歧

    def test_overlap_v8_reranks_without_penalizing_missing_ast(self):
        algo = algorithms.get("merge", "overlap")
        groups_in = [
            {"source": {"name": "fieldset", "version": 8},
             "group": {"members": ["src/p1.ts:1-5:f", "src/p2.ts:1-5:f"],
                       "score": 0.6, "evidence": "fields:a,b",
                       "extra": {"same_base_impl": True, "ast_skel_sim": 0.7, "ast_dec_shared": 0}}},
            {"source": {"name": "fieldset", "version": 8},
             "group": {"members": ["src/q1.ts:1-5:g", "src/q2.ts:1-5:g"],
                       "score": 0.6, "evidence": "fields:x,y",
                       "extra": {"numeric_diff": True, "diff_numbers": ["0.08", "0.13"],
                                 "ast_skel_sim": 0.9, "ast_dec_shared": 2}}},
            {"source": {"name": "fieldset", "version": 8},
             "group": {"members": ["src/u1.ts:1-5:h", "src/u2.ts:1-5:h"],
                       "score": 0.6, "evidence": "fields:m,n", "extra": {}}},
        ]
        out = algo.run(groups_in, resolve_params(algo.PARAMS, {}))
        cands = out["candidates"]
        # 1) numeric_diff + high ast_skel_sim 排第一
        self.assertEqual(cands[0]["members"][0], "src/q1.ts:1-5:g")
        # 2) 无 AST 信息的组不会被误扣 -0.12，排在 same_base_impl + ast_dec_shared==0 之前
        self.assertEqual(cands[1]["members"][0], "src/u1.ts:1-5:h")
        self.assertNotIn("ast_dec_shared", cands[1]["extra"])
        self.assertEqual(cands[2]["members"][0], "src/p1.ts:1-5:f")
        self.assertTrue(cands[2]["extra"]["same_base_impl"])
        self.assertEqual(cands[0]["score"], 0.6)

    def test_overlap_v8_producer_consumer_demoted_without_num_diff_boost(self):
        algo = algorithms.get("merge", "overlap")
        groups_in = [
            {"source": {"name": "fieldset", "version": 8},
             "group": {"members": ["src/w.py:1-5:make", "src/r.py:1-5:use"],
                       "score": 0.6, "evidence": "literals:str:k1,str:k2",
                       "extra": {"numeric_diff": True, "diff_numbers": ["2", "6"],
                                 "ast_skel_sim": 0.7, "ast_dec_shared": 2,
                                 "producer_consumer": True}}},
            {"source": {"name": "fieldset", "version": 8},
             "group": {"members": ["src/a.py:1-5:calcA", "src/b.py:1-5:calcB"],
                       "score": 0.6, "evidence": "fields:rate,base",
                       "extra": {"numeric_diff": True, "diff_numbers": ["0.08", "0.13"],
                                 "ast_skel_sim": 0.7, "ast_dec_shared": 2,
                                 "producer_consumer": False}}},
        ]
        cands = algo.run(groups_in, resolve_params(algo.PARAMS, {}))["candidates"]
        self.assertEqual(cands[0]["members"][0], "src/a.py:1-5:calcA")
        self.assertIn("src/w.py:1-5:make", cands[1]["members"])
        self.assertTrue(cands[1]["extra"]["producer_consumer"])
        self.assertLess(cands[1]["extra"]["rank_strength"], cands[0]["extra"]["rank_strength"])

    def test_bundle_includes_signals_without_cid(self):
        cand = {
            "cid": "c001", "key": "1234567890abcdef", "layers": ["fieldset"], "score": 0.8,
            "evidence": "fields:base,rate",
            "members": ["src/a.py:1-3:f", "src/b.py:1-3:g"],
            "extra": {"numeric_diff": True, "diff_numbers": ["0.08", "0.13"],
                      "ast_skel_sim": 1.0, "same_base_impl": True},
        }
        text = bundle.render(".", cand, resolve_params(bundle.PARAMS, {"types": False}))
        self.assertIn("- signals: numeric_diff(0.08, 0.13)", text)
        self.assertIn("ast_skel=1.00", text)
        self.assertIn("same_base_impl", text)
        self.assertNotIn("c001", text)

    def test_ast_shape_collect_units_sorted_by_member(self):
        src_a = [
            "def rule_a(x, y):",
            "    if x > 1 and y > 2:",
            "        z = x * 0.13",
            "        return z + y",
            "    return x + 1",
        ]
        src_z = [
            "def rule_z(x, y):",
            "    if x > 1 and y > 2:",
            "        z = x * 0.13",
            "        return z + y",
            "    return x + 1",
        ]
        docs = [
            {"relative_path": "src/z.py", "occurrences": [{
                "symbol": "scip-python python p 1.0 z/rule_z().",
                "symbol_roles": 1, "range": [0, 4, 0, 10], "enclosing_range": [0, 0, 4, 16],
            }]},
            {"relative_path": "src/a.py", "occurrences": [{
                "symbol": "scip-python python p 1.0 a/rule_a().",
                "symbol_roles": 1, "range": [0, 4, 0, 10], "enclosing_range": [0, 0, 4, 16],
            }]},
        ]
        ds = ListDataset(docs, lambda p: True, sources={"src/z.py": src_z, "src/a.py": src_a})
        units, _ndocs = ast_shape_v1._collect_units(ds, min_shingles=4)
        self.assertEqual([m for m, _ in units],
                         ["src/a.py:1-5:rule_a", "src/z.py:1-5:rule_z"])

    def test_ast_shape_rare_fallback_when_all_shingles_exceed_df_cut(self):
        src = [
            "def calc(base, region):",
            "    if region == 'CN':",
            "        rate = 0.13",
            "    else:",
            "        rate = 0.08",
            "    return round(base * rate)",
        ]
        docs = [
            {"relative_path": "src/f%d.py" % i, "occurrences": [{
                "symbol": "scip-python python p 1.0 f%d/calc()." % i,
                "symbol_roles": 1, "range": [0, 4, 0, 8], "enclosing_range": [0, 0, 5, 29],
            }]}
            for i in range(3)
        ]
        sources = {"src/f%d.py" % i: src for i in range(3)}
        ds = ListDataset(docs, lambda p: True, sources=sources)
        algo = algorithms.get("layer", "ast_shape")
        # 3 identical units with df_floor=2: every shingle has df=3 > df_cut=2, so fallback must emit the group
        out = algo.run(ds, resolve_params(algo.PARAMS, {"min_shingles": 6, "df_floor": 2}))
        self.assertEqual(len(out["groups"]), 1)
        self.assertEqual(len(out["groups"][0]["members"]), 3)


class AstEngineGoldenVectorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(AST_CASES_FIXTURE, encoding="utf-8") as fh:
            cls.cases = json.load(fh)

    def _assert_no_neg_zero(self, nums, ctx):
        for val in nums:
            if val == 0.0:
                self.assertGreater(math.copysign(1.0, val), 0.0, "%s: found -0.0" % ctx)

    def test_parse_functions_golden_ts_and_py(self):
        for lang in ("py", "ts", "js", "rs"):
            require_ast_backend(self, lang)

        for case in self.cases["parse_functions"]:
            cid = case["id"]
            path = case["path"]
            ext = path.rsplit(".", 1)[-1].lower()
            self.assertIn(ext, langs.AST_EXT_LANG, cid)
            raw = case["source"].encode("utf-8")
            got = ast_engine._ts_parse_functions(ext, raw)
            self.assertIsNotNone(got, "%s: _ts_parse_functions returned None" % cid)
            assert got is not None
            expected = case["expected"]
            self.assertEqual(len(got), len(expected), "%s: func count mismatch" % cid)
            for item, exp in zip(got, expected):
                ctx = "%s:%s" % (cid, exp["name"])
                self.assertEqual(item["name"], exp["name"], ctx)
                self.assertEqual(item["start"], exp["start"], ctx)
                self.assertEqual(item["end"], exp["end"], ctx)
                feat = item["feat"]
                for scalar in ("branches", "compares", "binops", "cli_calls",
                               "stmt_count", "has_rule_logic"):
                    self.assertEqual(feat[scalar], exp[scalar], "%s.%s" % (ctx, scalar))
                self.assertEqual(sorted(feat["dec_syms"]), exp["dec_syms"], "%s.dec_syms" % ctx)
                self.assertEqual(sorted(feat["dec_nums"]), exp["dec_nums"], "%s.dec_nums" % ctx)
                self._assert_no_neg_zero(feat["dec_nums"], "%s.dec_nums" % ctx)
                self.assertEqual(sorted(feat["dec_strs"]), exp["dec_strs"], "%s.dec_strs" % ctx)
                self.assertEqual(sorted(feat["write_keys"]), exp["write_keys"], "%s.write_keys" % ctx)
                self.assertEqual(sorted(feat["read_keys"]), exp["read_keys"], "%s.read_keys" % ctx)
                got_skel = sorted([list(edge) for edge in feat["skel"]])
                self.assertEqual(got_skel, exp["skel"], "%s.skel" % ctx)

            if ext == "py":
                py_got = ast_engine._py_parse_functions(raw)
                self.assertIsNotNone(py_got, "%s: _py_parse_functions returned None" % cid)
                assert py_got is not None
                self.assertEqual(len(py_got), len(expected), "%s(py): func count mismatch" % cid)
                for item, exp in zip(py_got, expected):
                    ctx = "%s(py):%s" % (cid, exp["name"])
                    self.assertEqual(item["name"], exp["name"], ctx)
                    self.assertEqual(item["start"], exp["start"], ctx)
                    self.assertEqual(item["end"], exp["end"], ctx)
                    feat = item["feat"]
                    for scalar in ("branches", "compares", "binops", "cli_calls",
                                   "stmt_count", "has_rule_logic"):
                        self.assertEqual(feat[scalar], exp[scalar], "%s.%s" % (ctx, scalar))
                    self.assertEqual(sorted(feat["write_keys"]), exp["write_keys"], "%s.write_keys" % ctx)
                    self.assertEqual(sorted(feat["read_keys"]), exp["read_keys"], "%s.read_keys" % ctx)
                    self._assert_no_neg_zero(feat["dec_nums"], "%s.dec_nums" % ctx)
                    if cid == "py_ternary_decision_fallback":
                        # stdlib ast IfExp inspects cur.test only (unlike TS conditional_expression fallback)
                        self.assertEqual(sorted(feat["dec_syms"]), ["flag"], "%s.dec_syms" % ctx)
                        self.assertEqual(sorted(feat["dec_nums"]), [], "%s.dec_nums" % ctx)
                        self.assertEqual(sorted(feat["dec_strs"]), [], "%s.dec_strs" % ctx)
                    else:
                        self.assertEqual(sorted(feat["dec_syms"]), exp["dec_syms"], "%s.dec_syms" % ctx)
                        self.assertEqual(sorted(feat["dec_nums"]), exp["dec_nums"], "%s.dec_nums" % ctx)
                        self.assertEqual(sorted(feat["dec_strs"]), exp["dec_strs"], "%s.dec_strs" % ctx)
                    if cid == "py_nested_function_isolation" and exp["name"] == "outer":
                        self.assertFalse(
                            any(child == "FN" for _parent, child in feat["skel"]),
                            "%s: nested FN leaked into outer skel: %r" % (ctx, feat["skel"]),
                        )

        # Direct stdlib-ast check: literal Constant(-0.0) must normalize to +0.0
        fn_node = py_ast.parse("def f(x):\n    if x < 0.0:\n        return 1\n").body[0]
        for node in py_ast.walk(fn_node):
            if isinstance(node, py_ast.Constant) and node.value == 0.0:
                node.value = -0.0
        py_feat = ast_engine._py_extract_node(fn_node)
        self.assertEqual(sorted(py_feat["dec_nums"]), [0.0])
        self._assert_no_neg_zero(py_feat["dec_nums"], "_py_extract_node(-0.0)")

    def test_extract_function_golden(self):
        require_ast_backend(self, "py")
        for case in self.cases["extract_function"]:
            cid = case["id"]
            feat = ast_engine.extract_function(
                case["path"],
                case["source"].splitlines(),
                case["start1"],
                case["end1"],
                case["name"],
            )
            if not case["expected_found"]:
                self.assertIsNone(feat, cid)
            else:
                self.assertIsNotNone(feat, cid)
                assert feat is not None
                self.assertEqual(feat["binops"], case["expected_binops"], cid)
                self.assertEqual(sorted(feat["dec_nums"]), case["expected_dec_nums"], cid)

    def test_pair_ast_metrics_golden(self):
        for case in self.cases["pair_ast_metrics"]:
            cid = case["id"]
            f1 = {
                "dec_syms": frozenset(case["f1"]["dec_syms"]),
                "dec_nums": frozenset(case["f1"]["dec_nums"]),
                "dec_strs": frozenset(case["f1"]["dec_strs"]),
                "skel": frozenset(tuple(e) for e in case["f1"]["skel"]),
            }
            f2 = {
                "dec_syms": frozenset(case["f2"]["dec_syms"]),
                "dec_nums": frozenset(case["f2"]["dec_nums"]),
                "dec_strs": frozenset(case["f2"]["dec_strs"]),
                "skel": frozenset(tuple(e) for e in case["f2"]["skel"]),
            }
            dec_shared, skel_sim, num_diff, diff_nums = ast_engine.pair_ast_metrics(f1, f2)
            exp = case["expected"]
            self.assertEqual(dec_shared, exp["dec_shared"], "%s.dec_shared" % cid)
            self.assertEqual(skel_sim, exp["skel_sim"], "%s.skel_sim" % cid)
            self.assertEqual(num_diff, exp["num_diff"], "%s.num_diff" % cid)
            self.assertEqual(diff_nums, exp["diff_nums"], "%s.diff_nums" % cid)

    def test_group_producer_consumer_golden(self):
        for case in self.cases["group_producer_consumer"]:
            cid = case["id"]
            feats = [
                {
                    "write_keys": frozenset(f["write_keys"]),
                    "read_keys": frozenset(f["read_keys"]),
                }
                for f in case["feats"]
            ]
            self.assertEqual(
                ast_engine.group_producer_consumer(feats),
                case["expected"],
                cid,
            )


if __name__ == "__main__":
    unittest.main()
