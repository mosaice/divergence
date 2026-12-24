use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;

use serde_json::{json, Value};

use divergence::layout::Layout;
use divergence::store;

fn repo_root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("rust/ must live inside repo root")
        .to_path_buf()
}

fn dv_bin() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_dv"))
}

fn run_dv(args: &[&str]) -> (i32, String, String) {
    let out = Command::new(dv_bin()).args(args).output().unwrap();
    (
        out.status.code().unwrap_or(-1),
        String::from_utf8_lossy(&out.stdout).to_string(),
        String::from_utf8_lossy(&out.stderr).to_string(),
    )
}

#[test]
fn doctor_is_readonly_and_checks_builtin_tree_sitter() {
    let tmp = tempfile::tempdir().unwrap();
    let repo_s = tmp.path().to_string_lossy().to_string();
    let (rc, out, _err) = run_dv(&["doctor", "--repo", &repo_s, "--json"]);
    assert_eq!(rc, 0, "stdout: {out}");
    let rows: Value = serde_json::from_str(&out).unwrap();
    let arr = rows.as_array().unwrap();
    assert!(arr
        .iter()
        .any(|r| r["name"] == "tree-sitter" && r["ok"] == true));
    assert!(!tmp.path().join(".divergence").exists());
}

#[test]
fn demo_runs_offline_and_supports_keep() {
    let root = repo_root();
    let examples = root.join("examples");
    let ex_s = examples.to_string_lossy().to_string();
    let tmp = tempfile::tempdir().unwrap();
    let keep = tmp.path().join("kept-demo");
    let keep_s = keep.to_string_lossy().to_string();

    let (rc, out, err) = run_dv(&["demo", "--examples", &ex_s, "--keep", &keep_s]);
    assert_eq!(rc, 0, "stderr: {err}\nstdout: {out}");
    assert!(out.contains("要处理"));
    assert!(out.contains("examples/edge"));
    assert!(keep.join(".divergence/index.json").is_file());

    // 在保留的 demo 快照上验证 dv eval（含 Cohen's kappa 与只读）
    let layout = Layout::new(&keep, None);
    let snap_name = store::resolve_snapshot(&layout, "").unwrap();
    let (_meta, forks) = store::load_snapshot(&layout, &snap_name).unwrap();
    let key = &forks[0].key;
    let l1 = tmp.path().join("labels1.jsonl");
    let l2 = tmp.path().join("labels2.jsonl");
    fs::write(
        &l1,
        format!(
            "{}\n",
            json!({"key": key, "label": "inconsistent", "origin": "ai"})
        ),
    )
    .unwrap();
    fs::write(
        &l2,
        format!(
            "{}\n",
            json!({"key": key, "label": "inconsistent", "origin": "ai"})
        ),
    )
    .unwrap();
    let (rc, ev_out, err) = run_dv(&[
        "eval",
        "--repo",
        &keep_s,
        "--labels",
        l1.to_str().unwrap(),
        "--second-labels",
        l2.to_str().unwrap(),
        "--json",
    ]);
    assert_eq!(rc, 0, "stderr: {err}");
    let ev: Value = serde_json::from_str(&ev_out).unwrap();
    assert_eq!(ev["labeled"], 1);
    assert_eq!(ev["precision_at"][0]["precision"], 1.0);
    assert_eq!(ev["agreement"]["rate"], 1.0);
}

#[test]
fn bench_evaluates_shop_variants_without_writing_workdir() {
    let root = repo_root();
    let shop = root.join("examples/shop");
    let shop_s = shop.to_string_lossy().to_string();
    let idx_s = shop.join("index.scip").to_string_lossy().to_string();

    let (rc, out, err) = run_dv(&[
        "bench",
        "--repo",
        &shop_s,
        "--index",
        &idx_s,
        "--layers",
        "samename,fieldset",
        "--clones",
        "4",
        "--seed",
        "0",
        "--json",
    ]);
    assert_eq!(rc, 0, "stderr: {err}");
    let rep: Value = serde_json::from_str(&out).unwrap();
    assert_eq!(rep["recall"]["samename@1"]["by_variant"]["copy"], 1.0);
    assert_eq!(rep["recall"]["samename@1"]["by_variant"]["rename"], 0.0);
    assert_eq!(rep["recall"]["fieldset@7"]["by_variant"]["copy"], 1.0);
    assert_eq!(rep["recall"]["fieldset@7"]["by_variant"]["rename"], 1.0);
    assert!(!shop.join(".divergence").exists());
}
