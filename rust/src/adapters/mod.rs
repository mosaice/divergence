//! 索引适配器：直接调用对应语言索引器产出二进制 `index.scip`（无需外部 `scip` CLI）。

pub mod prebuilt;
pub mod scip_python;
pub mod scip_rust;
pub mod scip_typescript;

use std::collections::BTreeSet;
use std::ffi::OsStr;
use std::fmt;
use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

use serde::Serialize;

use crate::bundle::atomic_write_text;
use crate::config::Config;
use crate::indexfile::iter_documents;
use crate::langs::extensions_for;
use crate::layout::WORKDIR_NAME;
use crate::pathutil::realpath_like;

const TOOL_TIMEOUT_SECS: u64 = 7200;

const PRUNE_DIRS: &[&str] = &[
    ".git",
    WORKDIR_NAME,
    "node_modules",
    "dist",
    "build",
    "target",
    "__pycache__",
    ".venv",
    "venv",
];

#[derive(Debug, Clone)]
pub struct AdapterError {
    pub message: String,
    pub missing_tool: bool,
    pub no_supported_files: bool,
}

impl AdapterError {
    pub fn usage(msg: impl Into<String>) -> Self {
        Self {
            message: msg.into(),
            missing_tool: false,
            no_supported_files: false,
        }
    }

    pub fn missing(msg: impl Into<String>) -> Self {
        Self {
            message: msg.into(),
            missing_tool: true,
            no_supported_files: false,
        }
    }

    pub fn no_supported_files(msg: impl Into<String>) -> Self {
        Self {
            message: msg.into(),
            missing_tool: true,
            no_supported_files: true,
        }
    }
}

impl fmt::Display for AdapterError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}", self.message)
    }
}

impl std::error::Error for AdapterError {}

#[derive(Debug, Clone, Serialize)]
pub struct AdapterMeta {
    pub adapter: String,
    pub adapter_version: String,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub scip_files: Vec<String>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub adapters: Vec<AdapterMeta>,
    pub elapsed_sec: f64,
}

/// 递归扫描仓库内符合 `cfg.kept` 口径的相对路径（自动裁剪 `.git` / `target` / `node_modules` 等）。
pub fn scan_kept_files(repo: &Path, cfg: &Config) -> Vec<String> {
    let mut out = Vec::new();
    walk_dir(repo, repo, cfg, &mut out);
    out.sort();
    out
}

/// 将路径绝对化并做词法/真实路径归一化，供子进程 `--output` 使用。
pub fn abs_path(path: &Path) -> Result<PathBuf, AdapterError> {
    let base = if path.is_absolute() {
        path.to_path_buf()
    } else {
        std::env::current_dir()
            .map_err(|e| AdapterError::usage(format!("获取当前目录失败：{e}")))?
            .join(path)
    };
    realpath_like(&base).map_err(|e| AdapterError::usage(format!("归一化路径失败：{e}")))
}

fn walk_dir(root: &Path, cur: &Path, cfg: &Config, out: &mut Vec<String>) {
    let Ok(entries) = fs::read_dir(cur) else {
        return;
    };
    let mut items: Vec<_> = entries.flatten().collect();
    items.sort_by_key(fs::DirEntry::file_name);
    for entry in items {
        let Ok(ft) = entry.file_type() else {
            continue;
        };
        let name = entry.file_name();
        let name_str = name.to_string_lossy();
        let path = entry.path();
        if ft.is_dir() {
            if PRUNE_DIRS.contains(&name_str.as_ref()) || name_str.starts_with('.') {
                continue;
            }
            walk_dir(root, &path, cfg, out);
        } else if ft.is_file() {
            if let Ok(rel) = path.strip_prefix(root) {
                let rel_str = rel.to_string_lossy().replace('\\', "/");
                if cfg.kept(&rel_str) {
                    out.push(rel_str);
                }
            }
        }
    }
}

