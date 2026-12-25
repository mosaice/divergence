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

#[test]
fn anchored_fixtures_exclude_keeps_nested_user_fixtures() {
    let cfg = Config::default();
    assert!(!cfg.kept("fixtures/tiny_rs/Cargo.toml"));
    assert!(!cfg.kept("fixtures/tiny_rs/src/a.rs"));
    assert!(cfg.kept("src/billing/fixtures/calc.py"));
    assert!(cfg.kept("packages/app/fixtures/rules.ts"));
}

#[test]
fn check_scip_rejects_truncation_after_first_document() {
    let tmp = tempfile::tempdir().unwrap();
    let scip_path = tmp.path().join("truncated.scip");
    let mut bytes = encode_index(&[ScipDocument {
        relative_path: "src/ok.rs".to_string(),
        occurrences: Vec::new(),
        symbols: Vec::new(),
        language: "rust".to_string(),
        position_encoding: 1,
    }]);
    // 第二个 document 截断（声明长度 50，实际只有 2 字节）
    bytes.extend_from_slice(&[0x12, 50, 0x0a, 0x03]);
    fs::write(&scip_path, bytes).unwrap();
    assert!(adapters::check_scip(&scip_path).is_err());
}

#[test]
fn ts_nested_discovery_and_missing_tsconfig_behavior() {
    let tmp = tempfile::tempdir().unwrap();

    // 1) 纯 TS/JS 目录无 tsconfig.json -> 明确报错（不能静默跳过或误报“未探测到源码”）
    let bare_ts = tmp.path().join("bare-ts");
    fs::create_dir_all(bare_ts.join("src")).unwrap();
    fs::write(bare_ts.join("src/a.ts"), "export const x = 1;\n").unwrap();
    let cfg = Config::default();
    let err = adapters::resolve_adapters(&bare_ts, &cfg, None).unwrap_err();
    assert!(
        err.message.contains("tsconfig.json"),
        "expected tsconfig.json hint, got: {}",
        err.message
    );
    assert!(!err.missing_tool);

    // 2) 混语仓（Py + 无 tsconfig 的 .ts）-> 运行 scip-python 并发出显式 warning
    let mixed = tmp.path().join("mixed");
    fs::create_dir_all(mixed.join("pkg")).unwrap();
    fs::create_dir_all(mixed.join("demo")).unwrap();
    fs::write(mixed.join("pkg/a.py"), "def f(): pass\n").unwrap();
    fs::write(mixed.join("demo/b.ts"), "export const y = 2;\n").unwrap();
    let resolved = adapters::resolve_adapters(&mixed, &cfg, None).unwrap();
    assert_eq!(resolved.names, vec!["scip-python"]);
    assert!(
        resolved
            .warnings
            .iter()
            .any(|w| w.contains("scip-typescript") && w.contains("tsconfig.json")),
        "expected scip-typescript warning, got: {:?}",
        resolved.warnings
    );

    // 3) 嵌套 web/tsconfig.json -> 自动探测到 scip-typescript 且零告警
    let nested = tmp.path().join("nested");
    fs::create_dir_all(nested.join("web/src")).unwrap();
    fs::write(nested.join("web/tsconfig.json"), "{}\n").unwrap();
    fs::write(nested.join("web/src/a.ts"), "export const z = 3;\n").unwrap();
    let resolved_nested = adapters::resolve_adapters(&nested, &cfg, None).unwrap();
    assert_eq!(resolved_nested.names, vec!["scip-typescript"]);
    assert!(resolved_nested.warnings.is_empty());
}

#[test]
fn format_tool_failure_extracts_root_cause_before_backtrace() {
    let stderr = "\
Generating SCIP start...
Error: Failed to load the project at /tmp/broken/Cargo.toml

Caused by:
    no targets specified in the manifest

Stack backtrace:
   0: <std::backtrace::Backtrace>::create
   8: __pthread_exit
";
    let msg =
        adapters::format_tool_failure("rust-analyzer", 1, Path::new("/tmp/broken"), stderr, "");
    assert!(msg.contains("Failed to load"), "msg={msg}");
    assert!(msg.contains("no targets specified"), "msg={msg}");
    assert!(msg.contains("/tmp/broken"), "msg={msg}");
    assert!(!msg.contains("__pthread_exit"), "msg={msg}");
}

