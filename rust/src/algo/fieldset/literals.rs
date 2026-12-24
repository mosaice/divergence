//! 字面量词法扫描器：从源码单元行集合里提取 `num:...` / `str:...`（全程字节切片，UTF-8 安全）。

use std::collections::BTreeSet;
use std::sync::LazyLock;

use regex::Regex;

use crate::langs::{self, is_common_literal, normalize_number, rs_char_end, rs_raw_start};

#[allow(clippy::expect_used)] // 静态编译期常量正则
fn num_regex() -> &'static Regex {
    static RE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(
            r"^(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|(?:\d[\d_]*(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?)",
        )
        .expect("valid number regex")
    });
    &RE
}

#[allow(clippy::expect_used)] // 由内置 spec 生成的静态常量正则
fn rs_suffix_regex() -> &'static Regex {
    static RE: LazyLock<Regex> = LazyLock::new(|| {
        let alts: Vec<String> = langs::languages_spec()
            .rs_num_suffixes
            .iter()
            .map(|s| regex::escape(s))
            .collect();
        Regex::new(&format!(r"^(?:_?(?:{}))\b", alts.join("|"))).expect("valid suffix regex")
    });
    &RE
}

fn unescape_char(c: u8) -> u8 {
    match c {
        b'n' => b'\n',
        b't' => b'\t',
        b'r' => b'\r',
        b'\\' => b'\\',
        b'\'' => b'\'',
        b'"' => b'"',
        other => other,
    }
}

fn is_ident_byte(b: u8) -> bool {
    b.is_ascii_alphanumeric() || b == b'_' || b == b'$'
}

fn push_str_literal(s: &str, out: &mut BTreeSet<String>) {
    if !s.is_empty() && s.chars().count() <= 120 && !is_common_literal(s) {
        out.insert(format!("str:{s}"));
    }
}

#[derive(Default)]
struct LexState {
    in_block: bool,
    block_depth: usize,
    in_template: bool,
    in_triple: Option<&'static [u8]>,
    in_raw_hashes: Option<usize>,
    raw_buf: Vec<String>,
    attr_depth: usize,
}

impl LexState {
    /// 处理跨行态续行，返回 `Some(next_j)` 继续扫本行，或 `None` 整行已消费。
    fn resume_multiline(&mut self, line: &str, out: &mut BTreeSet<String>) -> Option<usize> {
        let bytes = line.as_bytes();
        let mut j = 0usize;

        if let Some(hashes) = self.in_raw_hashes {
            let closer = format!("\"{}", "#".repeat(hashes));
            if let Some(k) = line.find(&closer) {
                self.raw_buf.push(line[..k].to_string());
                push_str_literal(&self.raw_buf.join("\n"), out);
                self.raw_buf.clear();
                self.in_raw_hashes = None;
                j = k + closer.len();
            } else {
                self.raw_buf.push(line.to_string());
                return None;
            }
        }

        if let Some(delim) = self.in_triple {
            let k = find_delim(bytes, 0, delim)?;
            j = k + 3;
            self.in_triple = None;
        }

        if self.in_template {
            let k = find_byte_unescaped(bytes, 0, b'`')?;
            self.in_template = false;
            j = k + 1;
        }

        Some(j)
    }

    /// 跳过 Rust 属性、嵌套块注释与普通块注释；命中时返回 `true`（或 `None` 表示整行结束）。
    fn step_comment_or_attr(&mut self, line: &str, j: &mut usize, rust: bool) -> bool {
        let bytes = line.as_bytes();
        let ch = bytes[*j];
        if rust && self.attr_depth > 0 {
            if ch == b'[' {
                self.attr_depth += 1;
            } else if ch == b']' {
                self.attr_depth -= 1;
            }
            *j += 1;
            return true;
        }
        if rust && self.block_depth > 0 {
            if *j + 1 < bytes.len() && ch == b'/' && bytes[*j + 1] == b'*' {
                self.block_depth += 1;
                *j += 2;
            } else if *j + 1 < bytes.len() && ch == b'*' && bytes[*j + 1] == b'/' {
                self.block_depth -= 1;
                *j += 2;
            } else {
                *j += 1;
            }
            return true;
        }
        if self.in_block {
            if let Some(k) = line[*j..].find("*/") {
                self.in_block = false;
                *j += k + 2;
            } else {
                *j = bytes.len();
            }
            return true;
        }
        false
    }
}

