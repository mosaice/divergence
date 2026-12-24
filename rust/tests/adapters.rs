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

#[test]
fn prebuilt_reuses_index_inside_index_dir_without_deleting_it() {
    let root = repo_root();
    let shop_scip = root.join("examples/shop/index.scip");
    let tmp = tempfile::tempdir().unwrap();
    let out_dir = tmp.path().join("10-index");
    fs::create_dir_all(&out_dir).unwrap();
    let in_place = out_dir.join("index.scip");
    fs::copy(&shop_scip, &in_place).unwrap();
    fs::write(out_dir.join("stale.txt"), "remove me").unwrap();

    let mut cfg = Config::default();
    cfg.adapter.path = in_place.to_string_lossy().to_string();
    let names = vec!["prebuilt".to_string()];
    let (meta, paths) = adapters::build_all(tmp.path(), &out_dir, &names, &cfg).unwrap();
    assert_eq!(meta.adapter, "prebuilt");
    assert_eq!(paths, vec![in_place.clone()]);
    assert!(in_place.is_file());
    assert!(!out_dir.join("stale.txt").exists());
}

#[test]
fn merge_scip_files_rejects_self_overwrite_and_preserves_existing_on_error() {
    let tmp = tempfile::tempdir().unwrap();
    let src = tmp.path().join("a.scip");
    let existing = tmp.path().join("existing.scip");
    fs::write(
        &src,
        encode_index(&[ScipDocument {
            relative_path: "src/lib.rs".to_string(),
            occurrences: Vec::new(),
            symbols: Vec::new(),
            language: "rust".to_string(),
            position_encoding: 1,
        }]),
    )
    .unwrap();
    fs::write(&existing, b"original-content").unwrap();

    // 自覆盖必须拒绝且不破坏输入
    assert!(merge_scip_files(&[(src.clone(), "p".to_string())], &src).is_err());
    let docs: Vec<ScipDocument> = iter_documents(&src)
        .unwrap()
        .collect::<Result<_, _>>()
        .unwrap();
    assert_eq!(docs.len(), 1);

    // 合并中途失败不得破坏已有 out 文件
    let bad = tmp.path().join("bad.scip");
    fs::write(&bad, [0x12, 0x05, 0x0a]).unwrap();
    assert!(
        merge_scip_files(&[(src, "a".to_string()), (bad, "b".to_string())], &existing).is_err()
    );
    assert_eq!(fs::read(&existing).unwrap(), b"original-content");
}

#[cfg(unix)]
#[test]
fn walk_dir_ignores_symlink_cycles_and_find_tool_checks_exec_bit() {
    use std::os::unix::fs::{symlink, PermissionsExt};

    let tmp = tempfile::tempdir().unwrap();
    let repo = tmp.path().join("repo");
    fs::create_dir_all(repo.join("src")).unwrap();
    fs::write(repo.join("src/app.py"), "def f(): pass\n").unwrap();
    symlink(&repo, repo.join("src/loop")).unwrap();

    let cfg = Config::default();
    let found = resolve_names(&repo, &cfg, None).unwrap();
    assert_eq!(found, vec!["scip-python"]);

    // toolchain 中的非可执行同名文件必须被忽略
    let tc = tmp.path().join("tc");
    let fake_bin = tc.join("bin/rust-analyzer");
    fs::create_dir_all(fake_bin.parent().unwrap()).unwrap();
    fs::write(&fake_bin, "#!/bin/sh\n").unwrap();
    fs::set_permissions(&fake_bin, fs::Permissions::from_mode(0o644)).unwrap();

    let mut cfg_tc = Config::default();
    cfg_tc.adapter.toolchain = tc.to_string_lossy().to_string();
    let found_tool = adapters::find_tool(&cfg_tc, "rust-analyzer", "bin/rust-analyzer");
    if let Some(p) = found_tool {
        assert_ne!(p, fake_bin);
    }
}
