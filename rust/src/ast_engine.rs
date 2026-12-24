//! 静态编译跨语言 Tree-sitter AST 结构特征提取引擎。
//!
//! 特点：
//! - `tree-sitter` 与 Python/TS/TSX/JS/Rust grammar 全部静态编进单二进制，零运行时外部依赖；
//! - `thread_local!` 解析器池：配合 `rayon` 多核并行零锁竞争；
//! - 规则表直接复用 `langs::ast_ir()`（编译期嵌入 `spec/ast_ir.json`）。

use std::cell::RefCell;
use std::collections::{BTreeSet, HashMap};
use std::path::Path;
use std::sync::{Arc, RwLock};

use tree_sitter::{Node, Parser};

use crate::langs::{ast_ir, parse_number_f64, rs_raw_start};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum LangKind {
    Python,
    TypeScript,
    Tsx,
    JavaScript,
    Rust,
}

impl LangKind {
    pub fn from_path(path: &str) -> Option<Self> {
        let ext = Path::new(path)
            .extension()
            .and_then(|e| e.to_str())?
            .to_ascii_lowercase();
        match ext.as_str() {
            "py" | "pyi" => Some(Self::Python),
            "ts" => Some(Self::TypeScript),
            "tsx" => Some(Self::Tsx),
            "js" | "jsx" | "mjs" | "cjs" => Some(Self::JavaScript),
            "rs" => Some(Self::Rust),
            _ => None,
        }
    }

    fn language(self) -> tree_sitter::Language {
        match self {
            Self::Python => tree_sitter_python::LANGUAGE.into(),
            Self::TypeScript => tree_sitter_typescript::LANGUAGE_TYPESCRIPT.into(),
            Self::Tsx => tree_sitter_typescript::LANGUAGE_TSX.into(),
            Self::JavaScript => tree_sitter_javascript::LANGUAGE.into(),
            Self::Rust => tree_sitter_rust::LANGUAGE.into(),
        }
    }
}

thread_local! {
    static PARSERS: RefCell<HashMap<LangKind, Parser>> = RefCell::new(HashMap::new());
}

#[derive(Debug, Clone)]
pub struct AstFeat {
    pub branches: u32,
    pub compares: u32,
    pub binops: u32,
    pub cli_calls: u32,
    pub stmt_count: u32,
    pub has_rule_logic: bool,
    pub dec_syms: BTreeSet<String>,
    /// 归一化 `-0.0 -> +0.0` 后的 `f64::to_bits()`，避免浮点 Eq/Hash 陷阱并保持完全确定性。
    pub dec_nums: BTreeSet<u64>,
    pub dec_strs: BTreeSet<String>,
    pub write_keys: BTreeSet<String>,
    pub read_keys: BTreeSet<String>,
    pub skel: BTreeSet<(String, String)>,
}

#[derive(Debug, Clone)]
pub struct ParsedFunc {
    pub name: String,
    /// 1 基起始行
    pub start: u32,
    /// 1 基结束行
    pub end: u32,
    pub feat: AstFeat,
}

#[derive(Debug, Clone, Default)]
pub struct PairAstMetrics {
    pub dec_shared: usize,
    pub skel_sim: f64,
    pub num_diff: bool,
    pub diff_nums: Vec<f64>,
}

fn unquote(s: &str) -> &str {
    let s = s.trim();
    for q in ["\"\"\"", "'''", "\"", "'", "`"] {
        if s.len() >= 2 * q.len() && s.starts_with(q) && s.ends_with(q) {
            return &s[q.len()..s.len() - q.len()];
        }
    }
    s
}

fn str_literal(node: Node<'_>, data: &[u8]) -> Option<String> {
    let ir = ast_ir();
    if !ir.ts_str_nodes.contains(node.kind()) {
        return None;
    }
    let mut cursor = node.walk();
    for ch in node.children(&mut cursor) {
        if ch.kind() == "interpolation" {
            return None;
        }
    }
    let raw = std::str::from_utf8(&data[node.start_byte()..node.end_byte()])
        .ok()?
        .trim();
    if node.kind() == "raw_string_literal" {
        let (content_start, hashes) = rs_raw_start(raw.as_bytes(), 0)?;
        let end = raw.len().checked_sub(hashes + 1)?;
        if end >= content_start {
            return Some(raw[content_start..end].to_string());
        }
        return None;
    }
    let mut i = 0usize;
    let bytes = raw.as_bytes();
    while i < bytes.len()
        && matches!(
            bytes[i],
            b'r' | b'R' | b'u' | b'U' | b'f' | b'F' | b'b' | b'B'
        )
    {
        if matches!(bytes[i], b'f' | b'F' | b'b' | b'B') {
            return None;
        }
        i += 1;
    }
    Some(unquote(&raw[i..]).to_string())
}

