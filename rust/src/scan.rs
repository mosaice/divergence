//! 扫描编排：`index` -> `Dataset` -> 选中 layers -> `overlap@7` -> `candidates.jsonl/tsv` -> `<key>.md` 材料包。

use std::fmt;
use std::path::{Path, PathBuf};
use std::time::Instant;

use serde::Serialize;

use crate::algo::{ast_shape, fieldset, overlap, samename, Candidate, Group, LayerDiagnostics};
use crate::ast_engine::AstCache;
use crate::bundle::{atomic_write_text, write_bundles, BundleParams};
use crate::config::Config;
use crate::dataset::Dataset;
use crate::indexfile::resolve_scip_paths;
use crate::layout::Layout;
use crate::typedecl::TypeIndex;

#[derive(Debug)]
pub struct ScanError(pub String);

impl fmt::Display for ScanError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}", self.0)
    }
}

impl std::error::Error for ScanError {}

#[derive(Debug, Clone)]
pub struct ScanOptions {
    pub repo: PathBuf,
    pub index: PathBuf,
    pub out_dir: Option<PathBuf>,
    pub layers: Vec<String>,
    pub bundle: BundleParams,
}

#[derive(Debug, Serialize)]
pub struct ScanTimings {
    pub dataset_ms: u64,
    pub layers_ms: u64,
    pub merge_ms: u64,
    pub bundles_ms: u64,
    pub total_ms: u64,
}

#[derive(Debug, Serialize)]
pub struct ScanSummary {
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

fn resolve_input_indexes(index: &Path) -> Result<Vec<PathBuf>, ScanError> {
    if index.is_dir() {
        let paths = resolve_scip_paths(index).map_err(|e| ScanError(e.to_string()))?;
        if paths.is_empty() {
            return Err(ScanError(format!(
                "索引目录里找不到 index.scip / scip.json / meta.json[scip_files]：{}",
                index.display()
            )));
        }
        return Ok(paths);
    }
    if !index.is_file() {
        return Err(ScanError(format!("索引不存在：{}", index.display())));
    }
    Ok(vec![index.to_path_buf()])
}

pub fn run_scan(cfg: &Config, opts: &ScanOptions) -> Result<ScanSummary, ScanError> {
    let t_total = Instant::now();
    let index_paths = resolve_input_indexes(&opts.index)?;

    let t_ds = Instant::now();
    let data =
        Dataset::build(&index_paths, &opts.repo, cfg).map_err(|e| ScanError(e.to_string()))?;
    let dataset_ms = t_ds.elapsed().as_millis() as u64;

    let ast_cache = AstCache::new();
    let t_layers = Instant::now();
    let mut all_groups: Vec<Group> = Vec::new();
    let mut layer_diags: Vec<LayerDiagnostics> = Vec::new();

    for name in &opts.layers {
        match name.as_str() {
            "samename" => {
                let (groups, diag) = samename::run(&data, 2);
                all_groups.extend(groups);
                layer_diags.push(diag);
            }
            "fieldset" => {
                let (groups, diag) =
                    fieldset::run(&data, &fieldset::FieldsetParams::default(), &ast_cache);
                all_groups.extend(groups);
                layer_diags.push(diag);
            }
            "ast_shape" => {
                let (groups, diag) =
                    ast_shape::run(&data, &ast_shape::AstShapeParams::default(), &ast_cache);
                all_groups.extend(groups);
                layer_diags.push(diag);
            }
            other => {
                return Err(ScanError(format!(
                    "未知算法层：{other}（可用：samename, fieldset, ast_shape）"
                )));
            }
        }
    }
    let layers_ms = t_layers.elapsed().as_millis() as u64;

    let t_merge = Instant::now();
    let candidates: Vec<Candidate> = overlap::run(all_groups, &overlap::OverlapParams::default());
    let merge_ms = t_merge.elapsed().as_millis() as u64;

    let (candidates_dir, bundles_dir) = if let Some(out) = &opts.out_dir {
        (out.join("30-candidates"), out.join("40-bundles"))
    } else {
        let layout = Layout::new(&opts.repo, None);
        (layout.candidates_dir, layout.bundles_dir)
    };

    let mut jsonl = String::new();
    let mut tsv = String::from("cid\tkey\tscore\tsize\tlayers\tevidence\tmembers\n");
    for c in &candidates {
        let line =
            serde_json::to_string(c).map_err(|e| ScanError(format!("序列化候选失败：{e}")))?;
        jsonl.push_str(&line);
        jsonl.push('\n');
        tsv.push_str(&format!(
            "{}\t{}\t{:.4}\t{}\t{}\t{}\t{}\n",
            c.cid,
            c.key,
            c.score,
            c.size,
            c.layers.join(","),
            c.evidence.replace(['\t', '\n'], " "),
            c.members.join("; "),
        ));
    }
    let candidates_path = candidates_dir.join("candidates.jsonl");
    atomic_write_text(&candidates_path, &jsonl)
        .map_err(|e| ScanError(format!("写 candidates.jsonl 失败：{e}")))?;
    atomic_write_text(&candidates_dir.join("candidates.tsv"), &tsv)
        .map_err(|e| ScanError(format!("写 candidates.tsv 失败：{e}")))?;

    let t_bundles = Instant::now();
    let type_index = if opts.bundle.types && !candidates.is_empty() {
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
        &opts.bundle,
        &data.sources,
        type_index.as_ref(),
    )
    .map_err(|e| ScanError(format!("写材料包失败：{e}")))?;
    let bundles_ms = t_bundles.elapsed().as_millis() as u64;
    let total_ms = t_total.elapsed().as_millis() as u64;

    Ok(ScanSummary {
        index_files: index_paths.len(),
        docs: data.ndocs,
        units: data.units.len(),
        candidates: candidates.len(),
        bundles: hashes.len(),
        layers: layer_diags,
        timings: ScanTimings {
            dataset_ms,
            layers_ms,
            merge_ms,
            bundles_ms,
            total_ms,
        },
        candidates_path: candidates_path.display().to_string(),
        bundles_dir: bundles_dir.display().to_string(),
    })
}