fn has_ext(kept_files: &[String], lang_id: &str) -> bool {
    let Some(exts) = extensions_for(lang_id) else {
        return false;
    };
    kept_files.iter().any(|f| {
        let low = f.to_ascii_lowercase();
        exts.iter().any(|e| low.ends_with(e.as_str()))
    })
}

#[derive(Debug, Clone)]
pub struct ResolvedAdapters {
    pub names: Vec<String>,
    pub warnings: Vec<String>,
}

/// 按仓库内口径命中的源码文件自动探测需要运行的适配器与显式跳过告警（规范排序）。
pub fn detect_adapters_with_warnings(repo: &Path, cfg: &Config) -> ResolvedAdapters {
    let kept = scan_kept_files(repo, cfg);
    let mut names = Vec::new();
    let mut warnings = Vec::new();
    if has_ext(&kept, "py") {
        names.push("scip-python".to_string());
    }
    if has_ext(&kept, "rs") {
        if !scip_rust::discover_cargo_roots(repo, &kept).is_empty() {
            names.push("scip-rust".to_string());
        } else {
            warnings.push(
                "skipped scip-rust: found .rs files but no Cargo.toml (add Cargo.toml or pass --index)"
                    .to_string(),
            );
        }
    }
    if has_ext(&kept, "ts") {
        if !scip_typescript::discover_ts_roots(repo, &kept).is_empty() {
            names.push("scip-typescript".to_string());
        } else {
            warnings.push(
                "skipped scip-typescript: found TS/JS files but no tsconfig.json/jsconfig.json (add tsconfig.json or pass --index)"
                    .to_string(),
            );
        }
    }
    names.sort();
    ResolvedAdapters { names, warnings }
}

/// 按仓库内口径命中的源码文件自动探测需要运行的适配器（规范排序）。
pub fn detect_adapters(repo: &Path, cfg: &Config) -> Vec<String> {
    detect_adapters_with_warnings(repo, cfg).names
}

pub fn resolve_adapters(
    repo: &Path,
    cfg: &Config,
    override_name: Option<&str>,
) -> Result<ResolvedAdapters, AdapterError> {
    if !cfg.adapter.path.is_empty() && override_name.is_none() {
        return Ok(ResolvedAdapters {
            names: vec!["prebuilt".to_string()],
            warnings: Vec::new(),
        });
    }
    let raw = override_name.unwrap_or(cfg.adapter.name.as_str()).trim();
    if raw.is_empty() || raw == "auto" {
        let resolved = detect_adapters_with_warnings(repo, cfg);
        if resolved.names.is_empty() {
            if !resolved.warnings.is_empty() {
                return Err(AdapterError::usage(resolved.warnings.join("; ")));
            }
            return Err(AdapterError::no_supported_files(
                "auto 未在 index.include/exclude 口径内探测到支持的源码文件（py/ts/js/rs）；请检查配置或显式传入 --index / --adapter",
            ));
        }
        return Ok(resolved);
    }
    let mut set = BTreeSet::new();
    for part in raw.split(',').map(str::trim).filter(|s| !s.is_empty()) {
        if !matches!(
            part,
            "prebuilt" | "scip-python" | "scip-rust" | "scip-typescript"
        ) {
            return Err(AdapterError::usage(format!(
                "未知适配器：{part}（可用：auto, prebuilt, scip-python, scip-rust, scip-typescript）"
            )));
        }
        set.insert(part.to_string());
    }
    if set.is_empty() {
        return Err(AdapterError::usage("adapter.name 不能为空"));
    }
    Ok(ResolvedAdapters {
        names: set.into_iter().collect(),
        warnings: Vec::new(),
    })
}

pub fn resolve_names(
    repo: &Path,
    cfg: &Config,
    override_name: Option<&str>,
) -> Result<Vec<String>, AdapterError> {
    resolve_adapters(repo, cfg, override_name).map(|r| r.names)
}

