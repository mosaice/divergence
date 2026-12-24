//! `scip-rust` 适配器：直接调用 `rust-analyzer scip` 产出二进制 `index.scip`。

use std::collections::BTreeSet;
use std::ffi::OsString;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::Instant;

use crate::config::Config;
use crate::indexfile::merge_scip_files;
use crate::pathutil::realpath_like;

use super::{
    abs_path, check_scip, find_tool, run_tool, scan_kept_files, tool_version, write_meta,
    AdapterError, AdapterMeta,
};

struct PartCleanup(Vec<PathBuf>);

impl Drop for PartCleanup {
    fn drop(&mut self) {
        for p in &self.0 {
            let _ = fs::remove_file(p);
        }
    }
}

const INDEXER: &str = "rust-analyzer";
const REL: &str = "bin/rust-analyzer";

fn find_cargo_root(real_repo: &Path, rel_file: &str) -> Option<PathBuf> {
    let mut cur = real_repo.join(rel_file).parent()?.to_path_buf();
    loop {
        if !cur.starts_with(real_repo) {
            return None;
        }
        if cur.join("Cargo.toml").is_file() {
            return Some(cur);
        }
        if cur == real_repo {
            return None;
        }
        cur = cur.parent()?.to_path_buf();
    }
}

fn is_cargo_workspace(dir: &Path) -> bool {
    let Ok(text) = fs::read_to_string(dir.join("Cargo.toml")) else {
        return false;
    };
    text.lines().any(|raw| {
        let line = raw.split('#').next().unwrap_or("").trim();
        line == "[workspace]" || line.starts_with("[workspace.")
    })
}

pub fn discover_cargo_roots(repo: &Path, kept_files: &[String]) -> Vec<PathBuf> {
    let real_repo = realpath_like(repo).unwrap_or_else(|_| repo.to_path_buf());
    let root_has_manifest = real_repo.join("Cargo.toml").is_file();
    if root_has_manifest && is_cargo_workspace(&real_repo) {
        return vec![real_repo];
    }
    let mut roots = BTreeSet::new();
    for rel in kept_files {
        if rel.to_ascii_lowercase().ends_with(".rs") {
            if let Some(r) = find_cargo_root(&real_repo, rel) {
                roots.insert(r);
            }
        }
    }
    if roots.is_empty() && root_has_manifest {
        return vec![real_repo];
    }
    let mut ordered: Vec<PathBuf> = roots.into_iter().collect();
    ordered.sort_by_key(|p| (p.as_os_str().len(), p.clone()));
    let mut minimal: Vec<PathBuf> = Vec::new();
    for cand in ordered {
        if minimal
            .iter()
            .any(|p| cand.starts_with(p) && is_cargo_workspace(p))
        {
            continue;
        }
        minimal.push(cand);
    }
    minimal
}

pub fn build(repo: &Path, out_dir: &Path, cfg: &Config) -> Result<AdapterMeta, AdapterError> {
    let bin = find_tool(cfg, INDEXER, REL).ok_or_else(|| {
        AdapterError::missing("缺工具：rust-analyzer（rustup component add rust-analyzer）")
    })?;
    let real_repo = realpath_like(repo).unwrap_or_else(|_| repo.to_path_buf());
    let kept = scan_kept_files(repo, cfg);
    let roots = discover_cargo_roots(repo, &kept);
    if roots.is_empty() {
        return Err(AdapterError::usage(
            "找不到 Cargo.toml（根目录或含 .rs 文件的子目录）",
        ));
    }

    let t0 = Instant::now();
    fs::create_dir_all(out_dir)
        .map_err(|e| AdapterError::usage(format!("创建输出目录失败：{e}")))?;
    let abs_out = abs_path(out_dir)?;
    let out_scip = abs_out.join("index.scip");

    if roots.len() == 1 && roots[0] == real_repo {
        let args: Vec<OsString> = vec![
            "scip".into(),
            ".".into(),
            "--output".into(),
            out_scip.as_os_str().to_os_string(),
        ];
        run_tool(&bin, &args, &real_repo, cfg, false)?;
    } else {
        let mut parts: Vec<(PathBuf, String)> = Vec::new();
        let mut cleanup = PartCleanup(Vec::new());
        for (i, crate_root) in roots.iter().enumerate() {
            let prefix = crate_root
                .strip_prefix(&real_repo)
                .map(|p| p.to_string_lossy().replace('\\', "/"))
                .unwrap_or_default();
            let part_scip = abs_out.join(format!("part-{i}.scip"));
            cleanup.0.push(part_scip.clone());
            let args: Vec<OsString> = vec![
                "scip".into(),
                ".".into(),
                "--output".into(),
                part_scip.as_os_str().to_os_string(),
            ];
            run_tool(&bin, &args, crate_root, cfg, false)?;
            parts.push((part_scip, prefix));
        }
        merge_scip_files(&parts, &out_scip)
            .map_err(|e| AdapterError::usage(format!("合并 Rust 子索引失败：{e}")))?;
    }

    check_scip(&out_scip)?;
    let meta = AdapterMeta {
        adapter: "scip-rust".to_string(),
        adapter_version: format!("{INDEXER}={}", tool_version(&bin, cfg)),
        scip_files: Vec::new(),
        adapters: Vec::new(),
        elapsed_sec: (t0.elapsed().as_secs_f64() * 10.0).round() / 10.0,
    };
    write_meta(out_dir, &meta)?;
    Ok(meta)
}
