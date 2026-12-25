//! Seam 1 L1 golden tests for `ast_engine` driven by `fixtures/ast_cases.json`.

use std::collections::BTreeSet;
use std::fs;
use std::path::{Path, PathBuf};

use divergence::ast_engine::{
    group_producer_consumer, pair_ast_metrics, parse_functions, AstCache, AstFeat, LangKind,
    ParsedFunc,
};
use serde::Deserialize;

#[derive(Deserialize)]
struct GoldenFixture {
    parse_functions: Vec<ParseFuncCase>,
    extract_function: Vec<ExtractFuncCase>,
    pair_ast_metrics: Vec<PairMetricsCase>,
    group_producer_consumer: Vec<GroupPcCase>,
}

#[derive(Deserialize)]
struct ParseFuncCase {
    id: String,
    path: String,
    source: String,
    expected: Vec<ExpectedFunc>,
}

#[derive(Deserialize)]
struct ExpectedFunc {
    name: String,
    start: u32,
    end: u32,
    branches: u32,
    compares: u32,
    binops: u32,
    cli_calls: u32,
    stmt_count: u32,
    has_rule_logic: bool,
    dec_syms: Vec<String>,
    dec_nums: Vec<f64>,
    dec_strs: Vec<String>,
    write_keys: Vec<String>,
    read_keys: Vec<String>,
    skel: Vec<[String; 2]>,
}

#[derive(Deserialize)]
struct ExtractFuncCase {
    id: String,
    path: String,
    source: String,
    start1: u32,
    end1: u32,
    name: String,
    expected_found: bool,
    #[serde(default)]
    expected_binops: Option<u32>,
    #[serde(default)]
    expected_dec_nums: Option<Vec<f64>>,
}

#[derive(Deserialize)]
struct PairFeatInput {
    dec_syms: Vec<String>,
    dec_nums: Vec<f64>,
    dec_strs: Vec<String>,
    skel: Vec<[String; 2]>,
}

#[derive(Deserialize)]
struct ExpectedPairMetrics {
    dec_shared: usize,
    skel_sim: f64,
    num_diff: bool,
    diff_nums: Vec<String>,
}

#[derive(Deserialize)]
struct PairMetricsCase {
    id: String,
    f1: PairFeatInput,
    f2: PairFeatInput,
    expected: ExpectedPairMetrics,
}

#[derive(Deserialize)]
struct PcFeatInput {
    write_keys: Vec<String>,
    read_keys: Vec<String>,
}

#[derive(Deserialize)]
struct GroupPcCase {
    id: String,
    feats: Vec<PcFeatInput>,
    expected: bool,
}

fn repo_root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("rust/ must live inside repo root")
        .to_path_buf()
}

fn load_fixture() -> GoldenFixture {
    let path = repo_root().join("fixtures/ast_cases.json");
    let raw = fs::read_to_string(&path).expect("read fixtures/ast_cases.json");
    serde_json::from_str(&raw).expect("parse fixtures/ast_cases.json")
}

fn sorted_nums(bits: &BTreeSet<u64>) -> Vec<f64> {
    let mut vals: Vec<f64> = bits.iter().copied().map(f64::from_bits).collect();
    vals.sort_by(f64::total_cmp);
    vals
}

fn feat_from_pair_input(inp: &PairFeatInput) -> AstFeat {
    AstFeat {
        branches: 0,
        compares: 0,
        binops: 0,
        cli_calls: 0,
        stmt_count: 0,
        has_rule_logic: false,
        dec_syms: inp.dec_syms.iter().cloned().collect(),
        dec_nums: inp.dec_nums.iter().map(|v| v.to_bits()).collect(),
        dec_strs: inp.dec_strs.iter().cloned().collect(),
        write_keys: BTreeSet::new(),
        read_keys: BTreeSet::new(),
        skel: inp
            .skel
            .iter()
            .map(|[a, b]| (a.clone(), b.clone()))
            .collect(),
    }
}

fn feat_from_pc_input(inp: &PcFeatInput) -> AstFeat {
    AstFeat {
        branches: 0,
        compares: 0,
        binops: 0,
        cli_calls: 0,
        stmt_count: 0,
        has_rule_logic: false,
        dec_syms: BTreeSet::new(),
        dec_nums: BTreeSet::new(),
        dec_strs: BTreeSet::new(),
        write_keys: inp.write_keys.iter().cloned().collect(),
        read_keys: inp.read_keys.iter().cloned().collect(),
        skel: BTreeSet::new(),
    }
}

