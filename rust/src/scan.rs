//! 扫描编排：`adapters`（或现成 `.scip`）-> `Dataset` -> 选中 layers -> `overlap@7` -> `candidates.jsonl/tsv` -> `<key>.md`。

use std::collections::BTreeSet;
use std::fmt;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::Instant;

use serde::Serialize;
use serde_json::json;

use crate::adapters;
use crate::algo::{ast_shape, fieldset, overlap, samename, Candidate, Group, LayerDiagnostics};
use crate::ast_engine::AstCache;
use crate::bundle::{atomic_write_text, write_bundles, BundleParams};
use crate::config::Config;
use crate::dataset::Dataset;
use crate::indexfile::resolve_scip_paths;
use crate::layout::Layout;
use crate::protocol;
use crate::settings;
use crate::store;
use crate::timefmt;
use crate::typedecl::TypeIndex;

#[derive(Debug)]
pub struct ScanError {
    pub message: String,
    pub missing_tool: bool,
}

impl ScanError {
    pub fn usage(msg: impl Into<String>) -> Self {
        Self {
            message: msg.into(),
            missing_tool: false,
        }
    }
}

impl From<adapters::AdapterError> for ScanError {
    fn from(err: adapters::AdapterError) -> Self {
        Self {
            message: err.message,
            missing_tool: err.missing_tool,
        }
    }
}

impl fmt::Display for ScanError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}", self.message)
    }
}

impl std::error::Error for ScanError {}

#[derive(Debug, Clone)]
pub struct ScanOptions {
    pub repo: PathBuf,
    pub index: Option<PathBuf>,
    pub adapter: Option<String>,
    pub skip_index: bool,
    pub out_dir: Option<PathBuf>,
    pub layers: Vec<String>,
    pub bundle: BundleParams,
    pub bundle_cli: settings::BundleCliOverrides,
}

#[derive(Debug, Serialize)]
pub struct ScanTimings {
    pub index_ms: u64,
    pub dataset_ms: u64,
    pub layers_ms: u64,
    pub merge_ms: u64,
    pub bundles_ms: u64,
    pub total_ms: u64,
}

#[derive(Debug, Serialize)]
pub struct ScanSummary {
    pub adapter: String,
    pub index_files: usize,
    pub docs: usize,
    pub units: usize,
    pub candidates: usize,
    pub bundles: usize,
    pub layers: Vec<LayerDiagnostics>,
    pub timings: ScanTimings,
    pub candidates_path: String,
    pub bundles_dir: String,
}

fn resolve_input_indexes(
    cfg: &Config,
    opts: &ScanOptions,
    index_dir: &Path,
) -> Result<(Vec<PathBuf>, String, String), ScanError> {
    if let Some(index) = &opts.index {
        if index.is_dir() {
            let paths = resolve_scip_paths(index).map_err(|e| ScanError::usage(e.to_string()))?;
            if paths.is_empty() {
                return Err(ScanError::usage(format!(
                    "索引目录里找不到 index.scip 或 meta.json[scip_files]：{}",
                    index.display()
                )));
            }
            return Ok((paths, "prebuilt".to_string(), "prebuilt".to_string()));
        }
        if !index.is_file() {
            return Err(ScanError::usage(format!("索引不存在：{}", index.display())));
        }
        return Ok((
            vec![index.clone()],
            "prebuilt".to_string(),
            "prebuilt".to_string(),
        ));
    }
    if opts.skip_index {
        let paths = resolve_scip_paths(index_dir).map_err(|e| ScanError::usage(e.to_string()))?;
        if paths.is_empty() {
            return Err(ScanError::usage(format!(
                "--skip-index 但找不到已有索引：{}",
                index_dir.display()
            )));
        }
        let meta = store::read_json_value(&index_dir.join("meta.json")).ok();
        let adapter = meta
            .as_ref()
            .and_then(|m| m.get("adapter"))
            .and_then(serde_json::Value::as_str)
            .unwrap_or("skip-index")
            .to_string();
        let adapter_ver = meta
            .as_ref()
            .and_then(|m| m.get("adapter_version"))
            .and_then(serde_json::Value::as_str)
            .unwrap_or("")
            .to_string();
        return Ok((paths, adapter, adapter_ver));
    }
    let names = adapters::resolve_names(&opts.repo, cfg, opts.adapter.as_deref())?;
    let (meta, paths) = adapters::build_all(&opts.repo, index_dir, &names, cfg)?;
    Ok((paths, meta.adapter, meta.adapter_version))
}

