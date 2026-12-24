//! `scip-python` 适配器：直接调用 `scip-python index` 产出二进制 `index.scip`。

use std::ffi::OsString;
use std::fs;
use std::path::Path;
use std::time::Instant;

use crate::config::Config;

use super::{
    abs_path, check_scip, find_tool, run_tool, tool_version, write_meta, AdapterError, AdapterMeta,
};

const INDEXER: &str = "scip-python";
const REL: &str = "node/node_modules/.bin/scip-python";

pub fn build(repo: &Path, out_dir: &Path, cfg: &Config) -> Result<AdapterMeta, AdapterError> {
    let bin = find_tool(cfg, INDEXER, REL).ok_or_else(|| {
        AdapterError::missing("缺工具：scip-python（pnpm add -g @sourcegraph/scip-python）")
    })?;
    let t0 = Instant::now();
    fs::create_dir_all(out_dir)
        .map_err(|e| AdapterError::usage(format!("创建输出目录失败：{e}")))?;
    let abs_out = abs_path(out_dir)?;
    let abs_repo = abs_path(repo)?;
    let out_scip = abs_out.join("index.scip");
    let project_name = abs_repo
        .file_name()
        .and_then(|s| s.to_str())
        .filter(|s| !s.is_empty())
        .unwrap_or("project");
    let args: Vec<OsString> = vec![
        "index".into(),
        "--output".into(),
        out_scip.as_os_str().to_os_string(),
        format!("--project-name={project_name}").into(),
        "--project-version=0.0.0".into(),
    ];
    run_tool(&bin, &args, &abs_repo, cfg, true)?;
    check_scip(&out_scip)?;
    let meta = AdapterMeta {
        adapter: "scip-python".to_string(),
        adapter_version: format!("{INDEXER}={}", tool_version(&bin, cfg)),
        scip_files: Vec::new(),
        adapters: Vec::new(),
        elapsed_sec: (t0.elapsed().as_secs_f64() * 10.0).round() / 10.0,
    };
    write_meta(out_dir, &meta)?;
    Ok(meta)
}
