//! `prebuilt` 适配器：直接复用现成的二进制 `index.scip`。

use std::fs;
use std::path::{Path, PathBuf};
use std::time::Instant;

use crate::pathutil::expand_tilde;

use super::{check_scip, write_meta, AdapterError, AdapterMeta};
use crate::config::Config;

pub(crate) fn resolve_source_path(repo: &Path, cfg: &Config) -> PathBuf {
    if cfg.adapter.path.is_empty() {
        repo.join("index.scip")
    } else {
        let p = expand_tilde(&cfg.adapter.path);
        if p.is_absolute() {
            p
        } else {
            repo.join(p)
        }
    }
}

pub fn build(repo: &Path, out_dir: &Path, cfg: &Config) -> Result<AdapterMeta, AdapterError> {
    let t0 = Instant::now();
    let src = resolve_source_path(repo, cfg);
    if !src.is_file() {
        return Err(AdapterError::usage(format!(
            "prebuilt 找不到索引：{}（配 adapter.path 或放 index.scip）",
            src.display()
        )));
    }
    fs::create_dir_all(out_dir)
        .map_err(|e| AdapterError::usage(format!("创建输出目录失败：{e}")))?;
    let dst = out_dir.join("index.scip");
    if src.canonicalize().ok() != dst.canonicalize().ok() {
        fs::copy(&src, &dst).map_err(|e| AdapterError::usage(format!("拷贝索引失败：{e}")))?;
    }
    check_scip(&dst)?;
    let meta = AdapterMeta {
        adapter: "prebuilt".to_string(),
        adapter_version: "prebuilt".to_string(),
        scip_files: Vec::new(),
        adapters: Vec::new(),
        elapsed_sec: (t0.elapsed().as_secs_f64() * 10.0).round() / 10.0,
    };
    write_meta(out_dir, &meta)?;
    Ok(meta)
}