fn write_candidates(candidates_dir: &Path, candidates: &[Candidate]) -> Result<PathBuf, ScanError> {
    let mut jsonl = String::new();
    let mut tsv = String::from("cid\tkey\tlayers\tscore\tsize\tevidence\tmembers\n");
    for c in candidates {
        let line = serde_json::to_string(c)
            .map_err(|e| ScanError::usage(format!("序列化候选失败：{e}")))?;
        jsonl.push_str(&line);
        jsonl.push('\n');
        let layers_ver = c
            .sources
            .iter()
            .map(|s| format!("{}@{}", s.name, s.version))
            .collect::<Vec<_>>()
            .join(",");
        tsv.push_str(&format!(
            "{}\t{}\t{}\t{:.4}\t{}\t{}\t{}\n",
            c.cid,
            c.key,
            layers_ver,
            c.score,
            c.size,
            c.evidence.replace(['\t', '\n'], " "),
            c.members.join(";"),
        ));
    }
    let candidates_path = candidates_dir.join("candidates.jsonl");
    atomic_write_text(&candidates_path, &jsonl)
        .map_err(|e| ScanError::usage(format!("写 candidates.jsonl 失败：{e}")))?;
    atomic_write_text(&candidates_dir.join("candidates.tsv"), &tsv)
        .map_err(|e| ScanError::usage(format!("写 candidates.tsv 失败：{e}")))?;
    Ok(candidates_path)
}

fn write_layer_diagnostics(
    layers_dir: &Path,
    layer_diags: &[LayerDiagnostics],
    merge_count: usize,
) -> Result<(), ScanError> {
    let mut keep_names = BTreeSet::new();
    for d in layer_diags {
        let dir_name = format!("{}@{}", d.name, d.version);
        keep_names.insert(dir_name.clone());
        let txt = serde_json::to_string_pretty(d)
            .map_err(|e| ScanError::usage(format!("序列化诊断失败：{e}")))?;
        atomic_write_text(
            &layers_dir.join(dir_name).join("diagnostics.json"),
            &(txt + "\n"),
        )
        .map_err(|e| ScanError::usage(format!("写诊断失败：{e}")))?;
    }
    let merge_dir = "merge-overlap@7".to_string();
    keep_names.insert(merge_dir.clone());
    let merge_diag = serde_json::to_string_pretty(&json!({
        "name": "overlap",
        "version": 7,
        "candidates": merge_count,
    }))
    .map_err(|e| ScanError::usage(format!("序列化 merge 诊断失败：{e}")))?;
    atomic_write_text(
        &layers_dir.join(merge_dir).join("diagnostics.json"),
        &(merge_diag + "\n"),
    )
    .map_err(|e| ScanError::usage(format!("写 merge 诊断失败：{e}")))?;
    if let Ok(entries) = fs::read_dir(layers_dir) {
        for entry in entries.flatten() {
            let name = entry.file_name().to_string_lossy().to_string();
            if !keep_names.contains(&name) {
                let p = entry.path();
                if p.is_dir() && !p.is_symlink() {
                    let _ = fs::remove_dir_all(p);
                } else {
                    let _ = fs::remove_file(p);
                }
            }
        }
    }
    Ok(())
}

