//! 路径工具：`~` 展开、允许目标文件尚不存在的祖先规范化、组件级包含检查。

use std::io;
use std::path::{Component, Path, PathBuf};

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

/// 类似 `os.path.realpath`：目标文件尚不存在时，向上找最近已存在的祖先做 `canonicalize`，
/// 再把剩余段规范化拼回，确保符号链接逃逸检查不会因为文件未创建而报 `NotFound`。
pub fn realpath_like(path: &Path) -> io::Result<PathBuf> {
    let abs = if path.is_absolute() {
        path.to_path_buf()
    } else {
        std::env::current_dir()?.join(path)
    };
    let mut tail = Vec::new();
    let mut cur = abs.as_path();
    loop {
        if cur.exists() {
            let mut base = std::fs::canonicalize(cur)?;
            for part in tail.into_iter().rev() {
                match part {
                    Component::CurDir => {}
                    Component::ParentDir => {
                        base.pop();
                    }
                    other => base.push(other),
                }
            }
            return Ok(normalize_lexical(&base));
        }
        let Some(name) = cur.components().next_back() else {
            return Ok(normalize_lexical(&abs));
        };
        tail.push(name);
        match cur.parent() {
            Some(p) if p != cur => cur = p,
            _ => return Ok(normalize_lexical(&abs)),
        }
    }
}

/// 组件级包含判断（避免 `/repo` 误匹配 `/repo2`）。
pub fn is_within_root(root: &Path, target: &Path) -> bool {
    target.starts_with(root)
}