fn build_one(
    name: &str,
    repo: &Path,
    out_dir: &Path,
    cfg: &Config,
) -> Result<AdapterMeta, AdapterError> {
    match name {
        "prebuilt" => prebuilt::build(repo, out_dir, cfg),
        "scip-rust" => scip_rust::build(repo, out_dir, cfg),
        "scip-python" => scip_python::build(repo, out_dir, cfg),
        "scip-typescript" => scip_typescript::build(repo, out_dir, cfg),
        other => Err(AdapterError::usage(format!("未知适配器：{other}"))),
    }
}

fn clear_dir_except(dir: &Path, keep: Option<&Path>) -> Result<(), AdapterError> {
    if !dir.exists() {
        fs::create_dir_all(dir)
            .map_err(|e| AdapterError::usage(format!("创建索引目录失败：{e}")))?;
        return Ok(());
    }
    let keep_real = keep.and_then(|p| p.canonicalize().ok());
    let entries =
        fs::read_dir(dir).map_err(|e| AdapterError::usage(format!("读取索引目录失败：{e}")))?;
    for entry in entries.flatten() {
        let p = entry.path();
        if let Some(ref k) = keep_real {
            if p.canonicalize().ok().as_ref() == Some(k) {
                continue;
            }
        }
        let res = if p.is_dir() && !p.is_symlink() {
            fs::remove_dir_all(&p)
        } else {
            fs::remove_file(&p)
        };
        res.map_err(|e| AdapterError::usage(format!("清理旧索引失败：{e}")))?;
    }
    Ok(())
}

/// 构建一个或多个适配器索引；多适配器按规范排序写入 `10-index/<name>/index.scip`。
pub fn build_all(
    repo: &Path,
    index_dir: &Path,
    adapter_names: &[String],
    cfg: &Config,
) -> Result<(AdapterMeta, Vec<PathBuf>), AdapterError> {
    if adapter_names.is_empty() {
        return Err(AdapterError::usage("没有指定任何适配器"));
    }
    let keep = if adapter_names.len() == 1 && adapter_names[0] == "prebuilt" {
        let src = prebuilt::resolve_source_path(repo, cfg);
        let dir_real = index_dir.canonicalize().ok();
        let src_real = src.canonicalize().ok();
        match (dir_real, src_real) {
            (Some(d), Some(s)) if s.starts_with(&d) => Some(src),
            _ => None,
        }
    } else {
        None
    };
    clear_dir_except(index_dir, keep.as_deref())?;
    if adapter_names.len() == 1 {
        let meta = build_one(&adapter_names[0], repo, index_dir, cfg)?;
        return Ok((meta, vec![index_dir.join("index.scip")]));
    }
    let mut sub_metas = Vec::new();
    let mut scip_files = Vec::new();
    let mut paths = Vec::new();
    let mut total_sec = 0.0;
    for name in adapter_names {
        let sub_dir = index_dir.join(name);
        fs::create_dir_all(&sub_dir)
            .map_err(|e| AdapterError::usage(format!("创建子索引目录失败：{e}")))?;
        let m = build_one(name, repo, &sub_dir, cfg)?;
        total_sec += m.elapsed_sec;
        sub_metas.push(m);
        scip_files.push(format!("{name}/index.scip"));
        paths.push(sub_dir.join("index.scip"));
    }
    let merged = AdapterMeta {
        adapter: adapter_names.join("+"),
        adapter_version: sub_metas
            .iter()
            .map(|m| format!("{}[{}]", m.adapter, m.adapter_version))
            .collect::<Vec<_>>()
            .join("; "),
        scip_files,
        adapters: sub_metas,
        elapsed_sec: (total_sec * 10.0).round() / 10.0,
    };
    write_meta(index_dir, &merged)?;
    Ok((merged, paths))
}

pub fn write_meta(out_dir: &Path, meta: &AdapterMeta) -> Result<(), AdapterError> {
    let text = serde_json::to_string_pretty(meta)
        .map_err(|e| AdapterError::usage(format!("序列化 meta.json 失败：{e}")))?;
    atomic_write_text(&out_dir.join("meta.json"), &(text + "\n"))
        .map_err(|e| AdapterError::usage(format!("写 meta.json 失败：{e}")))
}

