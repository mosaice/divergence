//! 工作目录布局（`.divergence/` 路径的唯一拼装处）。

use std::fmt;
use std::path::{Path, PathBuf};

use crate::pathutil::{expand_tilde, is_within_root, realpath_like};

pub const WORKDIR_NAME: &str = ".divergence";

#[derive(Debug, Clone)]
pub struct LayoutError(pub String);

impl fmt::Display for LayoutError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}", self.0)
    }
}

impl std::error::Error for LayoutError {}

pub fn safe_segment<'a>(val: &'a str, kind: &str) -> Result<&'a str, LayoutError> {
    if val.is_empty()
        || val == "."
        || val == ".."
        || val.contains('/')
        || val.contains('\\')
        || val.contains('\0')
    {
        return Err(LayoutError(format!("非法的 {kind} 路径段：{val:?}")));
    }
    Ok(val)
}

/// 解析可选的 `feedback.jsonl` 路径：
/// - CLI 显式传入：允许绝对路径或相对当前目录，仅禁止 NUL 字节；
/// - 配置 `ledger.feedback_path`：必须是仓库内相对路径，禁止绝对路径、`~` 或符号链接逃逸。
pub fn resolve_feedback_path(
    repo: &Path,
    cfg_path: &str,
    cli_path: Option<&str>,
) -> Result<Option<PathBuf>, LayoutError> {
    if let Some(cp) = cli_path.filter(|s| !s.is_empty()) {
        if cp.contains('\0') {
            return Err(LayoutError(format!("非法的 --feedback 路径：{cp:?}")));
        }
        return Ok(Some(expand_tilde(cp)));
    }
    if cfg_path.is_empty() {
        return Ok(None);
    }
    if cfg_path.contains('\0') {
        return Err(LayoutError(format!(
            "非法的 ledger.feedback_path：{cfg_path:?}"
        )));
    }
    let expanded = expand_tilde(cfg_path);
    if Path::new(cfg_path).is_absolute() || expanded != Path::new(cfg_path) {
        return Err(LayoutError(format!(
            "ledger.feedback_path 必须是仓库内相对路径：{cfg_path:?}"
        )));
    }
    let root = realpath_like(repo)
        .map_err(|e| LayoutError(format!("无法解析仓库根路径 {}：{e}", repo.display())))?;
    let candidate = root.join(cfg_path);
    let resolved = realpath_like(&candidate)
        .map_err(|e| LayoutError(format!("无法解析 feedback 路径 {cfg_path}：{e}")))?;
    if !is_within_root(&root, &resolved) || resolved == root {
        return Err(LayoutError(format!(
            "ledger.feedback_path 不能逃逸出仓库：{cfg_path:?}"
        )));
    }
    Ok(Some(resolved))
}

#[derive(Debug, Clone)]
pub struct Layout {
    pub root: PathBuf,
    pub base: PathBuf,
    pub work: PathBuf,
    pub index_dir: PathBuf,
    pub layers_dir: PathBuf,
    pub candidates_dir: PathBuf,
    pub bundles_dir: PathBuf,
    pub judge_dir: PathBuf,
    pub snapshots_dir: PathBuf,
    pub eval_dir: PathBuf,
    pub index_json: PathBuf,
    feedback_override: Option<PathBuf>,
}

impl Layout {
    pub fn new(root: &Path, feedback_override: Option<PathBuf>) -> Self {
        let base = root.join(WORKDIR_NAME);
        let work = base.join("work");
        Self {
            root: root.to_path_buf(),
            index_dir: work.join("10-index"),
            layers_dir: work.join("20-layers"),
            candidates_dir: work.join("30-candidates"),
            bundles_dir: work.join("40-bundles"),
            judge_dir: work.join("50-judge"),
            snapshots_dir: base.join("snapshots"),
            eval_dir: base.join("eval"),
            index_json: base.join("index.json"),
            work,
            base,
            feedback_override,
        }
    }

    pub fn scip_bin(&self) -> PathBuf {
        self.index_dir.join("index.scip")
    }

    pub fn index_meta(&self) -> PathBuf {
        self.index_dir.join("meta.json")
    }

    pub fn candidates_jsonl(&self) -> PathBuf {
        self.candidates_dir.join("candidates.jsonl")
    }

    pub fn candidates_tsv(&self) -> PathBuf {
        self.candidates_dir.join("candidates.tsv")
    }

    pub fn bundles_json(&self) -> PathBuf {
        self.bundles_dir.join("bundles.json")
    }

    pub fn eval_labels_jsonl(&self) -> PathBuf {
        self.eval_dir.join("labels.jsonl")
    }

    pub fn judged_jsonl(&self) -> PathBuf {
        self.judge_dir.join("judged.jsonl")
    }

    pub fn feedback_jsonl(&self) -> PathBuf {
        self.feedback_override
            .clone()
            .unwrap_or_else(|| self.judge_dir.join("feedback.jsonl"))
    }

    pub fn states_json(&self) -> PathBuf {
        self.judge_dir.join("states.json")
    }

    pub fn review_jsonl(&self) -> PathBuf {
        self.judge_dir.join("review.jsonl")
    }

    pub fn work_meta(&self) -> PathBuf {
        self.work.join("meta.json")
    }

    pub fn review_md(&self) -> PathBuf {
        self.work.join("REVIEW.md")
    }

    pub fn bundle_path(&self, key: &str) -> Result<PathBuf, LayoutError> {
        Ok(self
            .bundles_dir
            .join(format!("{}.md", safe_segment(key, "key")?)))
    }

    pub fn verdict_path(&self, key: &str) -> Result<PathBuf, LayoutError> {
        Ok(self
            .judge_dir
            .join(format!("{}.json", safe_segment(key, "key")?)))
    }

    pub fn layer_dir(&self, name: &str) -> Result<PathBuf, LayoutError> {
        Ok(self.layers_dir.join(safe_segment(name, "layer")?))
    }

    pub fn snapshot_dir(&self, name: &str) -> Result<PathBuf, LayoutError> {
        Ok(self.snapshots_dir.join(safe_segment(name, "snapshot")?))
    }
}