fn assert_func_eq(case_id: &str, idx: usize, got: &ParsedFunc, exp: &ExpectedFunc) {
    assert_eq!(got.name, exp.name, "{case_id}[{idx}]: name");
    assert_eq!(got.start, exp.start, "{case_id}[{idx}]: start");
    assert_eq!(got.end, exp.end, "{case_id}[{idx}]: end");
    let f = &got.feat;
    assert_eq!(f.branches, exp.branches, "{case_id}[{idx}]: branches");
    assert_eq!(f.compares, exp.compares, "{case_id}[{idx}]: compares");
    assert_eq!(f.binops, exp.binops, "{case_id}[{idx}]: binops");
    assert_eq!(f.cli_calls, exp.cli_calls, "{case_id}[{idx}]: cli_calls");
    assert_eq!(f.stmt_count, exp.stmt_count, "{case_id}[{idx}]: stmt_count");
    assert_eq!(
        f.has_rule_logic, exp.has_rule_logic,
        "{case_id}[{idx}]: has_rule_logic"
    );
    let got_syms: Vec<String> = f.dec_syms.iter().cloned().collect();
    let got_strs: Vec<String> = f.dec_strs.iter().cloned().collect();
    let got_writes: Vec<String> = f.write_keys.iter().cloned().collect();
    let got_reads: Vec<String> = f.read_keys.iter().cloned().collect();
    let got_skel: Vec<[String; 2]> = f.skel.iter().map(|(a, b)| [a.clone(), b.clone()]).collect();
    assert_eq!(got_syms, exp.dec_syms, "{case_id}[{idx}]: dec_syms");
    assert_eq!(
        sorted_nums(&f.dec_nums),
        exp.dec_nums,
        "{case_id}[{idx}]: dec_nums"
    );
    for &b in &f.dec_nums {
        let v = f64::from_bits(b);
        assert!(
            v != 0.0 || v.is_sign_positive(),
            "{case_id}[{idx}]: -0.0 leaked into dec_nums"
        );
    }
    assert_eq!(got_strs, exp.dec_strs, "{case_id}[{idx}]: dec_strs");
    assert_eq!(got_writes, exp.write_keys, "{case_id}[{idx}]: write_keys");
    assert_eq!(got_reads, exp.read_keys, "{case_id}[{idx}]: read_keys");
    assert_eq!(got_skel, exp.skel, "{case_id}[{idx}]: skel");
}

#[test]
fn golden_lang_kind_matches_spec_extensions() {
    assert_eq!(LangKind::from_path("mod.py"), Some(LangKind::Python));
    assert_eq!(LangKind::from_path("stubs.pyi"), None);
    assert_eq!(LangKind::from_path("a.ts"), Some(LangKind::TypeScript));
    assert_eq!(LangKind::from_path("a.tsx"), Some(LangKind::Tsx));
    assert_eq!(LangKind::from_path("a.mjs"), Some(LangKind::JavaScript));
    assert_eq!(LangKind::from_path("a.rs"), Some(LangKind::Rust));
}

#[test]
fn golden_parse_functions_all_cases() {
    let fx = load_fixture();
    assert!(!fx.parse_functions.is_empty());
    for case in &fx.parse_functions {
        let got = parse_functions(&case.path, case.source.as_bytes());
        assert_eq!(
            got.len(),
            case.expected.len(),
            "{}: parsed function count mismatch",
            case.id
        );
        for (idx, (g, e)) in got.iter().zip(case.expected.iter()).enumerate() {
            assert_func_eq(&case.id, idx, g, e);
        }
    }
}

#[test]
fn golden_extract_function_window_cases() {
    let fx = load_fixture();
    assert_eq!(fx.extract_function.len(), 4);
    for case in &fx.extract_function {
        let cache = AstCache::new();
        let got = cache.extract_function(
            &case.path,
            case.source.as_bytes(),
            case.start1,
            case.end1,
            &case.name,
        );
        assert_eq!(
            got.is_some(),
            case.expected_found,
            "{}: expected_found mismatch",
            case.id
        );
        if let Some(feat) = got {
            if let Some(exp_binops) = case.expected_binops {
                assert_eq!(feat.binops, exp_binops, "{}: binops", case.id);
            }
            if let Some(exp_nums) = &case.expected_dec_nums {
                assert_eq!(
                    sorted_nums(&feat.dec_nums),
                    *exp_nums,
                    "{}: dec_nums",
                    case.id
                );
            }
        }
    }
}

#[test]
fn golden_pair_ast_metrics_all_cases() {
    let fx = load_fixture();
    assert_eq!(fx.pair_ast_metrics.len(), 9);
    for case in &fx.pair_ast_metrics {
        let f1 = feat_from_pair_input(&case.f1);
        let f2 = feat_from_pair_input(&case.f2);
        let got = pair_ast_metrics(&f1, &f2);
        assert_eq!(
            got.dec_shared, case.expected.dec_shared,
            "{}: dec_shared",
            case.id
        );
        assert_eq!(
            got.skel_sim, case.expected.skel_sim,
            "{}: skel_sim",
            case.id
        );
        assert_eq!(
            got.num_diff, case.expected.num_diff,
            "{}: num_diff",
            case.id
        );
        assert_eq!(
            got.diff_nums, case.expected.diff_nums,
            "{}: diff_nums",
            case.id
        );
    }
}

#[test]
fn golden_group_producer_consumer_all_cases() {
    let fx = load_fixture();
    assert_eq!(fx.group_producer_consumer.len(), 6);
    for case in &fx.group_producer_consumer {
        let owned: Vec<AstFeat> = case.feats.iter().map(feat_from_pc_input).collect();
        let refs: Vec<&AstFeat> = owned.iter().collect();
        assert_eq!(
            group_producer_consumer(&refs),
            case.expected,
            "{}: producer_consumer",
            case.id
        );
    }
}
