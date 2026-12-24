//! `scip-typescript` 适配器：直接调用 `scip-typescript index` 产出二进制 `index.scip`。

use std::collections::BTreeSet;
use std::ffi::OsString;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::Instant;

use crate::config::Config;
use crate::langs::extensions_for;
use crate::pathutil::realpath_like;

use super::{
    abs_path, check_scip, find_tool, run_tool, scan_kept_files, tool_version, write_meta,
    AdapterError, AdapterMeta,
};

const INDEXER: &str = "scip-typescript";
const REL: &str = "node/node_modules/.bin/scip-typescript";

fn has_ts_config(dir: &Path) -> bool {
    dir.join("tsconfig.json").is_file() || dir.join("jsconfig.json").is_file()
}

fn find_ts_root(real_repo: &Path, rel_file: &str) -> Option<PathBuf> {
    let mut cur = real_repo.join(rel_file).parent()?.to_path_buf();
    loop {
        if !cur.starts_with(real_repo) {
            return None;
        }
        if has_ts_config(&cur) {
            return Some(cur);
        }
        if cur == real_repo {
            return None;
        }
        cur = cur.parent()?.to_path_buf();
    }
}

/// 发现 TS/JS 项目根（`tsconfig.json` / `jsconfig.json` / `pnpm-workspace.yaml`），按最浅目录去重。
pub fn discover_ts_roots(repo: &Path, kept_files: &[String]) -> Vec<PathBuf> {
    let real_repo = realpath_like(repo).unwrap_or_else(|_| repo.to_path_buf());
    if has_ts_config(&real_repo) || real_repo.join("pnpm-workspace.yaml").is_file() {
        return vec![real_repo];
    }
    let Some(exts) = extensions_for("ts") else {
        return Vec::new();
    };
    let mut roots = BTreeSet::new();
    for rel in kept_files {
        let low = rel.to_ascii_lowercase();
        if exts.iter().any(|e| low.ends_with(e.as_str())) {
            if let Some(r) = find_ts_root(&real_repo, rel) {
                roots.insert(r);
            }
        }
    }
    let mut ordered: Vec<PathBuf> = roots.into_iter().collect();
    ordered.sort_by_key(|p| (p.as_os_str().len(), p.clone()));
    let mut minimal: Vec<PathBuf> = Vec::new();
    for cand in ordered {
        if minimal.iter().any(|p| cand.starts_with(p)) {
            continue;
        }
        minimal.push(cand);
    }
    minimal
}

pub fn build(repo: &Path, out_dir: &Path, cfg: &Config) -> Result<AdapterMeta, AdapterError> {
    let bin = find_tool(cfg, INDEXER, REL).ok_or_else(|| {
        AdapterError::missing("缺工具：scip-typescript（安装：pnpm add -g @sourcegraph/scip-typescript 或配 adapter.toolchain）")
    })?;
    let real_repo = realpath_like(repo).unwrap_or_else(|_| repo.to_path_buf());
    let kept = scan_kept_files(repo, cfg);
    let roots = discover_ts_roots(repo, &kept);
    let has_pnpm_ws = real_repo.join("pnpm-workspace.yaml").is_file();
    if roots.is_empty() && !has_pnpm_ws {
        return Err(AdapterError::usage(
            "found TypeScript/JavaScript files but no tsconfig.json or jsconfig.json; add one or pass --index <path.scip>",
        ));
    }

    let t0 = Instant::now();
    fs::create_dir_all(out_dir)
        .map_err(|e| AdapterError::usage(format!("创建输出目录失败：{e}")))?;
    let abs_out = abs_path(out_dir)?;
    let out_scip = abs_out.join("index.scip");
    let mut args: Vec<OsString> = vec![
        "index".into(),
        "--no-progress-bar".into(),
        "--output".into(),
        out_scip.as_os_str().to_os_string(),
    ];
    if has_pnpm_ws {
        args.push("--pnpm-workspaces".into());
    } else if !(roots.len() == 1 && roots[0] == real_repo) {
        for r in &roots {
            let rel = r.strip_prefix(&real_repo).unwrap_or(r);
            args.push(rel.as_os_str().to_os_string());
        }
    }
    run_tool(&bin, &args, &real_repo, cfg, true)?;
    check_scip(&out_scip)?;
    let meta = AdapterMeta {
        adapter: "scip-typescript".to_string(),
        adapter_version: format!("{INDEXER}={}", tool_version(&bin, cfg)),
        scip_files: Vec::new(),
        adapters: Vec::new(),
        elapsed_sec: (t0.elapsed().as_secs_f64() * 10.0).round() / 10.0,
    };
    write_meta(out_dir, &meta)?;
    Ok(meta)
}
