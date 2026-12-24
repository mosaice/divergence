//! 语言档案：类型声明识别 + 签名结束位置扫描（`ts` / `py` / `rs` / `auto`）。

use std::path::Path;
use std::sync::LazyLock;

use regex::Regex;

use crate::langs::{extensions_for, languages_spec, rs_char_end, rs_raw_start};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ProfileKind {
    Ts,
    Py,
    Rs,
    Auto,
    None,
}

impl ProfileKind {
    pub fn from_name(name: &str) -> Self {
        match name {
            "ts" | "js" => Self::Ts,
            "py" => Self::Py,
            "rs" | "rust" => Self::Rs,
            "auto" => Self::Auto,
            _ => Self::None,
        }
    }

    pub fn for_path(self, path: &str) -> Self {
        if self != Self::Auto {
            return self;
        }
        let ext = Path::new(path)
            .extension()
            .and_then(|e| e.to_str())
            .map(|s| format!(".{}", s.to_ascii_lowercase()))
            .unwrap_or_default();
        for (lang_id, kind) in [("ts", Self::Ts), ("py", Self::Py), ("rs", Self::Rs)] {
            if let Some(exts) = extensions_for(lang_id) {
                if exts.iter().any(|e| e == &ext) {
                    return kind;
                }
            }
        }
        Self::None
    }

    pub fn type_decl(self, path: &str, text: &str) -> Option<(String, String)> {
        match self.for_path(path) {
            Self::Ts => {
                #[allow(clippy::expect_used)] // 静态常量正则
                static RE: LazyLock<Regex> = LazyLock::new(|| {
                    Regex::new(
                        r"^\s*(?:export\s+)?(?:declare\s+)?(?:default\s+)?(?:const\s+)?(?:abstract\s+)?(interface|type|enum|class)\s+([A-Za-z_$][\w$]*)",
                    )
                    .expect("valid ts type regex")
                });
                let caps = RE.captures(text)?;
                Some((caps[1].to_string(), caps[2].to_string()))
            }
            Self::Py => {
                #[allow(clippy::expect_used)] // 静态常量正则
                static RE: LazyLock<Regex> = LazyLock::new(|| {
                    Regex::new(r"^\s*class\s+([A-Za-z_]\w*)").expect("valid py regex")
                });
                let caps = RE.captures(text)?;
                Some(("class".to_string(), caps[1].to_string()))
            }
            Self::Rs => {
                #[allow(clippy::expect_used)] // 静态常量正则
                static RE: LazyLock<Regex> = LazyLock::new(|| {
                    Regex::new(
                        r"^\s*(?:pub(?:\s*\([^)]*\))?\s+)?(?:(?:unsafe|auto)\s+)*(struct|enum|trait|union|type)\s+(?:r#)?([A-Za-z_]\w*)",
                    )
                    .expect("valid rs type regex")
                });
                let caps = RE.captures(text)?;
                Some((caps[1].to_string(), caps[2].to_string()))
            }
            _ => None,
        }
    }

    /// 签名扫描 -> `(line_idx_0based, col_byte)` 结束位置（不含）。
    pub fn scan_signature(
        self,
        path: &str,
        lines: &[String],
        start0: usize,
        end0_excl: usize,
    ) -> (usize, usize) {
        if lines.is_empty() {
            return (0, 0);
        }
        let last = end0_excl.saturating_sub(1).min(lines.len() - 1);
        let start = start0.min(last);
        match self.for_path(path) {
            Self::Ts => scan_ts_signature(lines, start, last),
            Self::Py => scan_py_signature(lines, start, last),
            Self::Rs => scan_rs_signature(lines, start, last),
            _ => (last, lines[last].len()),
        }
    }
}

fn scan_ts_signature(lines: &[String], start: usize, last: usize) -> (usize, usize) {
    let regex_prev = &languages_spec().regex_prev;
    let mut depth_p = 0usize;
    let mut depth_b = 0usize;
    let mut depth_c = 0usize;
    let mut in_block = false;
    let mut in_template = false;
    for (i, line) in lines.iter().enumerate().take(last + 1).skip(start) {
        let b = line.as_bytes();
        let n = b.len();
        let mut j = 0usize;
        while j < n {
            if in_block {
                if let Some(k) = line[j..].find("*/") {
                    in_block = false;
                    j += k + 2;
                    continue;
                }
                break;
            }
            if in_template {
                if b[j] == b'\\' {
                    j += 2;
                    continue;
                }
                if b[j] == b'`' {
                    in_template = false;
                }
                j += 1;
                continue;
            }
            let ch = b[j];
            if ch == b'`' {
                in_template = true;
                j += 1;
                continue;
            }
            if ch == b'\'' || ch == b'"' {
                j += 1;
                while j < n {
                    if b[j] == b'\\' {
                        j += 2;
                        continue;
                    }
                    if b[j] == ch {
                        j += 1;
                        break;
                    }
                    j += 1;
                }
                continue;
            }
            if ch == b'/' && j + 1 < n && b[j + 1] == b'/' {
                break;
            }
            if ch == b'/' && j + 1 < n && b[j + 1] == b'*' {
                if let Some(k) = line[j + 2..].find("*/") {
                    j = j + 2 + k + 2;
                    continue;
                }
                in_block = true;
                break;
            }
            if ch == b'/' {
                let mut k = j;
                while k > 0 && matches!(b[k - 1], b' ' | b'\t') {
                    k -= 1;
                }
                if k == 0 || regex_prev.contains(&b[k - 1]) {
                    j += 1;
                    let mut in_class = false;
                    while j < n {
                        let c = b[j];
                        if c == b'\\' {
                            j += 2;
                            continue;
                        }
                        if c == b'[' {
                            in_class = true;
                        } else if c == b']' {
                            in_class = false;
                        } else if c == b'/' && !in_class {
                            j += 1;
                            break;
                        }
                        j += 1;
                    }
                    continue;
                }
            }
            match ch {
                b'(' => depth_p += 1,
                b')' => depth_p = depth_p.saturating_sub(1),
                b'[' => depth_b += 1,
                b']' => depth_b = depth_b.saturating_sub(1),
                b'{' => {
                    if depth_p == 0 && depth_b == 0 && depth_c == 0 {
                        return (i, j);
                    }
                    depth_c += 1;
                }
                b'}' => depth_c = depth_c.saturating_sub(1),
                b'=' if j + 1 < n
                    && b[j + 1] == b'>'
                    && depth_p == 0
                    && depth_b == 0
                    && depth_c == 0 =>
                {
                    return (i, j);
                }
                b';' if depth_p == 0 && depth_b == 0 && depth_c == 0 => {
                    return (i, j);
                }
                _ => {}
            }
            j += 1;
        }
    }
    (last, lines[last].len())
}