#[cfg(unix)]
#[test]
fn run_tool_and_probe_version_catch_fake_executable_failures() {
    use std::os::unix::fs::PermissionsExt;

    let tmp = tempfile::tempdir().unwrap();
    let cfg = Config::default();

    // 1) 子进程只写 stdout 失败 -> 仍能提取错误信息
    let stdout_fail = tmp.path().join("stdout-fail.sh");
    fs::write(
        &stdout_fail,
        "#!/bin/sh\necho 'stdout fatal error: bad config'\nexit 1\n",
    )
    .unwrap();
    fs::set_permissions(&stdout_fail, fs::Permissions::from_mode(0o755)).unwrap();
    let err = adapters::run_tool(&stdout_fail, &["arg"], tmp.path(), &cfg, false).unwrap_err();
    assert!(
        err.message.contains("stdout fatal error: bad config"),
        "err={}",
        err.message
    );
    assert!(
        err.message.contains(&tmp.path().display().to_string()),
        "err={}",
        err.message
    );

    // 2) --version 崩溃的假二进制在 describe_adapters_lang 中必须标为不可用（不能 [OK] ...=?）
    let tc = tmp.path().join("tc");
    let fake_ra = tc.join("bin/rust-analyzer");
    fs::create_dir_all(fake_ra.parent().unwrap()).unwrap();
    fs::write(&fake_ra, "#!/bin/sh\necho 'boom' >&2\nexit 1\n").unwrap();
    fs::set_permissions(&fake_ra, fs::Permissions::from_mode(0o755)).unwrap();

    let mut cfg_tc = Config::default();
    cfg_tc.adapter.toolchain = tc.to_string_lossy().to_string();
    let infos = divergence::settings::describe_adapters_lang(
        tmp.path(),
        &cfg_tc,
        divergence::i18n::Lang::En,
    );
    let ra = infos.iter().find(|i| i.name == "scip-rust").unwrap();
    assert!(
        !ra.available,
        "broken --version must not be marked available"
    );
    assert!(
        ra.reason.contains("health check failed"),
        "reason={}",
        ra.reason
    );
}

#[cfg(unix)]
#[test]
fn run_tool_caps_noisy_stderr_and_does_not_hang_on_grandchild_pipe() {
    use std::os::unix::fs::PermissionsExt;
    use std::time::{Duration, Instant};

    let tmp = tempfile::tempdir().unwrap();
    let cfg = Config::default();

    // 1) >3 MB stderr with root cause on line 1 -> must not OOM/deadlock and must keep root cause
    let noisy = tmp.path().join("noisy.sh");
    fs::write(
        &noisy,
        "#!/bin/sh\necho 'Error: root cause line' >&2\nyes 'spam spam spam spam spam spam spam spam' | head -n 90000 >&2\nexit 1\n",
    )
    .unwrap();
    fs::set_permissions(&noisy, fs::Permissions::from_mode(0o755)).unwrap();
    let err = adapters::run_tool(&noisy, &[] as &[&str], tmp.path(), &cfg, false).unwrap_err();
    assert!(
        err.message.contains("Error: root cause line"),
        "lost root cause: {}",
        err.message
    );

    // 2) Child spawns grandchild inheriting stdout/stderr, then sleeps past timeout
    let hang = tmp.path().join("hang.sh");
    fs::write(&hang, "#!/bin/sh\nsleep 30 &\nsleep 30\n").unwrap();
    fs::set_permissions(&hang, fs::Permissions::from_mode(0o755)).unwrap();
    let t0 = Instant::now();
    let err_to = adapters::run_tool_with_timeout(
        &hang,
        &[] as &[&str],
        tmp.path(),
        &cfg,
        false,
        Duration::from_millis(200),
    )
    .unwrap_err();
    assert!(
        err_to.message.contains("超时"),
        "expected timeout error, got: {}",
        err_to.message
    );
    assert!(
        t0.elapsed() < Duration::from_secs(3),
        "run_tool_with_timeout blocked on grandchild pipe: {:?}",
        t0.elapsed()
    );
}