fn find_delim(bytes: &[u8], start: usize, delim: &[u8]) -> Option<usize> {
    let mut k = start;
    while k < bytes.len() {
        if bytes[k] == b'\\' {
            k += 2;
            continue;
        }
        if bytes[k..].starts_with(delim) {
            return Some(k);
        }
        k += 1;
    }
    None
}

fn find_byte_unescaped(bytes: &[u8], start: usize, target: u8) -> Option<usize> {
    let mut k = start;
    while k < bytes.len() {
        if bytes[k] == b'\\' {
            k += 2;
            continue;
        }
        if bytes[k] == target {
            return Some(k);
        }
        k += 1;
    }
    None
}

fn skip_js_regex(bytes: &[u8], j: &mut usize) -> bool {
    let spec = langs::languages_spec();
    let mut k = *j;
    while k > 0 && matches!(bytes[k - 1], b' ' | b'\t') {
        k -= 1;
    }
    if k > 0 && !spec.regex_prev.contains(&bytes[k - 1]) {
        return false;
    }
    *j += 1;
    let mut in_class = false;
    let mut closed = false;
    while *j < bytes.len() {
        let c = bytes[*j];
        if c == b'\\' {
            *j += 2;
            continue;
        }
        if c == b'[' {
            in_class = true;
        } else if c == b']' {
            in_class = false;
        } else if c == b'/' && !in_class {
            closed = true;
            *j += 1;
            break;
        }
        *j += 1;
    }
    if closed {
        while *j < bytes.len() && bytes[*j].is_ascii_alphabetic() {
            *j += 1;
        }
    }
    true
}

fn scan_quoted_string(bytes: &[u8], j: &mut usize, out: &mut BTreeSet<String>) {
    let quote = bytes[*j];
    *j += 1;
    let mut buf = Vec::new();
    while *j < bytes.len() {
        let c = bytes[*j];
        if c == b'\\' {
            if *j + 1 < bytes.len() {
                buf.push(unescape_char(bytes[*j + 1]));
            }
            *j += 2;
            continue;
        }
        if c == quote {
            *j += 1;
            break;
        }
        buf.push(c);
        *j += 1;
    }
    if let Ok(s) = String::from_utf8(buf) {
        push_str_literal(&s, out);
    }
}

fn scan_number(line: &str, j: &mut usize, rust: bool, out: &mut BTreeSet<String>) -> bool {
    let bytes = line.as_bytes();
    let n = bytes.len();
    let ch = bytes[*j];
    let is_dot_num = ch == b'.'
        && *j + 1 < n
        && bytes[*j + 1].is_ascii_digit()
        && (*j == 0 || !is_ident_byte(bytes[*j - 1]));
    let is_neg_num = ch == b'-'
        && *j + 1 < n
        && (bytes[*j + 1].is_ascii_digit()
            || (bytes[*j + 1] == b'.' && *j + 2 < n && bytes[*j + 2].is_ascii_digit()));
    if !(ch.is_ascii_digit() || is_dot_num || is_neg_num) {
        return false;
    }

    let spec = langs::languages_spec();
    let start_j = *j;
    let mut neg = false;
    if ch == b'-' {
        let mut k = *j;
        while k > 0 && matches!(bytes[k - 1], b' ' | b'\t') {
            k -= 1;
        }
        let mut ok = k == 0 || spec.regex_prev.contains(&bytes[k - 1]);
        if !ok && bytes[k - 1].is_ascii_alphabetic() {
            let mut w = k;
            while w > 0 && is_ident_byte(bytes[w - 1]) {
                w -= 1;
            }
            if let Ok(kw) = std::str::from_utf8(&bytes[w..k]) {
                ok = spec.sign_keywords.contains(kw);
            }
        }
        if !ok {
            *j += 1;
            return true;
        }
        neg = true;
        *j += 1;
    }
    let prev_is_range = rust && *j >= 2 && &bytes[*j - 2..*j] == b"..";
    if *j > 0
        && start_j == *j
        && !prev_is_range
        && (bytes[*j - 1].is_ascii_alphanumeric() || bytes[*j - 1] == b'_' || bytes[*j - 1] == b'.')
    {
        *j += 1;
        return true;
    }
    if let Some(m) = num_regex().find(&line[*j..]) {
        if let Some(val) = normalize_number(m.as_str()) {
            if !is_common_literal(&val) {
                let prefix = if neg && val != "0" { "-" } else { "" };
                out.insert(format!("num:{prefix}{val}"));
            }
        }
        *j += m.end();
        if rust {
            if let Some(sm) = rs_suffix_regex().find(&line[*j..]) {
                *j += sm.end();
            }
        }
        return true;
    }
    *j += 1;
    true
}

