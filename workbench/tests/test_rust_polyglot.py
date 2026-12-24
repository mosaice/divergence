"""Rust 语言支持与多语言混合仓库 auto 探测端到端测试。"""
import os
import shutil
import tempfile
import unittest
from unittest import mock

from divergence import (
    adapters,
    doctor,
    pipeline,
    profiles,
    store,
    typedecl,
)
from divergence import config as config_mod
from divergence import diff as diff_mod
from divergence import scipdesc as sd
from divergence.adapters import scip_rust
from divergence.algorithms import ast_engine
from divergence.algorithms.fieldset.core import literal_tokens
from divergence.layout import Layout
from divergence.log import Logger

from tests.helpers import ROOT


def write_file(root, rel, content):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)
    return path

RS_FIXTURE = os.path.join(ROOT, "fixtures", "tiny_rs")
RS_BASE = "rust-analyzer cargo tiny_rs 0.1.0 "


class ScipDescRustTest(unittest.TestCase):
    def test_rust_submodule_top_name_and_type_name(self):
        self.assertEqual(sd.top_name(RS_BASE + "panel/row_height_px()."), "row_height_px")
        self.assertEqual(sd.type_name(RS_BASE + "types/Row#"), "Row")
        self.assertEqual(sd.field_owners(RS_BASE + "types/Row#height_twips."),
                         [RS_BASE + "types/Row#"])
        self.assertEqual(sd.method_owners(RS_BASE + "types/Row#calc()."),
                         [RS_BASE + "types/Row#"])
        self.assertIsNone(sd.top_name(RS_BASE + "types/Row#calc()."))
        self.assertIsNone(sd.top_name(RS_BASE + "types/Row#height_twips."))
        self.assertIsNone(sd.type_name(RS_BASE + "types/Row#Inner#"))
        self.assertIsNone(sd.type_name(RS_BASE + "panel/"))

    def test_desc_of_preserves_spaces_inside_5th_field(self):
        sym = "rust-analyzer cargo pkg 0.1.0 impl#[`Box<dyn Trait + Send>`]/run()."
        self.assertEqual(sd.desc_of(sym), "impl#[`Box<dyn Trait + Send>`]/run().")


class RustAndAutoProfileTest(unittest.TestCase):
    def test_rust_type_decl_variants(self):
        prof = profiles.get("rs")
        self.assertEqual(prof.type_decl("pub struct Row<'a> {"), ("struct", "Row"))
        self.assertEqual(prof.type_decl("pub(crate) enum Mode {"), ("enum", "Mode"))
        self.assertEqual(prof.type_decl("pub unsafe trait Handler {"), ("trait", "Handler"))
        self.assertEqual(prof.type_decl("pub type MyId = u64;"), ("type", "MyId"))
        self.assertEqual(prof.type_decl("pub struct r#type {"), ("struct", "type"))
        self.assertEqual(prof.type_decl("let x = 1;"), (None, None))

    def test_rust_scan_signature_handles_lifetimes_raw_strings_nested_comments(self):
        prof = profiles.get("rs")
        lines = [
            "pub fn f<'a>(x: &'a str, /* outer /* inner { */ still */ c: char) -> Result<(), ()>",
            "where",
            "    'a: 'static,",
            "    // raw string brace r#\"{\"",
            "    {",
            "    Ok(())",
            "}",
        ]
        line_no, col_no = prof.scan_signature(lines, 0, len(lines))
        self.assertEqual((line_no, col_no), (4, 4))

        trait_lines = ["    fn run<'a>(&self, ch: '{') -> bool;"]
        self.assertEqual(prof.scan_signature(trait_lines, 0, 1), (0, len(trait_lines[0]) - 1))

    def test_auto_profile_routes_by_extension(self):
        auto = profiles.get("auto")
        self.assertEqual(auto.for_path("src/a.py").name, "py")
        self.assertEqual(auto.for_path("crates/core/src/lib.rs").name, "rs")
        self.assertEqual(auto.for_path("web/app.tsx").name, "ts")
        self.assertEqual(auto.for_path("README.md").name, "")


