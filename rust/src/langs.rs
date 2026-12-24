//! 跨语言规范数据与字节级纯词法内核（编译期嵌入 `spec/languages.json` 与 `spec/ast_ir.json`）。

use std::collections::{BTreeMap, BTreeSet};
use std::path::Path;
use std::sync::LazyLock;

use serde::Deserialize;

const LANGUAGES_JSON: &str = include_str!("../../src/divergence/spec/languages.json");
const AST_IR_JSON: &str = include_str!("../../src/divergence/spec/ast_ir.json");

#[derive(Debug, Clone, Deserialize)]
pub struct LanguageEntry {
    pub extensions: Vec<String>,
    pub ast_ext_lang: BTreeMap<String, String>,
    pub hash_comments: bool,
    pub rust_lex: bool,
    pub regex_literals: bool,
    pub num_suffixes: Vec<String>,
}

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct LangFlags {
    pub hash_comments: bool,
    pub rust_lex: bool,
    pub regex_literals: bool,
}

#[derive(Debug, Clone, Deserialize)]
struct RawLanguagesSpec {
    fence_lang: BTreeMap<String, String>,
    languages: BTreeMap<String, LanguageEntry>,
    common_literals: Vec<String>,
    common_impl_bases: Vec<String>,
    regex_prev: String,
    sign_keywords: Vec<String>,
}

#[derive(Debug, Clone)]
pub struct LanguagesSpec {
    pub fence_lang: BTreeMap<String, String>,
    pub languages: BTreeMap<String, LanguageEntry>,
    pub ast_ext_lang: BTreeMap<String, String>,
    pub ext_flags: BTreeMap<String, LangFlags>,
    pub common_literals: BTreeSet<String>,
    pub common_impl_bases: BTreeSet<String>,
    pub regex_prev: BTreeSet<u8>,
    pub sign_keywords: BTreeSet<String>,
    pub rs_num_suffixes: Vec<String>,
}

#[derive(Debug, Clone, Deserialize)]
struct RawAstIrSpec {
    non_rule_calls: Vec<String>,
    skip_keys: Vec<String>,
    ts_canon: BTreeMap<String, String>,
    ts_func_nodes: Vec<String>,
    ts_branch_nodes: Vec<String>,
    ts_ident_nodes: Vec<String>,
    ts_num_nodes: Vec<String>,
    ts_str_nodes: Vec<String>,
    ts_js_cmp_ops: Vec<String>,
    ts_js_arith_ops: Vec<String>,
}

#[derive(Debug, Clone)]
pub struct AstIrSpec {
    pub non_rule_calls: BTreeSet<String>,
    pub skip_keys: BTreeSet<String>,
    pub ts_canon: BTreeMap<String, String>,
    pub ts_func_nodes: BTreeSet<String>,
    pub ts_branch_nodes: BTreeSet<String>,
    pub ts_ident_nodes: BTreeSet<String>,
    pub ts_num_nodes: BTreeSet<String>,
    pub ts_str_nodes: BTreeSet<String>,
    pub ts_js_cmp_ops: BTreeSet<String>,
    pub ts_js_arith_ops: BTreeSet<String>,
}

#[allow(clippy::expect_used)] // 编译期嵌入的静态 JSON
static LANG_SPEC: LazyLock<LanguagesSpec> = LazyLock::new(|| {
    let raw: RawLanguagesSpec = serde_json::from_str(LANGUAGES_JSON)
        .expect("embedded spec/languages.json must be valid JSON");
    let mut ast_ext_lang = BTreeMap::new();
    let mut ext_flags = BTreeMap::new();
    for entry in raw.languages.values() {
        for (k, v) in &entry.ast_ext_lang {
            ast_ext_lang.insert(k.clone(), v.clone());
        }
        let flags = LangFlags {
            hash_comments: entry.hash_comments,
            rust_lex: entry.rust_lex,
            regex_literals: entry.regex_literals,
        };
        for ext in &entry.extensions {
            ext_flags.insert(ext.to_ascii_lowercase(), flags);
        }
    }
    let rs_num_suffixes = raw
        .languages
        .get("rs")
        .map(|l| l.num_suffixes.clone())
        .unwrap_or_default();
    LanguagesSpec {
        fence_lang: raw.fence_lang,
        languages: raw.languages,
        ast_ext_lang,
        ext_flags,
        common_literals: raw.common_literals.into_iter().collect(),
        common_impl_bases: raw.common_impl_bases.into_iter().collect(),
        regex_prev: raw.regex_prev.into_bytes().into_iter().collect(),
        sign_keywords: raw.sign_keywords.into_iter().collect(),
        rs_num_suffixes,
    }
});

