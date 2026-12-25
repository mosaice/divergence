//! 存储与账本：git 查询、人工结论 `feedback.jsonl`、`build_forks`、`collect`、快照与基线加载。

use std::collections::{BTreeMap, BTreeSet};
use std::fmt;
use std::fs::{self, File, OpenOptions};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicU64, Ordering};

use flate2::read::GzDecoder;
use flate2::write::GzEncoder;
use flate2::Compression;
use serde::{Deserialize, Serialize};
use serde_json::{json, Map, Value};

use crate::algo::{Candidate, GroupExtra, LayerSource};
use crate::bundle::atomic_write_text;
use crate::judge;
use crate::layout::Layout;
use crate::protocol;
use crate::timefmt;

const AI_META_KEYS: &[&str] = &["bundle_sha", "key", "cid"];
static GZ_TMP_COUNTER: AtomicU64 = AtomicU64::new(0);

#[derive(Debug, Clone)]
pub struct StoreError(pub String);

impl fmt::Display for StoreError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}", self.0)
    }
}

impl std::error::Error for StoreError {}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct CommitInfo {
    pub sha: String,
    pub short: String,
    pub branch: String,
    pub date: String,
    pub subject: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Fork {
    pub key: String,
    pub cid: String,
    pub layers: Vec<String>,
    #[serde(default)]
    pub sources: Vec<LayerSource>,
    pub score: f64,
    pub size: usize,
    pub evidence: String,
    pub members: Vec<String>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub omitted: Vec<String>,
    #[serde(default)]
    pub extra: GroupExtra,
    pub state: String,
    #[serde(default)]
    pub stale: bool,
    #[serde(default)]
    pub ai: Value,
    #[serde(default)]
    pub human: Value,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub baseline_status: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub baseline_state: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SnapshotEntry {
    pub name: String,
    pub commit: String,
    #[serde(default)]
    pub commit_short: String,
    #[serde(default)]
    pub created_at: String,
    #[serde(default)]
    pub counts: BTreeMap<String, usize>,
    #[serde(default)]
    pub total: usize,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct SnapshotIndex {
    #[serde(default)]
    pub snapshots: Vec<SnapshotEntry>,
}

pub fn git(repo: &Path, args: &[&str]) -> Result<String, StoreError> {
    let out = Command::new("git")
        .arg("-C")
        .arg(repo)
        .args(args)
        .env("LC_ALL", "C")
        .env("LANG", "C")
        .output()
        .map_err(|e| StoreError(format!("调用 git 失败：{e}")))?;
    if !out.status.success() {
        let stderr = String::from_utf8_lossy(&out.stderr);
        let trimmed = stderr.trim();
        if trimmed
            .to_ascii_lowercase()
            .contains("not a git repository")
        {
            return Err(StoreError(
                "not a git repository (required only for snapshot and --changed; use `dv report` or `--files` for non-git workflows)".to_string(),
            ));
        }
        return Err(StoreError(format!(
            "git {} 失败：{trimmed}",
            args.join(" ")
        )));
    }
    Ok(String::from_utf8_lossy(&out.stdout).to_string())
}

pub fn commit_info(repo: &Path, git_ref: &str) -> Result<CommitInfo, StoreError> {
    validate_git_ref(git_ref)?;
    let raw = git(
        repo,
        &["show", "-s", "--format=%H%n%h%n%cs%n%s", git_ref, "--"],
    )?;
    let mut lines = raw.lines();
    let sha = lines.next().unwrap_or("").trim().to_string();
    let short = lines.next().unwrap_or("").trim().to_string();
    let date = lines.next().unwrap_or("").trim().to_string();
    let subject = lines.next().unwrap_or("").trim().to_string();
    let branch = git(repo, &["symbolic-ref", "--short", "-q", "HEAD"])
        .map(|s| s.trim().to_string())
        .unwrap_or_default();
    Ok(CommitInfo {
        sha,
        short,
        branch,
        date,
        subject,
    })
}

fn validate_git_ref(git_ref: &str) -> Result<(), StoreError> {
    if git_ref.is_empty() || git_ref.starts_with('-') || git_ref.contains('\0') {
        return Err(StoreError(format!("非法的 git 引用：{git_ref:?}")));
    }
    Ok(())
}

/// 生成用于 PR 行区间锚定的 `git diff -U0` 文本（`HEAD` 同时覆盖工作区未跟踪新文件）。
pub fn git_diff_u0(repo: &Path, base_ref: &str) -> Result<String, StoreError> {
    validate_git_ref(base_ref)?;
    if base_ref == "HEAD" {
        let mut diff = git(
            repo,
            &[
                "-c",
                "core.quotepath=false",
                "diff",
                "--no-color",
                "--no-ext-diff",
                "-U0",
                "HEAD",
            ],
        )?;
        let untracked = git(
            repo,
            &[
                "-c",
                "core.quotepath=false",
                "ls-files",
                "--others",
                "--exclude-standard",
            ],
        )?;
        for rel in untracked.lines().map(str::trim).filter(|s| !s.is_empty()) {
            if rel.contains(['\n', '\r']) {
                continue;
            }
            let full = repo.join(rel);
            let lines = fs::read_to_string(&full)
                .map_or(1, |t| t.lines().count())
                .max(1);
            diff.push_str(&format!(
                "diff --git a/{rel} b/{rel}\n+++ b/{rel}\n@@ -0,0 +1,{lines} @@\n"
            ));
        }
        return Ok(diff);
    }
    let range = if base_ref.contains("..") {
        base_ref.to_string()
    } else {
        format!("{base_ref}...HEAD")
    };
    git(
        repo,
        &[
            "-c",
            "core.quotepath=false",
            "diff",
            "--no-color",
            "--no-ext-diff",
            "-U0",
            &range,
        ],
    )
}

pub fn read_json_value(path: &Path) -> Result<Value, StoreError> {
    let text = fs::read_to_string(path)
        .map_err(|e| StoreError(format!("读不到 {}：{e}", path.display())))?;
    serde_json::from_str(&text)
        .map_err(|e| StoreError(format!("JSON 解析失败 {}：{e}", path.display())))
}

pub fn read_work_meta(layout: &Layout) -> Result<Value, StoreError> {
    let path = layout.work_meta();
    if !path.is_file() {
        return Err(StoreError(format!(
            "工作目录里没有 meta.json（先跑 dv scan）：{}",
            path.display()
        )));
    }
    read_json_value(&path)
}

pub fn read_candidates(layout: &Layout) -> Result<Vec<Candidate>, StoreError> {
    let path = layout.candidates_jsonl();
    if !path.is_file() {
        return Err(StoreError(format!(
            "找不到候选文件 {}（先跑 dv scan）",
            path.display()
        )));
    }
    let text = fs::read_to_string(&path)
        .map_err(|e| StoreError(format!("读候选文件失败 {}：{e}", path.display())))?;
    let mut out = Vec::new();
    for (idx, line) in text.lines().enumerate() {
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        let cand: Candidate = serde_json::from_str(trimmed)
            .map_err(|e| StoreError(format!("candidates.jsonl 第 {} 行解析失败：{e}", idx + 1)))?;
        out.push(cand);
    }
    Ok(out)
}

pub fn read_bundles_json(layout: &Layout) -> Result<BTreeMap<String, String>, StoreError> {
    let path = layout.bundles_json();
    if !path.is_file() {
        return Ok(BTreeMap::new());
    }
    let text =
        fs::read_to_string(&path).map_err(|e| StoreError(format!("读 bundles.json 失败：{e}")))?;
    serde_json::from_str(&text).map_err(|e| StoreError(format!("解析 bundles.json 失败：{e}")))
}

/// 读取 `feedback.jsonl`（追加式；按稳定 `key` 取最后一条生效）。
pub fn read_feedback(layout: &Layout) -> Result<BTreeMap<String, Value>, StoreError> {
    let path = layout.feedback_jsonl();
    if !path.is_file() {
        return Ok(BTreeMap::new());
    }
    let text = fs::read_to_string(&path)
        .map_err(|e| StoreError(format!("读 feedback.jsonl 失败：{e}")))?;
    let mut map = BTreeMap::new();
    for (idx, line) in text.lines().enumerate() {
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        let val: Value = serde_json::from_str(trimmed)
            .map_err(|e| StoreError(format!("feedback.jsonl 第 {} 行解析失败：{e}", idx + 1)))?;
        if let Some(key) = val.get("key").and_then(Value::as_str) {
            if !key.is_empty() {
                map.insert(key.to_string(), val);
            }
        }
    }
    Ok(map)
}

pub fn append_feedback(layout: &Layout, entry: &Value) -> Result<PathBuf, StoreError> {
    let path = layout.feedback_jsonl();
    if let Some(parent) = path.parent() {
        if !parent.as_os_str().is_empty() {
            fs::create_dir_all(parent)
                .map_err(|e| StoreError(format!("创建 feedback 目录失败：{e}")))?;
        }
    }
    let mut line =
        serde_json::to_string(entry).map_err(|e| StoreError(format!("序列化结论失败：{e}")))?;
    line.push('\n');
    let mut need_leading_nl = false;
    if let Ok(existing) = fs::read(&path) {
        if !existing.is_empty() && !existing.ends_with(b"\n") {
            need_leading_nl = true;
        }
    }
    let mut fh = OpenOptions::new()
        .create(true)
        .append(true)
        .open(&path)
        .map_err(|e| StoreError(format!("写 feedback.jsonl 失败：{e}")))?;
    if need_leading_nl {
        fh.write_all(b"\n")
            .map_err(|e| StoreError(format!("补换行符失败：{e}")))?;
    }
    fh.write_all(line.as_bytes())
        .map_err(|e| StoreError(format!("追加 feedback.jsonl 失败：{e}")))?;
    fh.flush()
        .map_err(|e| StoreError(format!("刷新 feedback.jsonl 失败：{e}")))?;
    Ok(path)
}

/// 判断单条 AI 判决 JSON 是否对当前 `(key, bundle_sha, prompt_sha, versions.judge)` 仍新鲜。
pub fn is_verdict_fresh(raw: &Value, key: &str, expected_sha: &str) -> bool {
    let want_ver = u64::from(protocol::spec().versions.judge);
    raw.get("key").and_then(Value::as_str) == Some(key)
        && raw.get("bundle_sha").and_then(Value::as_str) == Some(expected_sha)
        && raw.get("prompt_sha").and_then(Value::as_str) == Some(judge::prompt_sha())
        && raw
            .get("versions")
            .and_then(|v| v.get("judge"))
            .and_then(Value::as_u64)
            == Some(want_ver)
}

fn fresh_ai(layout: &Layout, key: &str, expected_sha: Option<&str>) -> (Option<Value>, bool) {
    let Ok(vpath) = layout.verdict_path(key) else {
        return (None, false);
    };
    if !vpath.is_file() {
        return (None, false);
    }
    let Ok(raw) = read_json_value(&vpath) else {
        return (None, true);
    };
    if !expected_sha.is_some_and(|sha| is_verdict_fresh(&raw, key, sha)) {
        return (None, true);
    }
    let mut cleaned = Map::new();
    if let Some(obj) = raw.as_object() {
        for (k, v) in obj {
            if !AI_META_KEYS.contains(&k.as_str()) {
                cleaned.insert(k.clone(), v.clone());
            }
        }
    }
    (Some(Value::Object(cleaned)), false)
}

fn effective_human(val: Option<&Value>) -> Option<&Value> {
    let v = val?;
    let verdict = v.get("verdict").and_then(Value::as_str).unwrap_or("");
    if verdict.is_empty() {
        None
    } else {
        Some(v)
    }
}

/// 合成候选 + 新鲜 AI 判断 + 人工结论 → `(forks, stale_count)`（守住 INV-1/INV-3）。
pub fn build_forks(
    layout: &Layout,
    candidates: &[Candidate],
    bundles: &BTreeMap<String, String>,
    feedback: &BTreeMap<String, Value>,
) -> (Vec<Fork>, usize) {
    let mut forks = Vec::with_capacity(candidates.len());
    let mut stale_count = 0usize;
    for c in candidates {
        let (ai_opt, stale) = fresh_ai(layout, &c.key, bundles.get(&c.key).map(String::as_str));
        if stale {
            stale_count += 1;
        }
        let human_opt = effective_human(feedback.get(&c.key));
        let state = judge::state_of(ai_opt.as_ref(), human_opt).to_string();
        forks.push(Fork {
            key: c.key.clone(),
            cid: c.cid.clone(),
            layers: c.layers.clone(),
            sources: c.sources.clone(),
            score: c.score,
            size: c.size,
            evidence: c.evidence.clone(),
            members: c.members.clone(),
            omitted: c.omitted.clone(),
            extra: c.extra.clone(),
            state,
            stale,
            ai: ai_opt.unwrap_or_else(|| json!({})),
            human: human_opt.cloned().unwrap_or_else(|| json!({})),
            baseline_status: None,
            baseline_state: None,
        });
    }
    (forks, stale_count)
}

/// 刷新 `50-judge/{judged.jsonl,review.jsonl,states.json}`。
pub fn collect(layout: &Layout, forks: &[Fork]) -> Result<(), StoreError> {
    let st = &protocol::spec().statuses;
    let mut judged = String::new();
    let mut review = String::new();
    let mut by_cid = BTreeMap::new();
    let mut by_key = BTreeMap::new();
    for f in forks {
        let verdict = f
            .human
            .get("verdict")
            .and_then(Value::as_str)
            .filter(|s| !s.is_empty())
            .or_else(|| f.ai.get("verdict").and_then(Value::as_str))
            .unwrap_or("");
        let consistent = if f
            .human
            .get("verdict")
            .and_then(Value::as_str)
            .is_some_and(|s| !s.is_empty())
        {
            f.human.get("consistent").and_then(Value::as_str)
        } else {
            f.ai.get("consistent").and_then(Value::as_str)
        }
        .unwrap_or("unknown");
        let severity = f
            .human
            .get("severity")
            .and_then(Value::as_str)
            .filter(|s| !s.is_empty())
            .or_else(|| f.ai.get("severity").and_then(Value::as_str))
            .unwrap_or("");
        let title = f.ai.get("title").and_then(Value::as_str).unwrap_or("");
        let row = json!({
            "cid": f.cid,
            "key": f.key,
            "state": f.state,
            "stale": f.stale,
            "verdict": verdict,
            "consistent": consistent,
            "severity": severity,
            "title": title,
        });
        let line = serde_json::to_string(&row)
            .map_err(|e| StoreError(format!("序列化 judged.jsonl 失败：{e}")))?;
        judged.push_str(&line);
        judged.push('\n');
        if f.state == st.action || f.state == st.pending {
            review.push_str(&line);
            review.push('\n');
        }
        by_cid.insert(f.cid.clone(), f.state.clone());
        by_key.insert(f.key.clone(), f.state.clone());
    }
    let counts: BTreeMap<String, usize> =
        protocol::count_states(forks.iter().map(|f| Some(f.state.as_str())))
            .into_iter()
            .map(|(k, v)| (k.to_string(), v))
            .collect();
    let states = json!({
        "counts": counts,
        "by_cid": by_cid,
        "by_key": by_key,
    });
    let states_txt = serde_json::to_string_pretty(&states)
        .map_err(|e| StoreError(format!("序列化 states.json 失败：{e}")))?;
    atomic_write_text(&layout.judged_jsonl(), &judged)
        .map_err(|e| StoreError(format!("写 judged.jsonl 失败：{e}")))?;
    atomic_write_text(&layout.review_jsonl(), &review)
        .map_err(|e| StoreError(format!("写 review.jsonl 失败：{e}")))?;
    atomic_write_text(&layout.states_json(), &(states_txt + "\n"))
        .map_err(|e| StoreError(format!("写 states.json 失败：{e}")))?;
    Ok(())
}

fn atomic_write_gzip(path: &Path, bytes: &[u8]) -> Result<(), StoreError> {
    let parent = match path.parent() {
        Some(p) if !p.as_os_str().is_empty() => p,
        _ => Path::new("."),
    };
    fs::create_dir_all(parent).map_err(|e| StoreError(format!("创建目录失败：{e}")))?;
    let seq = GZ_TMP_COUNTER.fetch_add(1, Ordering::Relaxed);
    let tmp = parent.join(format!(".gz-{}-{seq}.tmp", std::process::id()));
    let write_res = (|| -> Result<(), std::io::Error> {
        let fh = File::create(&tmp)?;
        let mut enc = GzEncoder::new(fh, Compression::default());
        enc.write_all(bytes)?;
        let mut inner = enc.finish()?;
        inner.flush()?;
        Ok(())
    })();
    if let Err(e) = write_res {
        let _ = fs::remove_file(&tmp);
        return Err(StoreError(format!("写 {} 失败：{e}", path.display())));
    }
    fs::rename(&tmp, path).map_err(|e| {
        let _ = fs::remove_file(&tmp);
        StoreError(format!("重命名 {} 失败：{e}", path.display()))
    })
}

fn read_snapshot_index(layout: &Layout) -> Result<SnapshotIndex, StoreError> {
    if !layout.index_json.is_file() {
        return Ok(SnapshotIndex::default());
    }
    let text = fs::read_to_string(&layout.index_json)
        .map_err(|e| StoreError(format!("读 index.json 失败：{e}")))?;
    serde_json::from_str(&text).map_err(|e| StoreError(format!("解析 index.json 失败：{e}")))
}

fn judge_audit_block(forks: &[Fork]) -> Value {
    let mut models = BTreeSet::new();
    let mut prompt_shas = BTreeSet::new();
    let mut judged = 0usize;
    for f in forks {
        if let Some(obj) = f.ai.as_object() {
            if !obj.is_empty() {
                judged += 1;
                if let Some(m) = obj.get("model").and_then(Value::as_str) {
                    models.insert(m.to_string());
                }
                if let Some(ps) = obj.get("prompt_sha").and_then(Value::as_str) {
                    prompt_shas.insert(ps.to_string());
                }
            }
        }
    }
    json!({
        "prompt_sha": judge::prompt_sha(),
        "models": models.into_iter().collect::<Vec<_>>(),
        "prompt_shas": prompt_shas.into_iter().collect::<Vec<_>>(),
        "judged": judged,
    })
}

/// 存档快照（INV-4：绑定 HEAD，不一致时拒绝，除非 `force` 为 true）。
fn update_snapshot_index(layout: &Layout, entry: SnapshotEntry) -> Result<(), StoreError> {
    let mut idx = read_snapshot_index(layout)?;
    if let Some(pos) = idx.snapshots.iter().position(|e| e.name == entry.name) {
        idx.snapshots[pos] = entry;
    } else {
        idx.snapshots.push(entry);
    }
    let idx_txt = serde_json::to_string_pretty(&idx)
        .map_err(|e| StoreError(format!("序列化 index.json 失败：{e}")))?;
    atomic_write_text(&layout.index_json, &(idx_txt + "\n"))
        .map_err(|e| StoreError(format!("写 index.json 失败：{e}")))
}

pub fn save_snapshot(repo: &Path, layout: &Layout, force: bool) -> Result<Value, StoreError> {
    let wmeta = read_work_meta(layout)?;
    let head = commit_info(repo, "HEAD")?;
    let scanned_commit = wmeta
        .get("commit")
        .and_then(Value::as_str)
        .unwrap_or("")
        .to_string();
    let head_mismatch = scanned_commit != head.sha;
    if head_mismatch && !force {
        let shown = if scanned_commit.is_empty() {
            "<无>".to_string()
        } else {
            scanned_commit.chars().take(10).collect::<String>()
        };
        return Err(StoreError(format!(
            "当前 HEAD（{}）与扫描提交（{shown}）不一致；先重跑 dv scan，或加 --force 强制存档",
            head.short,
        )));
    }
    let candidates = read_candidates(layout)?;
    let bundles = read_bundles_json(layout)?;
    let feedback = read_feedback(layout)?;
    let (forks, stale_count) = build_forks(layout, &candidates, &bundles, &feedback);
    collect(layout, &forks)?;

    let sha10: String = head.sha.chars().take(10).collect();
    let ymd = if head.date.len() == 10 {
        head.date.replace('-', "")
    } else {
        timefmt::today_ymd_utc()
    };
    let name = format!("{ymd}-{sha10}");
    let snap_dir = layout
        .snapshot_dir(&name)
        .map_err(|e| StoreError(e.to_string()))?;
    fs::create_dir_all(&snap_dir).map_err(|e| StoreError(format!("创建快照目录失败：{e}")))?;

    let forks_json = serde_json::to_vec(&forks)
        .map_err(|e| StoreError(format!("序列化 forks.json.gz 失败：{e}")))?;
    let gz_path = snap_dir.join("forks.json.gz");
    let meta_path = snap_dir.join("meta.json");
    let gz_existed = gz_path.is_file();
    let meta_existed = meta_path.is_file();
    let rollback_new = || {
        if !meta_existed {
            let _ = fs::remove_file(&meta_path);
        }
        if !gz_existed {
            let _ = fs::remove_file(&gz_path);
        }
    };
    atomic_write_gzip(&gz_path, &forks_json)?;

    let counts: BTreeMap<String, usize> =
        protocol::count_states(forks.iter().map(|f| Some(f.state.as_str())))
            .into_iter()
            .map(|(k, v)| (k.to_string(), v))
            .collect();
    let created_at = timefmt::now_iso_utc();
    let spec = protocol::spec();
    let meta = json!({
        "versions": {
            "candidates": spec.versions.candidates,
            "bundle": spec.versions.bundle,
            "judge": spec.versions.judge,
            "snapshot": spec.versions.snapshot,
        },
        "name": name,
        "commit": head.sha,
        "commit_short": sha10,
        "branch": head.branch,
        "commit_date": head.date,
        "commit_subject": head.subject,
        "scanned_commit": scanned_commit,
        "forced": head_mismatch && force,
        "adapter": wmeta.get("adapter").cloned().unwrap_or(json!("")),
        "adapter_version": wmeta.get("adapter_version").cloned().unwrap_or(json!("")),
        "ast_backends": wmeta.get("ast_backends").cloned().unwrap_or(json!({})),
        "algorithms": wmeta.get("algorithms").cloned().unwrap_or(json!({})),
        "fingerprint": wmeta.get("fingerprint").cloned().unwrap_or(json!("")),
        "bundle": wmeta.get("bundle").cloned().unwrap_or(json!({})),
        "index": wmeta.get("index").cloned().unwrap_or(json!({})),
        "counts": counts,
        "total": forks.len(),
        "stale": stale_count,
        "created_at": created_at,
        "judge": judge_audit_block(&forks),
    });
    let meta_txt = match serde_json::to_string_pretty(&meta) {
        Ok(t) => t,
        Err(e) => {
            rollback_new();
            return Err(StoreError(format!("序列化快照 meta.json 失败：{e}")));
        }
    };
    if let Err(e) = atomic_write_text(&meta_path, &(meta_txt + "\n")) {
        rollback_new();
        return Err(StoreError(format!("写快照 meta.json 失败：{e}")));
    }

    let entry = SnapshotEntry {
        name,
        commit: head.sha,
        commit_short: sha10,
        created_at,
        counts,
        total: forks.len(),
    };
    if let Err(e) = update_snapshot_index(layout, entry) {
        rollback_new();
        return Err(e);
    }
    Ok(meta)
}

/// 只读：列出快照（按存档顺序）。
pub fn list_snapshots(layout: &Layout) -> Result<Vec<SnapshotEntry>, StoreError> {
    Ok(read_snapshot_index(layout)?.snapshots)
}

/// 只读：按完整名称或提交前缀解析快照名。
pub fn resolve_snapshot(layout: &Layout, query: &str) -> Result<String, StoreError> {
    let entries = list_snapshots(layout)?;
    if entries.is_empty() {
        return Err(StoreError("还没有任何快照（先跑 dv snapshot）".into()));
    }
    if query.is_empty() {
        return Ok(entries[entries.len() - 1].name.clone());
    }
    if let Some(exact) = entries.iter().find(|e| e.name == query) {
        return Ok(exact.name.clone());
    }
    let matches: Vec<&SnapshotEntry> = entries
        .iter()
        .filter(|e| e.name.contains(query) || e.commit.starts_with(query))
        .collect();
    match matches.len() {
        1 => Ok(matches[0].name.clone()),
        0 => Err(StoreError(format!("找不到快照：{query}"))),
        _ => Err(StoreError(format!(
            "快照前缀 {query:?} 有多个匹配：{}",
            matches
                .iter()
                .map(|m| m.name.as_str())
                .collect::<Vec<_>>()
                .join(", ")
        ))),
    }
}

/// 只读：读取指定快照 `(meta, forks)`。
pub fn load_snapshot(layout: &Layout, name: &str) -> Result<(Value, Vec<Fork>), StoreError> {
    let dir = layout
        .snapshot_dir(name)
        .map_err(|e| StoreError(e.to_string()))?;
    let meta = read_json_value(&dir.join("meta.json"))?;
    let gz_path = dir.join("forks.json.gz");
    let fh = File::open(&gz_path)
        .map_err(|e| StoreError(format!("打开 {} 失败：{e}", gz_path.display())))?;
    let mut dec = GzDecoder::new(fh);
    let mut buf = Vec::new();
    dec.read_to_end(&mut buf)
        .map_err(|e| StoreError(format!("解压 {} 失败：{e}", gz_path.display())))?;
    let forks: Vec<Fork> = serde_json::from_slice(&buf)
        .map_err(|e| StoreError(format!("解析 forks.json.gz 失败：{e}")))?;
    Ok((meta, forks))
}

/// 只读：加载 `--baseline`（支持 JSON 报告文件、快照目录、快照名或提交前缀）。
pub fn load_baseline(layout: &Layout, target: &str) -> Result<(Value, Vec<Fork>), StoreError> {
    let p = Path::new(target);
    if p.is_file() {
        let val = read_json_value(p)?;
        let meta = val.get("snapshot").cloned().unwrap_or(json!({}));
        let forks: Vec<Fork> = val
            .get("forks")
            .cloned()
            .map(serde_json::from_value)
            .transpose()
            .map_err(|e| StoreError(format!("解析 baseline forks 失败：{e}")))?
            .unwrap_or_default();
        return Ok((meta, forks));
    }
    if p.is_dir() && p.join("forks.json.gz").is_file() {
        let meta = read_json_value(&p.join("meta.json"))?;
        let fh = File::open(p.join("forks.json.gz"))
            .map_err(|e| StoreError(format!("打开 baseline forks.json.gz 失败：{e}")))?;
        let mut dec = GzDecoder::new(fh);
        let mut buf = Vec::new();
        dec.read_to_end(&mut buf)
            .map_err(|e| StoreError(format!("解压 baseline 失败：{e}")))?;
        let forks: Vec<Fork> = serde_json::from_slice(&buf)
            .map_err(|e| StoreError(format!("解析 baseline 失败：{e}")))?;
        return Ok((meta, forks));
    }
    let resolved = resolve_snapshot(layout, target)?;
    load_snapshot(layout, &resolved)
}