pub fn check_scip(path: &Path) -> Result<(), AdapterError> {
    let size = fs::metadata(path)
        .map_err(|_| AdapterError::usage(format!("索引没有产出：{}", path.display())))?
        .len();
    if size == 0 {
        return Err(AdapterError::usage(format!("索引为空：{}", path.display())));
    }
    let iter = iter_documents(path).map_err(|e| AdapterError::usage(e.to_string()))?;
    let mut docs: usize = 0;
    for item in iter {
        item.map_err(|e| AdapterError::usage(format!("索引不合法：{}（{e}）", path.display())))?;
        docs += 1;
    }
    if docs == 0 {
        return Err(AdapterError::usage(format!(
            "索引里没有任何 documents：{}",
            path.display()
        )));
    }
    Ok(())
}

fn is_executable_file(path: &Path) -> bool {
    let Ok(meta) = fs::metadata(path) else {
        return false;
    };
    if !meta.is_file() {
        return false;
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        (meta.permissions().mode() & 0o111) != 0
    }
    #[cfg(not(unix))]
    {
        true
    }
}

pub fn probe_with_pathext(base: &Path, pathext: &str) -> Vec<PathBuf> {
    if base.extension().is_some() {
        return vec![base.to_path_buf()];
    }
    let mut out = vec![base.to_path_buf()];
    for ext in pathext.split(';').map(str::trim).filter(|s| !s.is_empty()) {
        let normalized = if ext.starts_with('.') {
            ext.to_ascii_lowercase()
        } else {
            format!(".{}", ext.to_ascii_lowercase())
        };
        let mut name = base.as_os_str().to_os_string();
        name.push(normalized);
        out.push(PathBuf::from(name));
    }
    out
}

pub fn probe_candidates(base: &Path) -> Vec<PathBuf> {
    #[cfg(windows)]
    {
        let pathext =
            std::env::var("PATHEXT").unwrap_or_else(|_| ".EXE;.CMD;.BAT;.COM".to_string());
        probe_with_pathext(base, &pathext)
    }
    #[cfg(not(windows))]
    {
        vec![base.to_path_buf()]
    }
}

pub fn find_tool(cfg: &Config, name: &str, rel: &str) -> Option<PathBuf> {
    if let Some(tc) = cfg.toolchain() {
        for cand in probe_candidates(&tc.join(rel)) {
            if is_executable_file(&cand) {
                return Some(cand);
            }
        }
    }
    let path_var = std::env::var_os("PATH")?;
    for dir in std::env::split_paths(&path_var) {
        for cand in probe_candidates(&dir.join(name)) {
            if is_executable_file(&cand) {
                return Some(cand);
            }
        }
    }
    None
}

pub fn probe_tool_version(bin: &Path, cfg: &Config) -> Result<String, String> {
    let mut cmd = Command::new(bin);
    cmd.arg("--version")
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .env_clear()
        .envs(cfg.clean_env());
    let out = cmd
        .output()
        .map_err(|e| format!("failed to invoke {}: {e}", bin.display()))?;
    let stdout = String::from_utf8_lossy(&out.stdout);
    let stderr = String::from_utf8_lossy(&out.stderr);
    if !out.status.success() {
        let code = out.status.code().unwrap_or(-1);
        let detail = stderr
            .lines()
            .chain(stdout.lines())
            .map(str::trim)
            .find(|l| !l.is_empty())
            .unwrap_or("non-zero exit");
        return Err(format!("--version exited {code}: {detail}"));
    }
    let ver = stdout
        .lines()
        .rev()
        .map(str::trim)
        .find(|s| !s.is_empty())
        .or_else(|| stderr.lines().rev().map(str::trim).find(|s| !s.is_empty()))
        .ok_or_else(|| "--version returned empty output".to_string())?;
    Ok(ver.to_string())
}