#[allow(clippy::too_many_arguments)]
fn write_work_meta(
    work_dir: &Path,
    repo: &Path,
    adapter_label: &str,
    adapter_version: &str,
    resolved: &settings::ResolvedSettings,
    candidates_len: usize,
    bundles_len: usize,
    timings: &ScanTimings,
) -> Result<(), ScanError> {
    let git_info = store::commit_info(repo, "HEAD").unwrap_or_default();
    let spec = protocol::spec();
    let work_meta = json!({
        "versions": {
            "candidates": spec.versions.candidates,
            "bundle": spec.versions.bundle,
            "judge": spec.versions.judge,
            "snapshot": spec.versions.snapshot,
        },
        "repo": repo.display().to_string(),
        "commit": git_info.sha,
        "branch": git_info.branch,
        "adapter": adapter_label,
        "adapter_version": adapter_version,
        "ast_backends": {
            "python": "tree-sitter",
            "typescript": "tree-sitter",
            "javascript": "tree-sitter",
            "rust": "tree-sitter",
        },
        "algorithms": resolved.algorithms,
        "fingerprint": resolved.fingerprint,
        "bundle": resolved.bundle,
        "index": resolved.index,
        "counts": {
            "candidates": candidates_len,
            "bundles": bundles_len,
        },
        "timings": timings,
        "finished_at": timefmt::now_iso_utc(),
    });
    let meta_txt = serde_json::to_string_pretty(&work_meta)
        .map_err(|e| ScanError::usage(format!("序列化 work/meta.json 失败：{e}")))?;
    atomic_write_text(&work_dir.join("meta.json"), &(meta_txt + "\n"))
        .map_err(|e| ScanError::usage(format!("写 work/meta.json 失败：{e}")))
}

fn param_usize(
    p: &std::collections::BTreeMap<String, serde_json::Value>,
    key: &str,
    def: usize,
) -> usize {
    p.get(key)
        .and_then(serde_json::Value::as_u64)
        .and_then(|n| usize::try_from(n).ok())
        .unwrap_or(def)
}

fn param_f64(
    p: &std::collections::BTreeMap<String, serde_json::Value>,
    key: &str,
    def: f64,
) -> f64 {
    p.get(key)
        .and_then(serde_json::Value::as_f64)
        .unwrap_or(def)
}

fn param_bool(
    p: &std::collections::BTreeMap<String, serde_json::Value>,
    key: &str,
    def: bool,
) -> bool {
    p.get(key)
        .and_then(serde_json::Value::as_bool)
        .unwrap_or(def)
}

fn build_fieldset_params(
    p: &std::collections::BTreeMap<String, serde_json::Value>,
) -> fieldset::FieldsetParams {
    let d = fieldset::FieldsetParams::default();
    fieldset::FieldsetParams {
        min_shared: param_usize(p, "min_shared", d.min_shared),
        max_df: param_f64(p, "max_df", d.max_df),
        max_df_abs: param_usize(p, "max_df_abs", d.max_df_abs),
        df_floor: param_usize(p, "df_floor", d.df_floor),
        top: param_usize(p, "top", d.top),
        max_group: param_usize(p, "max_group", d.max_group),
        ast_gate: param_bool(p, "ast_gate", d.ast_gate),
    }
}

fn build_ast_shape_params(
    p: &std::collections::BTreeMap<String, serde_json::Value>,
) -> ast_shape::AstShapeParams {
    let d = ast_shape::AstShapeParams::default();
    ast_shape::AstShapeParams {
        min_shingles: param_usize(p, "min_shingles", d.min_shingles),
        min_sim: param_f64(p, "min_sim", d.min_sim),
        max_df: param_f64(p, "max_df", d.max_df),
        max_df_abs: param_usize(p, "max_df_abs", d.max_df_abs),
        df_floor: param_usize(p, "df_floor", d.df_floor),
        top: param_usize(p, "top", d.top),
        max_group: param_usize(p, "max_group", d.max_group),
    }
}

fn build_overlap_params(
    p: &std::collections::BTreeMap<String, serde_json::Value>,
) -> overlap::OverlapParams {
    let d = overlap::OverlapParams::default();
    overlap::OverlapParams {
        cross_layer_overlap_min: param_f64(p, "cross_layer_overlap_min", d.cross_layer_overlap_min),
        max_members: param_usize(p, "max_members", d.max_members),
    }
}