fn scan_py_signature(lines: &[String], start: usize, last: usize) -> (usize, usize) {
    let mut depth_p = 0usize;
    let mut depth_b = 0usize;
    let mut depth_c = 0usize;
    let mut in_triple: Option<&'static [u8]> = None;
    for (i, line) in lines.iter().enumerate().take(last + 1).skip(start) {
        let b = line.as_bytes();
        let n = b.len();
        let mut j = 0usize;
        while j < n {
            if let Some(delim) = in_triple {
                if b[j] == b'\\' {
                    j += 2;
                    continue;
                }
                if b[j..].starts_with(delim) {
                    in_triple = None;
                    j += 3;
                    continue;
                }
                j += 1;
                continue;
            }
            let ch = b[j];
            if (ch == b'\'' || ch == b'"') && j + 3 <= n {
                let d: &'static [u8] = if ch == b'\'' && &b[j..j + 3] == b"'''" {
                    b"'''"
                } else if ch == b'"' && &b[j..j + 3] == b"\"\"\"" {
                    b"\"\"\""
                } else {
                    b""
                };
                if !d.is_empty() {
                    in_triple = Some(d);
                    j += 3;
                    continue;
                }
            }
            if ch == b'\'' || ch == b'"' {
                j += 1;
                while j < n {
                    if b[j] == b'\\' {
                        j += 2;
                        continue;
                    }
                    if b[j] == ch {
                        j += 1;
                        break;
                    }
                    j += 1;
                }
                continue;
            }
            if ch == b'#' {
                break;
            }
            match ch {
                b'(' => depth_p += 1,
                b')' => depth_p = depth_p.saturating_sub(1),
                b'[' => depth_b += 1,
                b']' => depth_b = depth_b.saturating_sub(1),
                b'{' => depth_c += 1,
                b'}' => depth_c = depth_c.saturating_sub(1),
                b':' if depth_p == 0 && depth_b == 0 && depth_c == 0 => return (i, j),
                _ => {}
            }
            j += 1;
        }
    }
    (last, lines[last].len())
}

fn scan_rs_signature(lines: &[String], start: usize, last: usize) -> (usize, usize) {
    let mut depth_p = 0usize;
    let mut depth_b = 0usize;
    let mut depth_c = 0usize;
    let mut block_depth = 0usize;
    let mut in_raw: Option<usize> = None;
    for (i, line) in lines.iter().enumerate().take(last + 1).skip(start) {
        let b = line.as_bytes();
        let n = b.len();
        let mut j = 0usize;
        while j < n {
            if block_depth > 0 {
                if j + 1 < n && b[j] == b'/' && b[j + 1] == b'*' {
                    block_depth += 1;
                    j += 2;
                    continue;
                }
                if j + 1 < n && b[j] == b'*' && b[j + 1] == b'/' {
                    block_depth -= 1;
                    j += 2;
                    continue;
                }
                j += 1;
                continue;
            }
            if let Some(hashes) = in_raw {
                let closer = format!("\"{}", "#".repeat(hashes));
                if let Some(k) = line[j..].find(&closer) {
                    in_raw = None;
                    j += k + closer.len();
                    continue;
                }
                break;
            }
            let ch = b[j];
            if ch == b'/' && j + 1 < n && b[j + 1] == b'/' {
                break;
            }
            if ch == b'/' && j + 1 < n && b[j + 1] == b'*' {
                block_depth = 1;
                j += 2;
                continue;
            }
            if let Some((start_c, hashes)) = rs_raw_start(b, j) {
                let closer = format!("\"{}", "#".repeat(hashes));
                if let Some(k) = line[start_c..].find(&closer) {
                    j = start_c + k + closer.len();
                    continue;
                }
                in_raw = Some(hashes);
                break;
            }
            if ch == b'"' {
                j += 1;
                while j < n {
                    if b[j] == b'\\' {
                        j += 2;
                        continue;
                    }
                    if b[j] == b'"' {
                        j += 1;
                        break;
                    }
                    j += 1;
                }
                continue;
            }
            if ch == b'\'' {
                j = rs_char_end(b, j).unwrap_or(j + 1);
                continue;
            }
            match ch {
                b'(' => depth_p += 1,
                b')' => depth_p = depth_p.saturating_sub(1),
                b'[' => depth_b += 1,
                b']' => depth_b = depth_b.saturating_sub(1),
                b'{' => {
                    if depth_p == 0 && depth_b == 0 && depth_c == 0 {
                        return (i, j);
                    }
                    depth_c += 1;
                }
                b'}' => depth_c = depth_c.saturating_sub(1),
                b';' if depth_p == 0 && depth_b == 0 && depth_c == 0 => return (i, j),
                _ => {}
            }
            j += 1;
        }
    }
    (last, lines[last].len())
}