pub fn tool_version(bin: &Path, cfg: &Config) -> String {
    probe_tool_version(bin, cfg).unwrap_or_else(|_| "?".to_string())
}

fn truncate_chars(s: &str, max_chars: usize) -> String {
    let mut chars = s.chars();
    let out: String = chars.by_ref().take(max_chars).collect();
    if chars.next().is_some() {
        format!("{out}...")
    } else {
        out
    }
}

/// 从子进程 stderr/stdout 提取可读根因（截断 `Stack backtrace:` 之后帧并附带工作目录）。
pub fn format_tool_failure(
    tool_name: &str,
    code: i32,
    cwd: &Path,
    stderr: &str,
    stdout: &str,
) -> String {
    let err_before_bt = stderr
        .lines()
        .take_while(|line| {
            let low = line.trim().to_ascii_lowercase();
            !low.starts_with("stack backtrace:")
        })
        .map(str::trim)
        .filter(|line| !line.is_empty())
        .collect::<Vec<_>>();

    let picked: Vec<&str> = if !err_before_bt.is_empty() {
        let key_lines: Vec<&str> = err_before_bt
            .iter()
            .copied()
            .filter(|line| {
                line.starts_with("Error:")
                    || line.starts_with("Caused by:")
                    || line.starts_with("error:")
                    || line.starts_with("error[")
                    || line.starts_with("TypeError:")
                    || line.starts_with("fatal:")
                    || line.contains("no targets specified")
                    || line.contains("missing tsconfig.json")
                    || line.contains("no files got indexed")
                    || line.contains("Failed to load")
            })
            .collect();
        if !key_lines.is_empty() {
            key_lines.into_iter().take(6).collect()
        } else {
            let n = err_before_bt.len();
            err_before_bt[n.saturating_sub(5)..].to_vec()
        }
    } else {
        let out_lines: Vec<&str> = stdout
            .lines()
            .map(str::trim)
            .filter(|line| !line.is_empty())
            .collect();
        let n = out_lines.len();
        out_lines[n.saturating_sub(5)..].to_vec()
    };

    let summary = truncate_chars(&picked.join(" | "), 500);
    if summary.is_empty() {
        format!("{tool_name} 退出码 {code} (cwd: {})", cwd.display())
    } else {
        format!(
            "{tool_name} 退出码 {code} (cwd: {}): {summary}",
            cwd.display()
        )
    }
}

const MAX_TOOL_OUTPUT_BYTES: usize = 2 * 1024 * 1024;

fn read_capped_pipe(mut reader: impl Read, limit: usize) -> Vec<u8> {
    let head_cap = limit / 2;
    let tail_cap = limit - head_cap;
    let mut head = Vec::new();
    let mut tail = Vec::new();
    let mut chunk = [0u8; 8192];
    loop {
        let n = match reader.read(&mut chunk) {
            Ok(0) => break,
            Err(e) if e.kind() == std::io::ErrorKind::Interrupted => continue,
            Err(_) => break,
            Ok(n) => n,
        };
        let mut slice = &chunk[..n];
        if head.len() < head_cap {
            let take = (head_cap - head.len()).min(slice.len());
            head.extend_from_slice(&slice[..take]);
            slice = &slice[take..];
        }
        if !slice.is_empty() && tail_cap > 0 {
            if slice.len() >= tail_cap {
                tail.clear();
                tail.extend_from_slice(&slice[slice.len() - tail_cap..]);
            } else {
                let overflow = (tail.len() + slice.len()).saturating_sub(tail_cap);
                if overflow > 0 {
                    tail.drain(..overflow);
                }
                tail.extend_from_slice(slice);
            }
        }
    }
    head.extend_from_slice(&tail);
    head
}

pub fn run_tool<S: AsRef<OsStr>>(
    bin: &Path,
    args: &[S],
    cwd: &Path,
    cfg: &Config,
    node_heap: bool,
) -> Result<(), AdapterError> {
    run_tool_with_timeout(
        bin,
        args,
        cwd,
        cfg,
        node_heap,
        Duration::from_secs(TOOL_TIMEOUT_SECS),
    )
}

