use std::fs;
use std::path::{Path, PathBuf};

use divergence::ast_engine::{parse_functions, LangKind};
use divergence::bundle::BundleParams;
use divergence::config::Config;
use divergence::scan::{run_scan, ScanOptions};

fn repo_root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("rust/ must live inside repo root")
        .to_path_buf()
}

#[test]
fn static_tree_sitter_parses_all_five_grammars() {
    let cases = [
        (
            "a.py",
            LangKind::Python,
            "def calc(region, amount):\n    if region == 'CN':\n        return amount * 0.13\n    return amount * 0.15\n",
        ),
        (
            "a.ts",
            LangKind::TypeScript,
            "export function calc(region: string, amount: number): number {\n  if (region === 'CN') return amount * 0.13;\n  return amount * 0.15;\n}\n",
        ),
        (
            "a.tsx",
            LangKind::Tsx,
            "export function Badge(props: { count: number }) {\n  if (props.count > 10) return <span>hot</span>;\n  return <span>{props.count}</span>;\n}\n",
        ),
        (
            "a.js",
            LangKind::JavaScript,
            "function calc(region, amount) {\n  if (region === 'CN') return amount * 0.13;\n  return amount * 0.15;\n}\n",
        ),
        (
            "a.rs",
            LangKind::Rust,
            "pub fn calc(region: &str, amount: f64) -> f64 {\n    if region == \"CN\" { amount * 0.13 } else { amount * 0.15 }\n}\n",
        ),
    ];

    for (name, expected_kind, src) in cases {
        assert_eq!(LangKind::from_path(name), Some(expected_kind));
        let funcs = parse_functions(name, src.as_bytes());
        assert!(!funcs.is_empty(), "{name}: expected parsed function");
        let f = &funcs[0].feat;
        assert!(f.has_rule_logic, "{name}: expected has_rule_logic=true");
        assert!(f.branches >= 1, "{name}: expected branches >= 1");
        assert!(!f.skel.is_empty(), "{name}: expected non-empty skel");
    }
}

#[test]
fn scan_shop_fixture_end_to_end_and_bundle_invariants() {
    let root = repo_root();
    let shop = root.join("examples/shop");
    let tmp = tempfile::tempdir().unwrap();
    let cfg = Config::default();
    let opts = ScanOptions {
        repo: shop.clone(),
        index: shop.join("scip.json"),
        out_dir: Some(tmp.path().to_path_buf()),
        layers: vec![
            "samename".to_string(),
            "fieldset".to_string(),
            "ast_shape".to_string(),
        ],
        bundle: BundleParams::default(),
    };
    let summary = run_scan(&cfg, &opts).unwrap();
    assert!(summary.candidates >= 1, "expected shop candidates");
    assert_eq!(summary.candidates, summary.bundles);

    let jsonl = fs::read_to_string(tmp.path().join("30-candidates/candidates.jsonl")).unwrap();
    let first: serde_json::Value = serde_json::from_str(jsonl.lines().next().unwrap()).unwrap();
    let cid = first["cid"].as_str().unwrap();
    let key = first["key"].as_str().unwrap();
    let bundle_md = fs::read_to_string(tmp.path().join(format!("40-bundles/{key}.md"))).unwrap();
    assert!(bundle_md.contains(&format!("- key: {key}")));
    assert!(
        !bundle_md.contains(cid),
        "INV-2 violated: bundle body must not contain cid {cid}"
    );
    let bundles_json: serde_json::Value = serde_json::from_str(
        &fs::read_to_string(tmp.path().join("40-bundles/bundles.json")).unwrap(),
    )
    .unwrap();
    assert!(bundles_json.get(key).is_some());
}

#[test]
fn scan_tiny_rs_fixture_detects_numeric_diff_and_rust_types() {
    let root = repo_root();
    let tiny_rs = root.join("tests/fixtures/tiny_rs");
    let tmp = tempfile::tempdir().unwrap();
    let cfg = Config::default();
    let opts = ScanOptions {
        repo: tiny_rs.clone(),
        index: tiny_rs.join("index.json"),
        out_dir: Some(tmp.path().to_path_buf()),
        layers: vec!["samename".to_string(), "fieldset".to_string()],
        bundle: BundleParams::default(),
    };
    let summary = run_scan(&cfg, &opts).unwrap();
    assert_eq!(summary.candidates, 1);
    let jsonl = fs::read_to_string(tmp.path().join("30-candidates/candidates.jsonl")).unwrap();
    let cand: serde_json::Value = serde_json::from_str(jsonl.lines().next().unwrap()).unwrap();
    assert_eq!(cand["extra"]["numeric_diff"], true);
    let key = cand["key"].as_str().unwrap();
    let bundle_md = fs::read_to_string(tmp.path().join(format!("40-bundles/{key}.md"))).unwrap();
    assert!(bundle_md.contains("```rust"));
    assert!(bundle_md.contains("numeric_diff"));
    assert!(bundle_md.contains("## 类型定义"));
    assert!(bundle_md.contains("pub struct Row"));
}

#[test]
fn scan_is_byte_for_byte_deterministic() {
    let root = repo_root();
    let shop = root.join("examples/shop");
    let tmp1 = tempfile::tempdir().unwrap();
    let tmp2 = tempfile::tempdir().unwrap();
    let cfg = Config::default();

    let s1 = run_scan(
        &cfg,
        &ScanOptions {
            repo: shop.clone(),
            index: shop.join("scip.json"),
            out_dir: Some(tmp1.path().to_path_buf()),
            layers: vec!["samename".to_string(), "fieldset".to_string()],
            bundle: BundleParams::default(),
        },
    )
    .unwrap();
    let s2 = run_scan(
        &cfg,
        &ScanOptions {
            repo: shop.clone(),
            index: shop.join("scip.json"),
            out_dir: Some(tmp2.path().to_path_buf()),
            layers: vec!["samename".to_string(), "fieldset".to_string()],
            bundle: BundleParams::default(),
        },
    )
    .unwrap();
    assert_eq!(s1.candidates, s2.candidates);
    assert_eq!(
        fs::read_to_string(tmp1.path().join("30-candidates/candidates.jsonl")).unwrap(),
        fs::read_to_string(tmp2.path().join("30-candidates/candidates.jsonl")).unwrap()
    );
    assert_eq!(
        fs::read_to_string(tmp1.path().join("40-bundles/bundles.json")).unwrap(),
        fs::read_to_string(tmp2.path().join("40-bundles/bundles.json")).unwrap()
    );
}