#[allow(clippy::expect_used)] // 编译期嵌入的静态 JSON
static AST_IR: LazyLock<AstIrSpec> = LazyLock::new(|| {
    let raw: RawAstIrSpec =
        serde_json::from_str(AST_IR_JSON).expect("embedded spec/ast_ir.json must be valid JSON");
    AstIrSpec {
        non_rule_calls: raw.non_rule_calls.into_iter().collect(),
        skip_keys: raw.skip_keys.into_iter().collect(),
        ts_canon: raw.ts_canon,
        ts_func_nodes: raw.ts_func_nodes.into_iter().collect(),
        ts_branch_nodes: raw.ts_branch_nodes.into_iter().collect(),
        ts_ident_nodes: raw.ts_ident_nodes.into_iter().collect(),
        ts_num_nodes: raw.ts_num_nodes.into_iter().collect(),
        ts_str_nodes: raw.ts_str_nodes.into_iter().collect(),
        ts_js_cmp_ops: raw.ts_js_cmp_ops.into_iter().collect(),
        ts_js_arith_ops: raw.ts_js_arith_ops.into_iter().collect(),
    }
});

pub fn languages_spec() -> &'static LanguagesSpec {
    &LANG_SPEC
}

pub fn ast_ir() -> &'static AstIrSpec {
    &AST_IR
}

/// 相对路径 -> Markdown 代码块语言标注（未知扩展名返回 `""`）。
pub fn fence_lang(path: &str) -> &'static str {
    let ext = Path::new(path)
        .extension()
        .and_then(|e| e.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();
    languages_spec()
        .fence_lang
        .get(&ext)
        .map_or("", String::as_str)
}

/// 语言 ID（`"py"` / `"ts"` / `"rs"`）-> 扩展名列表（如 `[".py", ".pyi"]`）。
pub fn extensions_for(lang_id: &str) -> Option<&'static [String]> {
    languages_spec()
        .languages
        .get(lang_id)
        .map(|l| l.extensions.as_slice())
}

/// 按路径扩展名返回词法开关。
pub fn lang_flags(path: &str) -> LangFlags {
    let ext = Path::new(path)
        .extension()
        .and_then(|e| e.to_str())
        .map(|s| format!(".{}", s.to_ascii_lowercase()))
        .unwrap_or_default();
    languages_spec()
        .ext_flags
        .get(&ext)
        .copied()
        .unwrap_or_default()
}

pub fn is_common_literal(val: &str) -> bool {
    languages_spec()
        .common_literals
        .contains(&val.to_ascii_lowercase())
}

pub fn is_common_impl_base(sym: &str) -> bool {
    languages_spec()
        .common_impl_bases
        .iter()
        .any(|suf| sym.ends_with(suf.as_str()))
}

/// 从字节偏移 `j` 识别 Rust 原始字符串起点 `r"`/`r#"`/`br"`/`br#"`。
///
/// 返回 `(content_start_byte, hash_count)`；非原始字符串起点返回 `None`。
/// 全程字节切片操作，对任意 UTF-8 多字节文本都不会 panic。
pub fn rs_raw_start(line: &[u8], j: usize) -> Option<(usize, usize)> {
    let n = line.len();
    if j >= n {
        return None;
    }
    let mut k = j;
    if line[k] == b'b' && k + 1 < n && line[k + 1] == b'r' {
        k += 2;
    } else if line[k] == b'r' {
        k += 1;
    } else {
        return None;
    }
    if j > 0 {
        let prev_is_ident = match std::str::from_utf8(&line[..j]) {
            Ok(prefix) => prefix
                .chars()
                .next_back()
                .is_some_and(|ch| ch.is_alphanumeric() || ch == '_'),
            Err(_) => line[j - 1].is_ascii_alphanumeric() || line[j - 1] == b'_',
        };
        if prev_is_ident {
            return None;
        }
    }
    let mut hashes = 0usize;
    while k < n && line[k] == b'#' {
        hashes += 1;
        k += 1;
    }
    if k < n && line[k] == b'"' {
        Some((k + 1, hashes))
    } else {
        None
    }
}