pub fn run_tool_with_timeout<S: AsRef<OsStr>>(
    bin: &Path,
    args: &[S],
    cwd: &Path,
    cfg: &Config,
    node_heap: bool,
    timeout: Duration,
) -> Result<(), AdapterError> {
    let mut env = cfg.clean_env();
    if node_heap {
        let has_heap = env.iter().any(|(k, v)| {
            k == "NODE_OPTIONS" && v.to_string_lossy().contains("max-old-space-size")
        });
        if !has_heap {
            let flag = format!("--max-old-space-size={}", cfg.adapter.node_heap_mb.max(512));
            if let Some((_, val)) = env.iter_mut().find(|(k, _)| k == "NODE_OPTIONS") {
                val.push(format!(" {flag}"));
            } else {
                env.push(("NODE_OPTIONS".into(), flag.into()));
            }
        }
    }
    let mut child = Command::new(bin)
        .args(args)
        .current_dir(cwd)
        .env_clear()
        .envs(env)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| AdapterError::usage(format!("调用 {} 失败：{e}", bin.display())))?;
    let stdout_pipe = child.stdout.take();
    let stderr_pipe = child.stderr.take();
    let start = Instant::now();
    let tool_name = bin
        .file_name()
        .and_then(|s| s.to_str())
        .unwrap_or("tool")
        .to_string();

    let out_h = std::thread::spawn(move || {
        stdout_pipe.map_or_else(Vec::new, |r| read_capped_pipe(r, MAX_TOOL_OUTPUT_BYTES))
    });
    let err_h = std::thread::spawn(move || {
        stderr_pipe.map_or_else(Vec::new, |r| read_capped_pipe(r, MAX_TOOL_OUTPUT_BYTES))
    });
    let status = wait_with_timeout(&mut child, start, timeout, &tool_name)?;
    let stdout_buf = out_h.join().unwrap_or_default();
    let stderr_buf = err_h.join().unwrap_or_default();

    if !status.success() {
        let stderr = String::from_utf8_lossy(&stderr_buf);
        let stdout = String::from_utf8_lossy(&stdout_buf);
        let code = status.code().unwrap_or(-1);
        return Err(AdapterError::usage(format_tool_failure(
            &tool_name, code, cwd, &stderr, &stdout,
        )));
    }
    Ok(())
}

fn wait_with_timeout(
    child: &mut std::process::Child,
    start: Instant,
    timeout: Duration,
    tool_name: &str,
) -> Result<std::process::ExitStatus, AdapterError> {
    loop {
        match child.try_wait() {
            Ok(Some(st)) => return Ok(st),
            Ok(None) => {
                if start.elapsed() >= timeout {
                    let _ = child.kill();
                    let _ = child.wait();
                    return Err(AdapterError::usage(format!(
                        "{tool_name} 执行超时（>{}s）",
                        timeout.as_secs()
                    )));
                }
                std::thread::sleep(Duration::from_millis(50));
            }
            Err(e) => {
                return Err(AdapterError::usage(format!("等待 {tool_name} 失败：{e}")));
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::probe_with_pathext;
    use std::path::Path;

    #[test]
    fn probe_with_pathext_expands_windows_extensions() {
        let cands = probe_with_pathext(Path::new("/tools/scip-python"), ".EXE;.CMD;.BAT");
        let strs: Vec<String> = cands
            .iter()
            .map(|p| p.to_string_lossy().replace('\\', "/"))
            .collect();
        assert_eq!(
            strs,
            vec![
                "/tools/scip-python",
                "/tools/scip-python.exe",
                "/tools/scip-python.cmd",
                "/tools/scip-python.bat",
            ]
        );

        let with_ext = probe_with_pathext(Path::new("/tools/rust-analyzer.exe"), ".EXE;.CMD");
        assert_eq!(with_ext.len(), 1);
    }
}
