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

fn copy_dir(src: &Path, dst: &Path) {
    fs::create_dir_all(dst).unwrap();
    for entry in fs::read_dir(src).unwrap() {
        let entry = entry.unwrap();
        let path = entry.path();
        let target = dst.join(entry.file_name());
        if path.is_dir() {
            copy_dir(&path, &target);
        } else {
            fs::copy(&path, &target).unwrap();
        }
    }
}

fn git_init_commit(repo: &Path) {
    let steps = [
        vec!["init"],
        vec!["config", "user.email", "test@example.com"],
        vec!["config", "user.name", "test"],
        vec!["add", "."],
        vec!["commit", "-m", "init"],
    ];
    for args in steps {
        let status = Command::new("git")
            .args(args)
            .current_dir(repo)
            .output()
            .unwrap()
            .status;
        assert!(status.success(), "git command failed");
    }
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
fn eval_computes_precision_and_kappa_readonly() {
    let root = repo_root();
    let tmp = tempfile::tempdir().unwrap();
    let shop = tmp.path().join("shop");
    copy_dir(&root.join("examples/shop"), &shop);
    git_init_commit(&shop);

    let shop_s = shop.to_string_lossy().to_string();
    let idx_s = shop.join("index.scip").to_string_lossy().to_string();

    let (rc, out, err) = run_dv(&["scan", "--repo", &shop_s, "--index", &idx_s]);
    assert_eq!(rc, 0, "scan stderr: {err}\nstdout: {out}");

    let (rc, out, err) = run_dv(&[
        "verdict",
        "c001",
        "--repo",
        &shop_s,
        "--verdict",
        "fork",
        "--consistent",
        "no",
        "--note",
        "test",
    ]);
    assert_eq!(rc, 0, "verdict stderr: {err}\nstdout: {out}");

    let (rc, out, err) = run_dv(&["snapshot", "--repo", &shop_s]);
    assert_eq!(rc, 0, "snapshot stderr: {err}\nstdout: {out}");

    let layout = Layout::new(&shop, None);
    let snap_name = store::resolve_snapshot(&layout, "").unwrap();
    let (_meta, forks) = store::load_snapshot(&layout, &snap_name).unwrap();
    let key = &forks[0].key;
    let l1 = tmp.path().join("labels1.jsonl");
    let l2 = tmp.path().join("labels2.jsonl");
    let line = format!(
        "{}\n",
        json!({"key": key, "label": "inconsistent", "origin": "ai"})
    );
    fs::write(&l1, &line).unwrap();
    fs::write(&l2, &line).unwrap();

    let (rc, ev_out, err) = run_dv(&[
        "eval",
        "--repo",
        &shop_s,
        "--labels",
        l1.to_str().unwrap(),
        "--second-labels",
        l2.to_str().unwrap(),
        "--json",
    ]);
    assert_eq!(rc, 0, "eval stderr: {err}");
    let ev: Value = serde_json::from_str(&ev_out).unwrap();
    assert_eq!(ev["labeled"], 1);
    assert_eq!(ev["precision_at"][0]["precision"], 1.0);
    assert_eq!(ev["agreement"]["rate"], 1.0);
}

#[test]
fn subcommand_help_and_removed_demo() {
    let (rc, out, _err) = run_dv(&["scan", "--help"]);
    assert_eq!(rc, 0);
    assert!(out.contains("--index"), "stdout: {out}");

    let (rc, out, _err) = run_dv(&["doctor", "-h"]);
    assert_eq!(rc, 0);
    assert!(out.contains("--json"), "stdout: {out}");

    let (rc, _out, err) = run_dv(&["demo"]);
    assert_eq!(rc, 2);
    assert!(
        err.contains("未知命令") || err.contains("unknown command"),
        "stderr: {err}"
    );
}

#[test]
fn cli_v04_polish_regressions() {
    let tmp = tempfile::tempdir().unwrap();
    let repo_s = tmp.path().to_string_lossy().to_string();

    // --flag=value syntax works everywhere
    let (rc, out, err) = run_dv(&["doctor", &format!("--repo={repo_s}"), "--json"]);
    assert_eq!(rc, 0, "stderr: {err}\nstdout: {out}");

    // Unknown flags on `dv layers` must fail with exit 2
    let (rc, _out, _err) = run_dv(&["layers", "--bogus"]);
    assert_eq!(rc, 2);

    // Bilingual --lang en / --lang zh help and doctor hints
    let (rc, out_en, _err) = run_dv(&["--lang", "en", "--help"]);
    assert_eq!(rc, 0);
    assert!(out_en.contains("Usage:"), "out_en: {out_en}");
    assert!(out_en.contains("Core commands:"), "out_en: {out_en}");

    let (rc, out_zh, _err) = run_dv(&["--lang=zh", "--help"]);
    assert_eq!(rc, 0);
    assert!(out_zh.contains("用法："), "out_zh: {out_zh}");
    assert!(out_zh.contains("核心命令："), "out_zh: {out_zh}");

    let (rc, scan_en, _err) = run_dv(&["scan", "--lang", "en", "--help"]);
    assert_eq!(rc, 0);
    assert!(scan_en.contains("Examples:"), "scan_en: {scan_en}");

    let (rc, doc_en, _err) = run_dv(&["doctor", "--lang", "en", "--repo", &repo_s]);
    assert_eq!(rc, 0);
    assert!(doc_en.contains("statically compiled"), "doc_en: {doc_en}");

    let (rc, layers_en, _err) = run_dv(&["layers", "--lang", "en"]);
    assert_eq!(rc, 0);
    assert!(
        layers_en.contains("Same top-level definition name"),
        "layers_en: {layers_en}"
    );
    assert!(
        !layers_en.contains("同名顶层定义"),
        "layers_en leaked Chinese: {layers_en}"
    );

    let (rc, adapters_en, _err) = run_dv(&["adapters", "--lang", "en", "--repo", &repo_s]);
    assert_eq!(rc, 0);
    assert!(
        adapters_en.contains("TS/JS indexer"),
        "adapters_en: {adapters_en}"
    );
    assert!(
        !adapters_en.contains("索引器"),
        "adapters_en leaked Chinese: {adapters_en}"
    );

    // `dv config show` prints expanded resolved fields
    let (rc, cfg_out, err) = run_dv(&["config", "show", "--repo", &repo_s]);
    assert_eq!(rc, 0, "stderr: {err}");
    assert!(cfg_out.contains("config:"), "cfg_out: {cfg_out}");
    assert!(cfg_out.contains("adapter.name:"), "cfg_out: {cfg_out}");
    assert!(cfg_out.contains("index.include:"), "cfg_out: {cfg_out}");
    assert!(cfg_out.contains("index.exclude:"), "cfg_out: {cfg_out}");
    assert!(cfg_out.contains("bundle:"), "cfg_out: {cfg_out}");

    // Unknown field in divergence.json must be rejected (exit 2)
    fs::write(
        tmp.path().join("divergence.json"),
        r#"{"judge":{"endpont":"http://localhost:11434/v1"}}"#,
    )
    .unwrap();
    let (rc, _out, _err) = run_dv(&["config", "show", "--repo", &repo_s]);
    assert_eq!(rc, 2);
}

#[test]
fn diff_accepts_flags_before_positionals() {
    let root = repo_root();
    let tmp = tempfile::tempdir().unwrap();
    let shop = tmp.path().join("shop");
    copy_dir(&root.join("examples/shop"), &shop);
    git_init_commit(&shop);
    let shop_s = shop.to_string_lossy().to_string();
    let idx_s = shop.join("index.scip").to_string_lossy().to_string();

    let (rc, _out, err) = run_dv(&["scan", "--repo", &shop_s, "--index", &idx_s, "--quiet"]);
    assert_eq!(rc, 0, "scan stderr: {err}");
    let (rc, snap_out, err) = run_dv(&["snapshot", "--repo", &shop_s, "--json"]);
    assert_eq!(rc, 0, "snapshot stderr: {err}");
    let snap_meta: Value = serde_json::from_str(&snap_out).unwrap();
    let snap_name = snap_meta["name"].as_str().unwrap();

    let (rc, out, err) = run_dv(&[
        "diff",
        "--repo",
        &shop_s,
        snap_name,
        snap_name,
        "--format=json",
    ]);
    assert_eq!(rc, 0, "diff stderr: {err}\nstdout: {out}");
    let rep: Value = serde_json::from_str(&out).unwrap();
    assert_eq!(rep["comparable"], true);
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
