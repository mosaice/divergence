//! 路径工具：`~` 展开、允许目标文件尚不存在且防悬空符号链接逃逸的规范化、组件级包含检查。

use std::ffi::OsString;
use std::io;
use std::path::{Component, Path, PathBuf};

const MAX_SYMLINK_DEPTH: usize = 40;

/// 展开开头的 `~` 或 `~/...`（使用 `HOME` / `USERPROFILE`）。
pub fn expand_tilde(raw: &str) -> PathBuf {
    if raw == "~" || raw.starts_with("~/") || raw.starts_with("~\\") {
        if let Some(home) = std::env::var_os("HOME").or_else(|| std::env::var_os("USERPROFILE")) {
            let mut out = PathBuf::from(home);
            if raw.len() > 2 {
                out.push(&raw[2..]);
            }
            return out;
        }
    }
    PathBuf::from(raw)
}

/// 词法规范化路径（消除 `.` 与可消去的 `..`，不访问文件系统）。
pub fn normalize_lexical(path: &Path) -> PathBuf {
    let mut out = PathBuf::new();
    for comp in path.components() {
        match comp {
            Component::CurDir => {}
            Component::ParentDir => {
                if !out.pop() {
                    out.push(comp);
                }
            }
            other => out.push(other),
        }
    }
    out
}

fn push_tail_components(path: &Path, remaining: &mut Vec<OsString>) {
    let tail: Vec<OsString> = path
        .components()
        .filter_map(|c| match c {
            Component::Prefix(_) | Component::RootDir | Component::CurDir => None,
            Component::ParentDir => Some(OsString::from("..")),
            Component::Normal(s) => Some(s.to_os_string()),
        })
        .collect();
    for part in tail.into_iter().rev() {
        remaining.push(part);
    }
}

/// 类似 `os.path.realpath`：逐组件解析并显式展开符号链接（包括指向不存在目标的**悬空符号链接**）。
///
/// 这保证：如果 `<repo>/ledger/feedback.jsonl` 是一个指向 `/outside/target.jsonl` 的悬空符号链接，
/// 返回值仍会解析到 `/outside/target.jsonl`，从而被 `is_within_root` 正确拦截。
pub fn realpath_like(path: &Path) -> io::Result<PathBuf> {
    let abs = if path.is_absolute() {
        path.to_path_buf()
    } else {
        std::env::current_dir()?.join(path)
    };
    let mut resolved = PathBuf::new();
    for c in abs.components() {
        match c {
            Component::Prefix(p) => resolved.push(p.as_os_str()),
            Component::RootDir => resolved.push(c.as_os_str()),
            _ => break,
        }
    }
    let mut remaining = Vec::new();
    push_tail_components(&abs, &mut remaining);
    let mut symlink_hops = 0usize;

    while let Some(seg) = remaining.pop() {
        if seg == "." {
            continue;
        }
        if seg == ".." {
            resolved.pop();
            continue;
        }
        let next = resolved.join(&seg);
        match std::fs::symlink_metadata(&next) {
            Ok(meta) if meta.file_type().is_symlink() => {
                symlink_hops += 1;
                if symlink_hops > MAX_SYMLINK_DEPTH {
                    return Err(io::Error::new(
                        io::ErrorKind::InvalidInput,
                        format!("符号链接层数过深（可能成环）：{}", path.display()),
                    ));
                }
                let target = std::fs::read_link(&next)?;
                if target.is_absolute() {
                    resolved.clear();
                    for c in target.components() {
                        match c {
                            Component::Prefix(p) => resolved.push(p.as_os_str()),
                            Component::RootDir => resolved.push(c.as_os_str()),
                            _ => break,
                        }
                    }
                }
                push_tail_components(&target, &mut remaining);
            }
            Ok(_) | Err(_) => {
                resolved.push(seg);
            }
        }
    }
    Ok(normalize_lexical(&resolved))
}

/// 组件级包含判断（避免 `/repo` 误匹配 `/repo2`）。
pub fn is_within_root(root: &Path, target: &Path) -> bool {
    target.starts_with(root)
}
