use std::fs;
use std::path::{Path, PathBuf};

use divergence::adapters::{self, resolve_names};
use divergence::config::Config;
use divergence::indexfile::{iter_documents, merge_scip_files, ScipDocument};
use prost::Message;

fn repo_root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("rust/ must live inside repo root")
        .to_path_buf()
}

fn encode_index(docs: &[ScipDocument]) -> Vec<u8> {
    let mut out = Vec::new();
    for doc in docs {
        let payload = doc.encode_to_vec();
        out.push((2 << 3) | 2);
        let mut len = payload.len();
        loop {
            let mut b = (len & 0x7f) as u8;
            len >>= 7;
            if len != 0 {
                b |= 0x80;
            }
            out.push(b);
            if len == 0 {
                break;
            }
        }
        out.extend_from_slice(&payload);
    }
    out
}

#[test]
fn auto_detects_polyglot_adapters() {
    let tmp = tempfile::tempdir().unwrap();
    let repo = tmp.path();
    fs::create_dir_all(repo.join("src")).unwrap();
    fs::create_dir_all(repo.join("crates/core/src")).unwrap();
    fs::write(repo.join("src/app.py"), "def f(): pass\n").unwrap();
    fs::write(
        repo.join("crates/core/Cargo.toml"),
        "[package]\nname='core'\n",
    )
    .unwrap();
    fs::write(repo.join("crates/core/src/lib.rs"), "pub fn f() {}\n").unwrap();

    let cfg = Config::default();
    let found = resolve_names(repo, &cfg, None).unwrap();
    assert_eq!(found, vec!["scip-python", "scip-rust"]);
}

#[test]
fn merge_scip_files_prefixes_relative_paths() {
    let tmp = tempfile::tempdir().unwrap();
    let a = tmp.path().join("a.scip");
    let b = tmp.path().join("b.scip");
    let out = tmp.path().join("merged.scip");

    fs::write(
        &a,
        encode_index(&[ScipDocument {
            relative_path: "src/lib.rs".to_string(),
            occurrences: Vec::new(),
            symbols: Vec::new(),
            language: "rust".to_string(),
            position_encoding: 1,
        }]),
    )
    .unwrap();
    fs::write(
        &b,
        encode_index(&[ScipDocument {
            relative_path: "src/main.rs".to_string(),
            occurrences: Vec::new(),
            symbols: Vec::new(),
            language: "rust".to_string(),
            position_encoding: 1,
        }]),
    )
    .unwrap();

    merge_scip_files(
        &[(a, "crates/a".to_string()), (b, "crates/b".to_string())],
        &out,
    )
    .unwrap();
    let docs: Vec<ScipDocument> = iter_documents(&out)
        .unwrap()
        .collect::<Result<_, _>>()
        .unwrap();
    let paths: Vec<&str> = docs.iter().map(|d| d.relative_path.as_str()).collect();
    assert_eq!(paths, vec!["crates/a/src/lib.rs", "crates/b/src/main.rs"]);
}

#[test]
fn prebuilt_copies_and_validates_binary_scip() {
    let root = repo_root();
    let shop = root.join("examples/shop");
    let tmp = tempfile::tempdir().unwrap();
    let out_dir = tmp.path().join("10-index");
    let cfg = Config::default();
    let names = vec!["prebuilt".to_string()];
    let (meta, paths) = adapters::build_all(&shop, &out_dir, &names, &cfg).unwrap();
    assert_eq!(meta.adapter, "prebuilt");
    assert_eq!(paths, vec![out_dir.join("index.scip")]);
    assert!(out_dir.join("index.scip").is_file());
    assert!(out_dir.join("meta.json").is_file());
}