fn run_layers(
    data: &Dataset,
    resolved: &settings::ResolvedSettings,
    ast_cache: &AstCache,
) -> Result<(Vec<Group>, Vec<LayerDiagnostics>), ScanError> {
    let mut all_groups: Vec<Group> = Vec::new();
    let mut layer_diags: Vec<LayerDiagnostics> = Vec::new();
    for rec in &resolved.algorithms.layers {
        match rec.name.as_str() {
            "samename" => {
                let min_files = param_usize(&rec.params, "min_files", 2);
                let (groups, diag) = samename::run(data, min_files);
                all_groups.extend(groups);
                layer_diags.push(diag);
            }
            "fieldset" => {
                let params = build_fieldset_params(&rec.params);
                let (groups, diag) = fieldset::run(data, &params, ast_cache);
                all_groups.extend(groups);
                layer_diags.push(diag);
            }
            "ast_shape" => {
                let params = build_ast_shape_params(&rec.params);
                let (groups, diag) = ast_shape::run(data, &params, ast_cache);
                all_groups.extend(groups);
                layer_diags.push(diag);
            }
            other => {
                return Err(ScanError::usage(format!(
                    "未知算法层：{other}（可用：samename, fieldset, ast_shape）"
                )));
            }
        }
    }
    Ok((all_groups, layer_diags))
}

pub fn run_scan(cfg: &Config, opts: &ScanOptions) -> Result<ScanSummary, ScanError> {
    let t_total = Instant::now();
    let eff_bundle = settings::resolve_bundle_params_with_cli(cfg, &opts.bundle, &opts.bundle_cli)
        .map_err(|e| ScanError::usage(e.to_string()))?;
    let resolved = settings::resolve_settings(cfg, Some(&opts.layers), None, &eff_bundle)
        .map_err(|e| ScanError::usage(e.to_string()))?;

    let (work_dir, index_dir, layers_dir, candidates_dir, bundles_dir) =
        if let Some(out) = &opts.out_dir {
            (
                out.clone(),
                out.join("10-index"),
                out.join("20-layers"),
                out.join("30-candidates"),
                out.join("40-bundles"),
            )
        } else {
            let layout = Layout::new(&opts.repo, None);
            (
                layout.work,
                layout.index_dir,
                layout.layers_dir,
                layout.candidates_dir,
                layout.bundles_dir,
            )
        };

    let t_idx = Instant::now();
    let (index_paths, adapter_label, adapter_version) =
        resolve_input_indexes(cfg, opts, &index_dir)?;
    let index_ms = t_idx.elapsed().as_millis() as u64;

    let t_ds = Instant::now();
    let data = Dataset::build(&index_paths, &opts.repo, cfg)
        .map_err(|e| ScanError::usage(e.to_string()))?;
    let dataset_ms = t_ds.elapsed().as_millis() as u64;

    let ast_cache = AstCache::new();
    let t_layers = Instant::now();
    let (all_groups, layer_diags) = run_layers(&data, &resolved, &ast_cache)?;
    let layers_ms = t_layers.elapsed().as_millis() as u64;

    let t_merge = Instant::now();
    let merge_params = build_overlap_params(&resolved.algorithms.merge.params);
    let candidates = overlap::run(all_groups, &merge_params);
    let merge_ms = t_merge.elapsed().as_millis() as u64;
    write_layer_diagnostics(&layers_dir, &layer_diags, candidates.len())?;
    let candidates_path = write_candidates(&candidates_dir, &candidates)?;

    let t_bundles = Instant::now();
    let type_index = if eff_bundle.types && !candidates.is_empty() {
        Some(TypeIndex::build(
            &index_paths,
            cfg,
            &candidates,
            &data.sources,
        ))
    } else {
        None
    };
    let hashes = write_bundles(
        &bundles_dir,
        &candidates,
        &eff_bundle,
        &data.sources,
        type_index.as_ref(),
    )
    .map_err(|e| ScanError::usage(format!("写材料包失败：{e}")))?;
    let bundles_ms = t_bundles.elapsed().as_millis() as u64;
    let total_ms = t_total.elapsed().as_millis() as u64;

    let timings = ScanTimings {
        index_ms,
        dataset_ms,
        layers_ms,
        merge_ms,
        bundles_ms,
        total_ms,
    };
    write_work_meta(
        &work_dir,
        &opts.repo,
        &adapter_label,
        &adapter_version,
        &resolved,
        candidates.len(),
        hashes.len(),
        &timings,
    )?;

    Ok(ScanSummary {
        adapter: adapter_label,
        index_files: index_paths.len(),
        docs: data.ndocs,
        units: data.units.len(),
        candidates: candidates.len(),
        bundles: hashes.len(),
        layers: layer_diags,
        timings,
        candidates_path: candidates_path.display().to_string(),
        bundles_dir: bundles_dir.display().to_string(),
    })
}