class RustLiteralTokensTest(unittest.TestCase):
    def test_lifetimes_raw_strings_nested_comments_ranges_and_suffixes(self):
        lines = [
            "#[cfg(feature = \"ignored_attr\")]",
            "pub fn f<'a>(x: &'a str, c: char) -> f64 {",
            "    /* outer /* 999 */ 888 */",
            "    let s = r#\"CN\"#;",
            "    let ch = '{';",
            "    for i in 1..10 {",
            "        if x == s { return 0.13_f64 + 100u32 as f64; }",
            "    }",
            "    0.08f64",
            "}",
        ]
        toks = literal_tokens(lines, rust=True)
        self.assertIn("str:CN", toks)
        self.assertIn("num:0.13", toks)
        self.assertIn("num:0.08", toks)
        self.assertIn("num:100", toks)
        self.assertIn("num:10", toks)
        self.assertNotIn("str:ignored_attr", toks)
        self.assertNotIn("num:999", toks)
        self.assertNotIn("num:888", toks)
        # 生命周期 'a 不得吞掉整行
        self.assertFalse(any("a>(x:" in t for t in toks), toks)


class RustAstEngineTest(unittest.TestCase):
    def test_rust_ast_and_cross_language_py_rs_skeleton(self):
        if ast_engine.active_backends().get("rs") != "tree-sitter":
            self.skipTest("tree-sitter-rust 未安装，跳过 Rust AST 测试")
        rs_w = [
            "pub fn make_feat(a: f64, b: f64, c: f64) -> Out {",
            "    if a > 2.0_f64 {",
            "        let mut out = Out { alpha: a, beta: b, gamma: c };",
            "        out.delta = 1.0;",
            "        return out;",
            "    }",
            "    Out { alpha: 0.0, beta: 0.0, gamma: 0.0 }",
            "}",
        ]
        rs_r = [
            "pub fn read_feat(x: &Out) -> f64 {",
            "    if x.alpha > 0.0 && x.beta > 0.0 {",
            "        return x.gamma + x.delta;",
            "    }",
            "    0.0",
            "}",
        ]
        fw = ast_engine.extract_function("src/w.rs", rs_w, 1, 8, "make_feat")
        fr = ast_engine.extract_function("src/r.rs", rs_r, 1, 6, "read_feat")
        assert fw is not None and fr is not None
        self.assertTrue(fw["has_rule_logic"])
        self.assertTrue({"alpha", "beta", "gamma", "delta"}.issubset(fw["write_keys"]))
        self.assertTrue({"alpha", "beta", "gamma", "delta"}.issubset(fr["read_keys"]))
        self.assertTrue(ast_engine.group_producer_consumer([fw, fr]))

        py_tax = [
            "def calc_tax(base, region):",
            "    if region == 'CN':",
            "        return base * 0.13",
            "    return base * 0.08",
        ]
        rs_tax = [
            "pub fn calc_tax(base: f64, region: &str) -> f64 {",
            "    if region == \"CN\" {",
            "        return base * 0.13_f64;",
            "    }",
            "    base * 0.15_f64",
            "}",
        ]
        fp = ast_engine.extract_function("src/tax.py", py_tax, 1, 4, "calc_tax")
        ft = ast_engine.extract_function("src/tax.rs", rs_tax, 1, 6, "calc_tax")
        assert fp is not None and ft is not None
        dec_shared, skel_sim, num_diff, diff_nums = ast_engine.pair_ast_metrics(fp, ft)
        self.assertGreaterEqual(dec_shared, 2)
        self.assertGreater(skel_sim, 0.5)
        self.assertTrue(num_diff)
        self.assertIn("0.08", diff_nums)
        self.assertIn("0.15", diff_nums)


class PolyglotAutoDetectionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dv-polyglot-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_auto_detects_python_and_rust_and_skips_target_and_unkept(self):
        write_file(self.tmp, "src/app.py", "def f():\n    return 1\n")
        write_file(self.tmp, "crates/core/Cargo.toml", "[package]\nname='core'\n")
        write_file(self.tmp, "crates/core/src/lib.rs", "pub fn f() -> i32 { 1 }\n")
        write_file(self.tmp, "crates/core/target/gen.rs", "pub fn g() {}\n")
        write_file(self.tmp, "examples/shop/a.ts", "export function a() {}\n")
        cfg = config_mod.Config({"index": {"include": ["src/", "crates/"]}})
        self.assertEqual(adapters.resolve_names(self.tmp, cfg), ["scip-python", "scip-rust"])
        roots = scip_rust._discover_cargo_roots(
            self.tmp, adapters.scan_kept_files(self.tmp, cfg.kept))
        self.assertEqual(roots, [os.path.realpath(os.path.join(self.tmp, "crates/core"))])

    def test_auto_doctor_on_empty_repo_returns_none_warning(self):
        rows = doctor.check(self.tmp, config_mod.Config())
        row = next(r for r in rows if r[0] == "adapter")
        self.assertIsNone(row[1])

    def test_tiny_rs_fixture_scan_and_typedecl(self):
        repo = os.path.join(self.tmp, "rs_repo")
        shutil.copytree(RS_FIXTURE, repo)
        cfg = config_mod.Config({"adapter": {"name": "prebuilt", "path": os.path.join(repo, "index.scip")}})
        layout = Layout(repo)
        res = pipeline.run_scan(repo, cfg, layout, Logger(quiet=True))
        self.assertEqual(res["candidates"], 1)
        cands = store.read_candidates(layout)
        self.assertEqual(cands[0]["size"], 2)
        self.assertIn("samename", cands[0]["layers"])
        self.assertIn("fieldset", cands[0]["layers"])
        self.assertTrue(cands[0]["extra"]["numeric_diff"])
        self.assertFalse(cands[0]["extra"]["same_base_impl"])  # Clone trait 被过滤
        with open(layout.bundle_path(cands[0]["key"]), encoding="utf-8") as fh:
            btext = fh.read()
        self.assertIn("```rust", btext)
        self.assertIn("## 类型定义", btext)
        self.assertIn("pub struct Row", btext)

    def test_mixed_py_and_rs_multi_adapter_pipeline_and_skip_index(self):
        repo = os.path.join(self.tmp, "mixed")
        os.makedirs(repo)
        write_file(repo, "src/py_rule.py",
                   "class Order:\n    region: str\n    amount: float\n\n"
                   "def calc_tax(order: Order):\n"
                   "    if order.region == 'CN':\n"
                   "        return order.amount * 0.13\n"
                   "    return order.amount * 0.08\n")
        write_file(repo, "crates/tax/Cargo.toml", "[package]\nname='tax'\n")
        write_file(repo, "crates/tax/src/lib.rs",
                   "pub struct Order<'a> {\n    pub region: &'a str,\n    pub amount: f64,\n}\n\n"
                   "pub fn calc_tax<'a>(order: &Order<'a>) -> f64 {\n"
                   "    if order.region == r#\"CN\"# {\n"
                   "        return order.amount * 0.13_f64;\n"
                   "    }\n"
                   "    order.amount * 0.15_f64\n"
                   "}\n")
        py_scip = {"documents": [{"relative_path": "src/py_rule.py", "occurrences": [
            {"range": [0, 6, 0, 11], "symbol": "scip-python python pkg 0.1.0 py_rule/Order#",
             "symbol_roles": 1, "enclosing_range": [0, 0, 2, 17]},
            {"range": [4, 4, 4, 12], "symbol": "scip-python python pkg 0.1.0 py_rule/calc_tax().",
             "symbol_roles": 1, "enclosing_range": [4, 0, 7, 30]},
            {"range": [4, 20, 4, 25], "symbol": "scip-python python pkg 0.1.0 py_rule/Order#",
             "symbol_roles": 0},
        ]}]}
        rs_scip = {"documents": [{"relative_path": "crates/tax/src/lib.rs", "occurrences": [
            {"range": [0, 11, 0, 16], "symbol": "rust-analyzer cargo tax 0.1.0 Order#",
             "symbol_roles": 1, "enclosing_range": [0, 0, 3, 1]},
            {"range": [5, 7, 5, 15], "symbol": "rust-analyzer cargo tax 0.1.0 calc_tax().",
             "symbol_roles": 1, "enclosing_range": [5, 0, 10, 1]},
            {"range": [5, 29, 5, 34], "symbol": "rust-analyzer cargo tax 0.1.0 Order#",
             "symbol_roles": 0},
        ]}]}

        class _FakeAdapter(adapters.Adapter):
            def __init__(self, name, exts, payload):
                self.name = name
                self.extensions = exts
                self._payload = payload

            def available(self, cfg):
                return True, ""

            def version(self, cfg):
                return "fake=1.0"

            def build(self, repo, out_dir, cfg, log):
                from divergence.indexfile import encode_scip_index

                os.makedirs(out_dir, exist_ok=True)
                with open(os.path.join(out_dir, "index.scip"), "wb") as fh:
                    fh.write(encode_scip_index(self._payload.get("documents") or []))
                m = {"adapter": self.name, "adapter_version": "fake=1.0", "elapsed_sec": 0.1}
                adapters.write_meta(out_dir, m)
                return m

        fake_map = {
            "scip-python": _FakeAdapter("scip-python", (".py",), py_scip),
            "scip-rust": _FakeAdapter("scip-rust", (".rs",), rs_scip),
        }
        orig_get = adapters.get
        cfg = config_mod.Config()
        layout = Layout(repo)
        with mock.patch("divergence.adapters.get", side_effect=lambda n: fake_map.get(n) or orig_get(n)):
            res = pipeline.run_scan(repo, cfg, layout, Logger(quiet=True))
            self.assertGreaterEqual(res["candidates"], 1)
            meta = adapters.read_meta(layout.index_dir)
            self.assertEqual(meta["adapter"], "scip-python+scip-rust")
            self.assertEqual(meta["scip_files"], ["scip-python/index.scip", "scip-rust/index.scip"])
            # 验证 skip_index 复用多子索引
            res2 = pipeline.run_scan(repo, cfg, layout, Logger(quiet=True), skip_index=True)
            self.assertEqual(res2["candidates"], res["candidates"])
        cands = store.read_candidates(layout)
        cross = next(c for c in cands if c["size"] == 2 and "samename" in c["layers"])
        with open(layout.bundle_path(cross["key"]), encoding="utf-8") as fh:
            btext = fh.read()
        self.assertIn("```python", btext)
        self.assertIn("```rust", btext)
        self.assertIn("class Order", btext)
        self.assertIn("pub struct Order", btext)

        # 验证 diff.comparability 对多适配器规范名正常
        ok, _notes = diff_mod.comparability(
            {"versions": {"candidates": 2, "snapshot": 3}, "adapter": "scip-python+scip-rust", "fingerprint": "abc"},
            {"versions": {"candidates": 2, "snapshot": 3}, "adapter": "scip-python+scip-rust", "fingerprint": "abc"},
        )
        self.assertTrue(ok)

    def test_typedecl_for_path_compatible_with_plain_profile(self):
        self.assertEqual(typedecl._for_path(profiles.get("py"), "a.py").name, "py")
        self.assertEqual(typedecl._for_path(profiles.get("auto"), "a.rs").name, "rs")


if __name__ == "__main__":
    unittest.main()