fn scan_rust_prefix(
    state: &mut LexState,
    line: &str,
    j: &mut usize,
    out: &mut BTreeSet<String>,
) -> bool {
    let bytes = line.as_bytes();
    let ch = bytes[*j];
    if ch == b'#'
        && *j + 1 < bytes.len()
        && (bytes[*j + 1] == b'['
            || (bytes[*j + 1] == b'!' && *j + 2 < bytes.len() && bytes[*j + 2] == b'['))
    {
        state.attr_depth = 1;
        *j += if bytes[*j + 1] == b'[' { 2 } else { 3 };
        return true;
    }
    if let Some((start_content, hashes)) = rs_raw_start(bytes, *j) {
        let closer = format!("\"{}", "#".repeat(hashes));
        if let Some(rel_k) = line[start_content..].find(&closer) {
            push_str_literal(&line[start_content..start_content + rel_k], out);
            *j = start_content + rel_k + closer.len();
        } else {
            state.in_raw_hashes = Some(hashes);
            state.raw_buf = vec![line[start_content..].to_string()];
            *j = bytes.len();
        }
        return true;
    }
    if ch == b'\'' {
        *j = rs_char_end(bytes, *j).unwrap_or(*j + 1);
        return true;
    }
    false
}

/// 从一个单元源码行集合里提取 `num:...` / `str:...` 字面量集合。
pub fn literal_tokens(lines: &[String], hash_comments: bool, rust: bool) -> BTreeSet<String> {
    let mut out = BTreeSet::new();
    let mut state = LexState::default();

    for line in lines {
        let Some(mut j) = state.resume_multiline(line, &mut out) else {
            continue;
        };
        let bytes = line.as_bytes();
        let n = bytes.len();
        while j < n {
            if state.step_comment_or_attr(line, &mut j, rust) {
                continue;
            }
            let ch = bytes[j];
            if !hash_comments && ch == b'/' && j + 1 < n && bytes[j + 1] == b'/' {
                break;
            }
            if !hash_comments && ch == b'/' && j + 1 < n && bytes[j + 1] == b'*' {
                if rust {
                    state.block_depth = 1;
                } else {
                    state.in_block = true;
                }
                j += 2;
                continue;
            }
            if !hash_comments && !rust && ch == b'/' && skip_js_regex(bytes, &mut j) {
                continue;
            }
            if rust && scan_rust_prefix(&mut state, line, &mut j, &mut out) {
                continue;
            }
            if ch == b'#' {
                if hash_comments {
                    break;
                }
                j += 1;
                continue;
            }
            if hash_comments && (ch == b'\'' || ch == b'"') && j + 3 <= n {
                let delim: &'static [u8] = if &bytes[j..j + 3] == b"'''" {
                    b"'''"
                } else if &bytes[j..j + 3] == b"\"\"\"" {
                    b"\"\"\""
                } else {
                    b""
                };
                if !delim.is_empty() {
                    if let Some(k) = find_delim(bytes, j + 3, delim) {
                        j = k + 3;
                        continue;
                    }
                    state.in_triple = Some(delim);
                    break;
                }
            }
            if ch == b'\'' || ch == b'"' {
                scan_quoted_string(bytes, &mut j, &mut out);
                continue;
            }
            if ch == b'`' && !rust {
                if let Some(k) = find_byte_unescaped(bytes, j + 1, b'`') {
                    j = k + 1;
                    continue;
                }
                state.in_template = true;
                break;
            }
            if scan_number(line, &mut j, rust, &mut out) {
                continue;
            }
            j += 1;
        }
    }
    out
}