/// 若 `line[j]` 是 Rust 字符字面量（如 `'a'`/`'\''`/`'\n'`/`'\u{...}'`），返回收尾引号后字节位置。
/// 生命周期（如 `'a` / `'static`）返回 `None`。
pub fn rs_char_end(line: &[u8], j: usize) -> Option<usize> {
    let n = line.len();
    if j >= n || line[j] != b'\'' {
        return None;
    }
    if j + 1 < n && line[j + 1] == b'\\' {
        // 从 j + 3 起找收尾单引号，避免把 '\'' 的被转义单引号误当成结束；
        // 遇到空白字符则提前终止，避免畸形 '\x + 'a' 跨表达式吞引号。
        let mut k = j + 3;
        let limit = j + 12;
        while k < n && k <= limit {
            let b = line[k];
            if b == b'\'' {
                return Some(k + 1);
            }
            if matches!(b, b' ' | b'\t' | b'\r' | b'\n') {
                return None;
            }
            k += 1;
        }
        return None;
    }
    // 普通单字节字符 `'a'` 或多字节 UTF-8 字符 `'中'`
    let rest = std::str::from_utf8(&line[j + 1..]).ok()?;
    let ch = rest.chars().next()?;
    let end = j + 1 + ch.len_utf8();
    if end < n && line[end] == b'\'' {
        Some(end + 1)
    } else {
        None
    }
}

/// 剥离下划线与 Rust 数值类型后缀（例如 `0.13_f64` -> `0.13`，裸 `f64` 原样返回）。
///
/// 对带进制前缀（`0x`/`0b`/`0o`）的字面量跳过浮点后缀 `f32`/`f64`，
/// 避免十六进制数 `0x1f32` / `0xaf64` 被误剥为 `0x1` / `0xa`。
pub fn strip_num_suffix(raw: &str) -> String {
    let s: String = raw.chars().filter(|&c| c != '_').collect();
    let low = s.to_ascii_lowercase();
    let body = low
        .strip_prefix('-')
        .or_else(|| low.strip_prefix('+'))
        .unwrap_or(&low);
    let is_radix = body.starts_with("0x") || body.starts_with("0b") || body.starts_with("0o");
    for suf in &languages_spec().rs_num_suffixes {
        if is_radix && (suf == "f32" || suf == "f64") {
            continue;
        }
        if low.ends_with(suf.as_str()) && s.len() > suf.len() {
            return s[..s.len() - suf.len()].to_string();
        }
    }
    s
}

/// 解析整数（支持 `0x`/`0b`/`0o`、下划线、Rust 数值后缀与 `i64::MIN`）。
pub fn parse_number_i64(tok: &str) -> Option<i64> {
    let s = strip_num_suffix(tok);
    let (neg, body) = match s.strip_prefix('-') {
        Some(rest) => (true, rest),
        None => (false, s.strip_prefix('+').unwrap_or(&s)),
    };
    let mag = if let Some(hex) = body.strip_prefix("0x").or_else(|| body.strip_prefix("0X")) {
        u64::from_str_radix(hex, 16).ok()?
    } else if let Some(bin) = body.strip_prefix("0b").or_else(|| body.strip_prefix("0B")) {
        u64::from_str_radix(bin, 2).ok()?
    } else if let Some(oct) = body.strip_prefix("0o").or_else(|| body.strip_prefix("0O")) {
        u64::from_str_radix(oct, 8).ok()?
    } else {
        body.parse::<u64>().ok()?
    };
    if neg {
        let min_mag = (i64::MAX as u64) + 1;
        if mag == min_mag {
            Some(i64::MIN)
        } else if mag <= i64::MAX as u64 {
            Some(-(mag as i64))
        } else {
            None
        }
    } else {
        i64::try_from(mag).ok()
    }
}

/// 解析浮点数（支持 `0x`/`0b`/`0o`、下划线、Rust 数值后缀与科学计数法）；拒绝 `NaN`/`Inf`。
pub fn parse_number_f64(tok: &str) -> Option<f64> {
    let s = strip_num_suffix(tok);
    let low = s.to_ascii_lowercase();
    let val = if low.starts_with("0x")
        || low.starts_with("0b")
        || low.starts_with("0o")
        || low.starts_with("-0x")
        || low.starts_with("-0b")
        || low.starts_with("-0o")
        || low.starts_with("+0x")
        || low.starts_with("+0b")
        || low.starts_with("+0o")
    {
        parse_number_i64(&s)? as f64
    } else {
        s.parse::<f64>().ok()?
    };
    if val.is_finite() {
        Some(if val == 0.0 { 0.0 } else { val })
    } else {
        None
    }
}

/// 规范化数值字符串：整数返回规范十进制，浮点去掉多余尾零，拒绝 `NaN`/`Inf`。
pub fn normalize_number(tok: &str) -> Option<String> {
    if let Some(i) = parse_number_i64(tok) {
        return Some(i.to_string());
    }
    let f = parse_number_f64(tok)?;
    let raw = format!("{f}");
    if raw.contains('.') {
        let trimmed = raw.trim_end_matches('0').trim_end_matches('.');
        Some(trimmed.to_string())
    } else {
        Some(raw)
    }
}