fn node_text<'a>(node: Node<'_>, data: &'a [u8]) -> &'a str {
    std::str::from_utf8(&data[node.start_byte()..node.end_byte()]).unwrap_or("")
}

fn canon_tag(node: Node<'_>, data: &[u8]) -> Option<&'static str> {
    let ir = ast_ir();
    let kind = node.kind();
    let base = ir.ts_canon.get(kind)?;
    if kind == "binary_expression" {
        if let Some(op) = node.child_by_field_name("operator") {
            let txt = node_text(op, data).trim();
            if ir.ts_js_cmp_ops.contains(txt) {
                return Some("CMP");
            }
            if ir.ts_js_arith_ops.contains(txt) {
                return Some("BIN");
            }
        }
    }
    Some(base.as_str())
}

fn extract_key_name(node: Node<'_>, data: &[u8], kind: LangKind) -> Option<String> {
    let ir = ast_ir();
    match node.kind() {
        "attribute" | "member_expression" | "field_expression" => {
            let mut cursor = node.walk();
            let last_ident = node
                .children(&mut cursor)
                .filter(|ch| ir.ts_ident_nodes.contains(ch.kind()))
                .last()?;
            let name = node_text(last_ident, data);
            if name.len() >= 2 && !ir.skip_keys.contains(name) {
                return Some(name.to_string());
            }
        }
        "subscript" | "subscript_expression" | "index_expression" => {
            let idx = node
                .child_by_field_name("subscript")
                .or_else(|| node.child_by_field_name("index"))?;
            let val = str_literal(idx, data)?;
            let trimmed = val.trim();
            if trimmed.len() >= 2 && !ir.skip_keys.contains(trimmed) {
                return Some(trimmed.to_string());
            }
            let _ = kind;
        }
        _ => {}
    }
    None
}

fn collect_decision(expr: Node<'_>, data: &[u8], feat: &mut AstFeat) {
    let ir = ast_ir();
    let mut stack = vec![expr];
    while let Some(cur) = stack.pop() {
        let kind = cur.kind();
        if ir.ts_ident_nodes.contains(kind) {
            let txt = node_text(cur, data);
            if !txt.is_empty() {
                feat.dec_syms.insert(txt.to_string());
            }
        } else if ir.ts_num_nodes.contains(kind) {
            if let Some(num) = parse_number_f64(node_text(cur, data)) {
                let norm = if num == 0.0 { 0.0 } else { num };
                feat.dec_nums.insert(norm.to_bits());
            }
        } else if ir.ts_str_nodes.contains(kind) {
            if let Some(val) = str_literal(cur, data) {
                if val.trim().len() >= 2 {
                    feat.dec_strs.insert(val);
                }
            }
        }
        let mut cursor = cur.walk();
        let children: Vec<Node<'_>> = cur.children(&mut cursor).collect();
        for ch in children.into_iter().rev() {
            stack.push(ch);
        }
    }
}

fn extract_node(func_node: Node<'_>, data: &[u8], lang: LangKind) -> AstFeat {
    let ir = ast_ir();
    let mut feat = AstFeat {
        branches: 0,
        compares: 0,
        binops: 0,
        cli_calls: 0,
        stmt_count: 0,
        has_rule_logic: false,
        dec_syms: BTreeSet::new(),
        dec_nums: BTreeSet::new(),
        dec_strs: BTreeSet::new(),
        write_keys: BTreeSet::new(),
        read_keys: BTreeSet::new(),
        skel: BTreeSet::new(),
    };

    if let Some(body) = func_node.child_by_field_name("body") {
        let mut cursor = body.walk();
        feat.stmt_count = body
            .children(&mut cursor)
            .filter(|ch| ch.is_named() && ch.kind() != "comment")
            .count() as u32;
    }

    let mut tokens: Vec<&'static str> = Vec::new();
    let mut stack = vec![func_node];
    while let Some(cur) = stack.pop() {
        let kind = cur.kind();
        if kind != "comment" && kind != "line_comment" && kind != "block_comment" {
            if let Some(tag) = canon_tag(cur, data) {
                tokens.push(tag);
            }
        }

        if ir.ts_branch_nodes.contains(kind) {
            feat.branches += 1;
            if let Some(cond) = cur.child_by_field_name("condition") {
                collect_decision(cond, data, &mut feat);
            } else if kind == "match_statement" || kind == "match_expression" {
                if let Some(subj) = cur
                    .child_by_field_name("subject")
                    .or_else(|| cur.child_by_field_name("value"))
                {
                    collect_decision(subj, data, &mut feat);
                }
            }
        }

        match kind {
            "comparison_operator" | "boolean_operator" => {
                feat.compares += 1;
            }
            "binary_operator" => {
                feat.binops += 1;
            }
            "binary_expression" => {
                if let Some(op) = cur.child_by_field_name("operator") {
                    let txt = node_text(op, data).trim();
                    if ir.ts_js_cmp_ops.contains(txt) {
                        feat.compares += 1;
                    } else if ir.ts_js_arith_ops.contains(txt) {
                        feat.binops += 1;
                    }
                }
            }
            "call" | "call_expression" => {
                if let Some(fn_node) = cur.child_by_field_name("function") {
                    let fn_name = match fn_node.kind() {
                        "attribute" | "member_expression" | "field_expression" => {
                            let mut c = fn_node.walk();
                            fn_node
                                .children(&mut c)
                                .filter(|ch| ir.ts_ident_nodes.contains(ch.kind()))
                                .last()
                                .map(|n| node_text(n, data))
                                .unwrap_or("")
                        }
                        _ => node_text(fn_node, data),
                    };
                    if ir.non_rule_calls.contains(fn_name) {
                        feat.cli_calls += 1;
                    }
                }
            }
            "assignment"
            | "augmented_assignment"
            | "assignment_expression"
            | "compound_assignment_expr" => {
                if let Some(left) = cur.child_by_field_name("left") {
                    if let Some(k) = extract_key_name(left, data, lang) {
                        feat.write_keys.insert(k);
                    }
                }
                if let Some(right) = cur.child_by_field_name("right") {
                    let mut rstack = vec![right];
                    while let Some(rn) = rstack.pop() {
                        if let Some(k) = extract_key_name(rn, data, lang) {
                            feat.read_keys.insert(k);
                        }
                        let mut c = rn.walk();
                        for ch in rn.children(&mut c) {
                            rstack.push(ch);
                        }
                    }
                }
            }
            "attribute"
            | "member_expression"
            | "field_expression"
            | "subscript"
            | "subscript_expression"
            | "index_expression" => {
                if let Some(k) = extract_key_name(cur, data, lang) {
                    feat.read_keys.insert(k);
                }
            }
            _ => {}
        }

        let mut cursor = cur.walk();
        let children: Vec<Node<'_>> = cur.children(&mut cursor).collect();
        for ch in children.into_iter().rev() {
            stack.push(ch);
        }
    }

    for pair in tokens.windows(2) {
        feat.skel.insert((pair[0].to_string(), pair[1].to_string()));
    }
    feat.has_rule_logic =
        (feat.branches >= 1 || feat.compares >= 1 || feat.binops >= 1) && feat.cli_calls < 2;
    feat
}

fn func_name_of(node: Node<'_>, data: &[u8]) -> Option<String> {
    if let Some(n) = node.child_by_field_name("name") {
        let txt = node_text(n, data).trim();
        if !txt.is_empty() {
            return Some(txt.to_string());
        }
    }
    if let Some(parent) = node.parent() {
        if matches!(parent.kind(), "variable_declarator" | "assignment") {
            if let Some(n) = parent
                .child_by_field_name("name")
                .or_else(|| parent.child_by_field_name("left"))
            {
                let txt = node_text(n, data).trim();
                if !txt.is_empty() && !txt.contains(' ') {
                    return Some(txt.to_string());
                }
            }
        }
    }
    None
}

/// 解析单个源码字节缓冲里的全部函数/闭包定义。
pub fn parse_functions(path: &str, data: &[u8]) -> Vec<ParsedFunc> {
    let Some(lang) = LangKind::from_path(path) else {
        return Vec::new();
    };
    let tree = PARSERS.with(|cell| {
        let mut map = cell.borrow_mut();
        let parser = map.entry(lang).or_insert_with(|| {
            let mut p = Parser::new();
            let _ = p.set_language(&lang.language());
            p
        });
        parser.parse(data, None)
    });
    let Some(tree) = tree else {
        return Vec::new();
    };
    let ir = ast_ir();
    let mut out = Vec::new();
    let mut stack = vec![tree.root_node()];
    while let Some(cur) = stack.pop() {
        if ir.ts_func_nodes.contains(cur.kind()) {
            let name = func_name_of(cur, data).unwrap_or_default();
            let start = (cur.start_position().row as u32) + 1;
            let end = (cur.end_position().row as u32) + 1;
            let feat = extract_node(cur, data, lang);
            out.push(ParsedFunc {
                name,
                start,
                end,
                feat,
            });
        }
        let mut cursor = cur.walk();
        let children: Vec<Node<'_>> = cur.children(&mut cursor).collect();
        for ch in children.into_iter().rev() {
            stack.push(ch);
        }
    }
    out.sort_by_key(|f| (f.start, f.end));
    out
}

/// 线程安全的文件级 AST 解析缓存。
#[derive(Default)]
pub struct AstCache {
    files: RwLock<HashMap<String, Arc<Vec<ParsedFunc>>>>,
}

impl AstCache {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn funcs_for(&self, path: &str, data: &[u8]) -> Arc<Vec<ParsedFunc>> {
        if let Ok(guard) = self.files.read() {
            if let Some(hit) = guard.get(path) {
                return Arc::clone(hit);
            }
        }
        let parsed = Arc::new(parse_functions(path, data));
        if let Ok(mut guard) = self.files.write() {
            guard.insert(path.to_string(), Arc::clone(&parsed));
        }
        parsed
    }

    pub fn extract_function(
        &self,
        path: &str,
        data: &[u8],
        start1: u32,
        end1: u32,
        name: &str,
    ) -> Option<AstFeat> {
        let funcs = self.funcs_for(path, data);
        if funcs.is_empty() {
            return None;
        }
        let mut best: Option<(i64, i64, &ParsedFunc)> = None;
        for f in funcs.iter() {
            let name_match = !name.is_empty() && f.name == name;
            let overlaps = f.start <= end1 && f.end >= start1;
            if !overlaps && !name_match {
                continue;
            }
            let dist = (f.start as i64 - start1 as i64).abs() + (f.end as i64 - end1 as i64).abs();
            let rank = if name_match { 0 } else { 1 };
            let cand = (rank, dist, f);
            let replace = match best {
                None => true,
                Some(b) => (cand.0, cand.1) < (b.0, b.1),
            };
            if replace {
                best = Some(cand);
            }
        }
        best.map(|(_, _, f)| f.feat.clone())
    }
}

pub fn pair_ast_metrics(f1: &AstFeat, f2: &AstFeat) -> PairAstMetrics {
    let dec_shared = f1.dec_syms.intersection(&f2.dec_syms).count()
        + f1.dec_nums.intersection(&f2.dec_nums).count()
        + f1.dec_strs.intersection(&f2.dec_strs).count();
    let union = f1.skel.union(&f2.skel).count();
    let skel_sim = if union > 0 {
        f1.skel.intersection(&f2.skel).count() as f64 / union as f64
    } else {
        0.0
    };
    let mut num_diff = false;
    let mut diff_nums = Vec::new();
    if !f1.dec_nums.is_empty() && !f2.dec_nums.is_empty() && f1.dec_nums != f2.dec_nums {
        num_diff = true;
        let sym_diff: BTreeSet<u64> = f1
            .dec_nums
            .symmetric_difference(&f2.dec_nums)
            .copied()
            .collect();
        let mut vals: Vec<f64> = sym_diff.into_iter().map(f64::from_bits).collect();
        vals.sort_by(|a, b| a.total_cmp(b));
        diff_nums = vals.into_iter().take(6).collect();
    }
    PairAstMetrics {
        dec_shared,
        skel_sim,
        num_diff,
        diff_nums,
    }
}

/// 组内是否存在明显的「写方 → 读方」生产者-消费者关系。
pub fn group_producer_consumer(feats: &[&AstFeat]) -> bool {
    if feats.len() < 2 {
        return false;
    }
    for i in 0..feats.len() {
        for j in (i + 1)..feats.len() {
            let a = feats[i];
            let b = feats[j];
            let a_to_b = !a.write_keys.is_empty()
                && a.write_keys.intersection(&b.read_keys).count() >= 2
                && a.write_keys != b.write_keys;
            let b_to_a = !b.write_keys.is_empty()
                && b.write_keys.intersection(&a.read_keys).count() >= 2
                && a.write_keys != b.write_keys;
            if a_to_b || b_to_a {
                return true;
            }
        }
    }
    false
}
