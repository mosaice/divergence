//! Rust 主干架构约束（与仓库根 `spec/` 与 `AGENTS.md` 对齐）。

use std::fs;
use std::path::{Path, PathBuf};

fn repo_root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("rust/ must live inside repo root")
        .to_path_buf()
}

fn collect_rs_files(dir: &Path, out: &mut Vec<PathBuf>) {
    let entries = fs::read_dir(dir).expect("read dir");
    for entry in entries.flatten() {
        let path = entry.path();
        if path.is_dir() {
            collect_rs_files(&path, out);
        } else if path.extension().and_then(|e| e.to_str()) == Some("rs") {
            out.push(path);
        }
    }
}

fn rel_unix(root: &Path, path: &Path) -> String {
    path.strip_prefix(root)
        .expect("under root")
        .to_string_lossy()
        .replace('\\', "/")
}

#[test]
fn shared_specs_present_at_repo_root() {
    let root = repo_root();
    for rel in [
        "spec/protocol.json",
        "spec/languages.json",
        "spec/ast_ir.json",
        "spec/judge-prompt.md",
    ] {
        assert!(root.join(rel).is_file(), "missing shared spec: {rel}");
    }
}

#[test]
fn rust_never_references_workbench() {
    let root = repo_root();
    let self_file = root.join("rust/tests/architecture.rs");
    let mut files = Vec::new();
    collect_rs_files(&root.join("rust/src"), &mut files);
    collect_rs_files(&root.join("rust/tests"), &mut files);
    for file in files {
        if file == self_file {
            continue;
        }
        let text = fs::read_to_string(&file).expect("read rs");
        let rel = rel_unix(&root, &file);
        assert!(
            !text.contains("workbench/"),
            "{rel} must not reference workbench/"
        );
        assert!(
            !text.contains("src/divergence"),
            "{rel} must not reference src/divergence"
        );
    }
}

#[test]
fn no_network_outside_judge_provider() {
    let root = repo_root();
    let mut files = Vec::new();
    collect_rs_files(&root.join("rust/src"), &mut files);
    for file in files {
        let rel = rel_unix(&root, &file);
        if rel == "rust/src/judge/provider.rs" {
            continue;
        }
        let text = fs::read_to_string(&file).expect("read rs");
        let code: String = text
            .lines()
            .filter(|l| !l.trim_start().starts_with("//"))
            .collect::<Vec<_>>()
            .join("\n");
        if rel == "rust/src/judge/run.rs" {
            // run.rs may borrow `&ureq::Agent` constructed by provider.rs, never initiate requests.
            let stripped = code.replace("ureq::Agent", "");
            assert!(
                !stripped.contains("ureq"),
                "{rel} must not call ureq directly (network is restricted to rust/src/judge/provider.rs)"
            );
            continue;
        }
        assert!(
            !code.contains("ureq"),
            "{rel} must not use ureq (network is restricted to rust/src/judge/provider.rs)"
        );
    }
}

#[test]
fn no_workdir_literal_outside_layout() {
    let root = repo_root();
    let mut files = Vec::new();
    collect_rs_files(&root.join("rust/src"), &mut files);
    for file in files {
        let rel = rel_unix(&root, &file);
        if rel == "rust/src/layout.rs" {
            continue;
        }
        let text = fs::read_to_string(&file).expect("read rs");
        for (idx, line) in text.lines().enumerate() {
            let trimmed = line.trim_start();
            if trimmed.starts_with("//") {
                continue;
            }
            assert!(
                !trimmed.contains("\".divergence"),
                "{rel}:{} must not hardcode .divergence path (use layout::Layout)",
                idx + 1
            );
        }
    }
}

#[test]
fn no_exit_or_stdio_macros_outside_cli() {
    let root = repo_root();
    let mut files = Vec::new();
    collect_rs_files(&root.join("rust/src"), &mut files);
    for file in files {
        let rel = rel_unix(&root, &file);
        if rel == "rust/src/main.rs" || rel.starts_with("rust/src/cli/") {
            continue;
        }
        let text = fs::read_to_string(&file).expect("read rs");
        for (idx, line) in text.lines().enumerate() {
            let trimmed = line.trim_start();
            if trimmed.starts_with("//") {
                continue;
            }
            for banned in [
                "std::process::exit",
                "println!",
                "eprintln!",
                "print!",
                "eprint!",
            ] {
                assert!(
                    !trimmed.contains(banned),
                    "{rel}:{} must not use {banned} outside cli/main.rs",
                    idx + 1
                );
            }
        }
    }
}
