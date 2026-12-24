//! 离线端到端演示（`dv demo`）：零 Node/SCIP/网络，验证 `scan -> canned judge -> snapshot -> report`。

use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicU64, Ordering};

use serde_json::{json, Value};

static DEMO_TMP_SEQ: AtomicU64 = AtomicU64::new(0);

struct TempDirGuard(PathBuf);

impl TempDirGuard {
    fn new(prefix: &str) -> Result<Self, String> {
        let base = std::env::temp_dir();
        let pid = std::process::id();
        for _ in 0..32 {
            let seq = DEMO_TMP_SEQ.fetch_add(1, Ordering::Relaxed);
            let nanos = std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map_or(0, |d| d.subsec_nanos());
            let dir = base.join(format!("{prefix}-{pid}-{nanos}-{seq}"));
            match fs::create_dir(&dir) {
                Ok(()) => return Ok(Self(dir)),
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
                Err(e) => return Err(format!("创建临时目录失败：{e}")),
            }
        }
        Err("创建唯一临时目录失败（重试耗尽）".to_string())
    }

    fn path(&self) -> &Path {
        &self.0
    }
}

impl Drop for TempDirGuard {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

use crate::bundle::{atomic_write_text, BundleParams};
use crate::config::Config;
use crate::judge;
use crate::layout::Layout;
use crate::protocol;
use crate::render;
use crate::scan::{run_scan, ScanOptions};
use crate::store;
use crate::timefmt;

fn copy_dir(src: &Path, dst: &Path) -> Result<(), String> {
    fs::create_dir_all(dst).map_err(|e| format!("创建目录失败：{e}"))?;
    let entries = fs::read_dir(src).map_err(|e| format!("读目录失败：{e}"))?;
    for entry in entries {
        let entry = entry.map_err(|e| format!("遍历目录失败：{e}"))?;
        let ft = entry
            .file_type()
            .map_err(|e| format!("读取文件类型失败：{e}"))?;
        if ft.is_symlink() {
            continue;
        }
        let p = entry.path();
        let target = dst.join(entry.file_name());
        if ft.is_dir() {
            copy_dir(&p, &target)?;
        } else if ft.is_file() {
            fs::copy(&p, &target).map_err(|e| format!("拷贝失败：{e}"))?;
        }
    }
    Ok(())
}

fn init_demo_git(repo: &Path) -> Result<(), String> {
    for args in [
        vec!["init", "-b", "main"],
        vec!["config", "user.email", "demo@divergence.local"],
        vec!["config", "user.name", "dv demo"],
        vec!["add", "."],
        vec!["commit", "-m", "demo: shop example"],
    ] {
        let out = Command::new("git")
            .arg("-C")
            .arg(repo)
            .args(&args)
            .output()
            .map_err(|e| format!("调用 git 失败：{e}"))?;
        if !out.status.success() {
            return Err(format!(
                "git {:?} 失败：{}",
                args,
                String::from_utf8_lossy(&out.stderr).trim()
            ));
        }
    }
    Ok(())
}

fn find_examples_dir(explicit: Option<&Path>) -> Result<PathBuf, String> {
    if let Some(p) = explicit {
        if p.join("shop/index.scip").is_file() {
            return Ok(p.to_path_buf());
        }
        return Err(format!("找不到 examples/shop/index.scip：{}", p.display()));
    }
    let cwd = std::env::current_dir().map_err(|e| format!("获取当前目录失败：{e}"))?;
    let cand = cwd.join("examples");
    if cand.join("shop/index.scip").is_file() {
        return Ok(cand);
    }
    Err("请在源码仓库根目录运行 `dv demo`（或用 --examples <dir> 指定）".to_string())
}

fn run_edge_check(examples_dir: &Path) -> Result<String, String> {
    let edge = examples_dir.join("edge");
    if !edge.join("index.scip").is_file() {
        return Ok("5) 能力边界：跳过（未找到 examples/edge）".to_string());
    }
    let tmp = TempDirGuard::new("dv-edge")?;
    let cfg = Config::default();
    let opts = ScanOptions {
        repo: edge.clone(),
        index: Some(edge.join("index.scip")),
        adapter: None,
        skip_index: false,
        out_dir: Some(tmp.path().to_path_buf()),
        layers: vec!["samename".into(), "fieldset".into()],
        bundle: BundleParams::default(),
        bundle_cli: Default::default(),
    };
    let summary = run_scan(&cfg, &opts).map_err(|e| e.to_string())?;
    Ok(format!(
        "5) 能力边界（examples/edge，离线）\n   候选 {} 组 · 材料包 {} 份 · 耗时 {}ms",
        summary.candidates, summary.bundles, summary.timings.total_ms
    ))
}

pub fn run(examples_opt: Option<&Path>, keep_dir: Option<&Path>) -> Result<String, String> {
    let examples_dir = find_examples_dir(examples_opt)?;
    let _tmp_guard = if keep_dir.is_none() {
        Some(TempDirGuard::new("dv-demo")?)
    } else {
        None
    };
    let repo_dir = match (keep_dir, &_tmp_guard) {
        (Some(d), _) => {
            if d.exists() {
                if !d.is_dir() {
                    return Err(format!("--keep 目标不是目录：{}", d.display()));
                }
                let mut entries =
                    fs::read_dir(d).map_err(|e| format!("检查 --keep 目录失败：{e}"))?;
                if entries.next().is_some() {
                    return Err(format!("--keep 目录非空，拒绝覆盖：{}", d.display()));
                }
            }
            d.to_path_buf()
        }
        (None, Some(t)) => t.path().join("shop"),
        (None, None) => return Err("无法确定演示目录".into()),
    };
    copy_dir(&examples_dir.join("shop"), &repo_dir)?;
    init_demo_git(&repo_dir)?;

    let cfg = Config::default();
    let opts = ScanOptions {
        repo: repo_dir.clone(),
        index: Some(repo_dir.join("index.scip")),
        adapter: None,
        skip_index: false,
        out_dir: None,
        layers: vec!["samename".into(), "fieldset".into()],
        bundle: BundleParams::default(),
        bundle_cli: Default::default(),
    };
    let scan_sum = run_scan(&cfg, &opts).map_err(|e| e.to_string())?;

    let layout = Layout::new(&repo_dir, None);
    let cands = store::read_candidates(&layout).map_err(|e| e.to_string())?;
    let bundles = store::read_bundles_json(&layout).map_err(|e| e.to_string())?;
    let canned_raw = fs::read_to_string(repo_dir.join("judge/canned.json"))
        .map_err(|e| format!("读 canned.json 失败：{e}"))?;
    let canned: Value =
        serde_json::from_str(&canned_raw).map_err(|e| format!("解析 canned.json 失败：{e}"))?;
    let first = cands
        .first()
        .ok_or_else(|| "examples/shop 未产出任何候选".to_string())?;
    let mut reply = canned
        .get("reply")
        .or_else(|| canned.get(&first.key))
        .cloned()
        .unwrap_or(canned);
    judge::validate(&reply, &first.members, BundleParams::default().context)
        .map_err(|errs| errs.join("；"))?;
    let bsha = bundles
        .get(&first.key)
        .ok_or_else(|| "缺少材料包 hash".to_string())?;
    if let Some(obj) = reply.as_object_mut() {
        obj.insert("key".into(), json!(first.key));
        obj.insert("cid".into(), json!(first.cid));
        obj.insert("bundle_sha".into(), json!(bsha));
        obj.insert("model".into(), json!("canned-demo"));
        obj.insert("prompt_sha".into(), json!(judge::prompt_sha()));
        obj.insert(
            "versions".into(),
            json!({"judge": protocol::spec().versions.judge}),
        );
        obj.insert("judged_at".into(), json!(timefmt::now_iso_utc()));
    }
    let vpath = layout.verdict_path(&first.key).map_err(|e| e.to_string())?;
    atomic_write_text(
        &vpath,
        &(serde_json::to_string_pretty(&reply).map_err(|e| e.to_string())? + "\n"),
    )
    .map_err(|e| e.to_string())?;

    let snap_meta = store::save_snapshot(&repo_dir, &layout, false).map_err(|e| e.to_string())?;
    let snap_name = snap_meta["name"].as_str().unwrap_or("");
    let (loaded_meta, forks) =
        store::load_snapshot(&layout, snap_name).map_err(|e| e.to_string())?;
    let report_txt = render::render_text(&loaded_meta, &forks);
    let edge_txt = run_edge_check(&examples_dir)?;

    let mut out = format!(
        "examples/shop：同一条「税额计算」写在 3 个文件里\n\
         1) scan（prebuilt index.scip，无 Node/SCIP CLI）-> 候选 {} 组、材料包 {} 份\n\
         2) judge（canned 回复，仍过同一套 validate）   -> 状态：{}\n\
         3) snapshot -> {snap_name}\n\
         4) report ->\n{report_txt}\n{edge_txt}\n",
        scan_sum.candidates,
        scan_sum.bundles,
        forks.first().map_or("未判断", |f| f.state.as_str())
    );
    if let Some(kept) = keep_dir {
        out.push_str(&format!("\n已保留演示仓库：{}\n", kept.display()));
    }
    Ok(out)
}
