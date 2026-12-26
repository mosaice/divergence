//! 静态编译跨语言 Tree-sitter AST 结构特征提取引擎。
//!
//! 特点：
//! - `tree-sitter` 与 Python/TS/TSX/JS/Rust grammar 全部静态编进单二进制，零运行时外部依赖；
//! - `thread_local!` 解析器池：配合 `rayon` 多核并行零锁竞争；
//! - 规则表直接复用 `langs::ast_ir()`（编译期嵌入 `spec/ast_ir.json`）。

use std::cell::RefCell;
use std::collections::{BTreeSet, HashMap, HashSet};
use std::path::Path;
use std::sync::{Arc, RwLock};

use tree_sitter::{Node, Parser};

use crate::algo::{fmt_diff_num, round4};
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
            "py" => Some(Self::Python),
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
    pub diff_nums: Vec<String>,
}

#[derive(Default)]
struct KeyTrackIds {
    write_only: HashSet<usize>,
    rw_lhs: HashSet<usize>,
    del_nodes: HashSet<usize>,
    callee_nodes: HashSet<usize>,
}

fn is_comment(kind: &str) -> bool {
    matches!(kind, "comment" | "line_comment" | "block_comment")
}

fn clean_key(val: &str) -> Option<String> {
    let s = val.trim();
    let len = s.chars().count();
    if (2..=80).contains(&len) && !ast_ir().skip_keys.contains(s) {
        Some(s.to_string())
    } else {
        None
    }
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

fn str_literal(node: Node<'_>, data: &[u8], allow_rust_byte_str: bool) -> Option<String> {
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
    let is_rust_str = node.kind() == "string_literal";
    while i < bytes.len()
        && matches!(
            bytes[i],
            b'r' | b'R' | b'u' | b'U' | b'f' | b'F' | b'b' | b'B'
        )
    {
        if matches!(bytes[i], b'f' | b'F') {
            return None;
        }
        if matches!(bytes[i], b'b' | b'B') && !(allow_rust_byte_str && is_rust_str) {
            return None;
        }
        i += 1;
    }
    Some(unquote(&raw[i..]).to_string())
}

fn node_text<'a>(node: Node<'_>, data: &'a [u8]) -> &'a str {
    std::str::from_utf8(&data[node.start_byte()..node.end_byte()]).unwrap_or("")
}

fn js_binary_op<'a>(node: Node<'_>, data: &'a [u8]) -> &'a str {
    if let Some(op) = node.child_by_field_name("operator") {
        return node_text(op, data).trim();
    }
    let mut cursor = node.walk();
    for ch in node.children(&mut cursor) {
        if !ch.is_named() {
            return node_text(ch, data).trim();
        }
    }
    ""
}

fn canon_tag(node: Node<'_>, data: &[u8]) -> Option<&'static str> {
    let ir = ast_ir();
    let kind = node.kind();
    if kind == "binary_expression" {
        let op = js_binary_op(node, data);
        if ir.ts_js_cmp_ops.contains(op) {
            return Some(if matches!(op, "&&" | "||" | "??") {
                "BOOL"
            } else {
                "CMP"
            });
        }
        if ir.ts_js_arith_ops.contains(op) {
            return Some("BIN");
        }
        return None;
    }
    ir.ts_canon.get(kind).map(String::as_str)
}

/// 跳过 CST 包装节点，寻找最近的规范子节点；遇到嵌套函数/闭包直接隔离跳过（不发出 `FN` 边）。
fn nearest_canon_children(node: Node<'_>, data: &[u8]) -> Vec<&'static str> {
    let ir = ast_ir();
    let mut out = Vec::new();
    let mut cursor = node.walk();
    let mut stack: Vec<Node<'_>> = node.children(&mut cursor).collect();
    stack.reverse();
    while let Some(ch) = stack.pop() {
        let kind = ch.kind();
        if !ch.is_named() || is_comment(kind) || ir.ts_func_nodes.contains(kind) {
            continue;
        }
        if let Some(tag) = canon_tag(ch, data) {
            out.push(tag);
        } else {
            let mut sub_cursor = ch.walk();
            let sub: Vec<Node<'_>> = ch.children(&mut sub_cursor).collect();
            for s in sub.into_iter().rev() {
                stack.push(s);
            }
        }
    }
    out
}

fn collect_decision(expr: Node<'_>, data: &[u8], feat: &mut AstFeat) {
    let ir = ast_ir();
    let mut stack = vec![expr];
    while let Some(cur) = stack.pop() {
        let kind = cur.kind();
        if cur.id() != expr.id() && ir.ts_func_nodes.contains(kind) {
            continue;
        }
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
            if let Some(val) = str_literal(cur, data, true) {
                if val.trim().chars().count() >= 2 {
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

fn collect_decision_literals(
    root: Node<'_>,
    skip_id: Option<usize>,
    data: &[u8],
    feat: &mut AstFeat,
) {
    let ir = ast_ir();
    let mut stack = vec![root];
    while let Some(cur) = stack.pop() {
        if skip_id == Some(cur.id()) {
            continue;
        }
        let kind = cur.kind();
        if cur.id() != root.id() && ir.ts_func_nodes.contains(kind) {
            continue;
        }
        if ir.ts_num_nodes.contains(kind) {
            if let Some(num) = parse_number_f64(node_text(cur, data)) {
                let norm = if num == 0.0 { 0.0 } else { num };
                feat.dec_nums.insert(norm.to_bits());
            }
        } else if ir.ts_str_nodes.contains(kind) {
            if let Some(val) = str_literal(cur, data, true) {
                if val.trim().chars().count() >= 2 {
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

fn record_write_del_ids(cur: Node<'_>, ids: &mut KeyTrackIds) {
    match cur.kind() {
        "assignment"
        | "augmented_assignment"
        | "assignment_expression"
        | "compound_assignment_expr" => {
            let is_compound = matches!(
                cur.kind(),
                "augmented_assignment" | "compound_assignment_expr"
            );
            let target = if is_compound {
                &mut ids.rw_lhs
            } else {
                &mut ids.write_only
            };
            if let Some(lhs) = cur.child_by_field_name("left") {
                if matches!(
                    lhs.kind(),
                    "pattern_list" | "tuple_pattern" | "list_pattern"
                ) {
                    let mut c = lhs.walk();
                    for lc in lhs.children(&mut c) {
                        if lc.is_named() {
                            target.insert(lc.id());
                        }
                    }
                } else {
                    target.insert(lhs.id());
                }
            }
        }
        "delete_statement" => {
            let mut c = cur.walk();
            for dc in cur.children(&mut c) {
                if !dc.is_named() {
                    continue;
                }
                if dc.kind() == "expression_list" {
                    let mut ec = dc.walk();
                    for item in dc.children(&mut ec) {
                        if item.is_named() {
                            ids.del_nodes.insert(item.id());
                        }
                    }
                } else {
                    ids.del_nodes.insert(dc.id());
                }
            }
        }
        _ => {}
    }
}

fn record_key_by_role(cur_id: usize, key: String, ids: &KeyTrackIds, feat: &mut AstFeat) {
    if ids.write_only.contains(&cur_id) {
        feat.write_keys.insert(key);
    } else if ids.rw_lhs.contains(&cur_id) {
        feat.write_keys.insert(key.clone());
        feat.read_keys.insert(key);
    } else if !ids.callee_nodes.contains(&cur_id) && !ids.del_nodes.contains(&cur_id) {
        feat.read_keys.insert(key);
    }
}

fn record_destructuring_keys(cur: Node<'_>, data: &[u8], feat: &mut AstFeat) {
    let ir = ast_ir();
    match cur.kind() {
        "struct_pattern" => {
            let mut c = cur.walk();
            for ch in cur.children(&mut c) {
                if ch.kind() == "field_pattern" {
                    if let Some(name_node) = ch.child_by_field_name("name") {
                        if let Some(k) = clean_key(node_text(name_node, data)) {
                            feat.read_keys.insert(k);
                        }
                    }
                }
            }
        }
        "object_pattern" => {
            let mut c = cur.walk();
            for ch in cur.children(&mut c) {
                match ch.kind() {
                    "shorthand_property_identifier_pattern" => {
                        if let Some(k) = clean_key(node_text(ch, data)) {
                            feat.read_keys.insert(k);
                        }
                    }
                    "object_assignment_pattern" => {
                        if let Some(left) = ch.child_by_field_name("left") {
                            if left.kind() == "shorthand_property_identifier_pattern" {
                                if let Some(k) = clean_key(node_text(left, data)) {
                                    feat.read_keys.insert(k);
                                }
                            }
                        }
                    }
                    "pair_pattern" => {
                        if let Some(kn) = ch.child_by_field_name("key") {
                            let maybe_key = if ir.ts_str_nodes.contains(kn.kind()) {
                                str_literal(kn, data, false).and_then(|s| clean_key(&s))
                            } else if matches!(
                                kn.kind(),
                                "property_identifier"
                                    | "private_property_identifier"
                                    | "identifier"
                            ) {
                                clean_key(node_text(kn, data))
                            } else {
                                None
                            };
                            if let Some(k) = maybe_key {
                                feat.read_keys.insert(k);
                            }
                        }
                    }
                    _ => {}
                }
            }
        }
        _ => {}
    }
}

fn record_container_keys(cur: Node<'_>, data: &[u8], ids: &KeyTrackIds, feat: &mut AstFeat) {
    let ir = ast_ir();
    match cur.kind() {
        "pair" | "field_initializer" => {
            let key_node = cur
                .child_by_field_name("key")
                .or_else(|| cur.child_by_field_name("field"))
                .or_else(|| {
                    let mut c = cur.walk();
                    let found = cur.children(&mut c).find(Node::is_named);
                    found
                });
            if let Some(kn) = key_node {
                let maybe_key = if ir.ts_str_nodes.contains(kn.kind()) {
                    str_literal(kn, data, false).and_then(|s| clean_key(&s))
                } else if matches!(
                    kn.kind(),
                    "property_identifier" | "field_identifier" | "identifier"
                ) {
                    clean_key(node_text(kn, data))
                } else {
                    None
                };
                if let Some(k) = maybe_key {
                    feat.write_keys.insert(k);
                }
            }
        }
        "shorthand_property_identifier" | "shorthand_field_initializer" => {
            if let Some(k) = clean_key(node_text(cur, data)) {
                feat.write_keys.insert(k);
            }
        }
        "subscript" | "subscript_expression" | "index_expression" => {
            let idx = cur
                .child_by_field_name("subscript")
                .or_else(|| cur.child_by_field_name("index"));
            if let Some(kn) = idx {
                if let Some(k) = str_literal(kn, data, false).and_then(|s| clean_key(&s)) {
                    record_key_by_role(cur.id(), k, ids, feat);
                }
            }
        }
        "attribute" | "member_expression" | "field_expression" => {
            let attr = cur
                .child_by_field_name("attribute")
                .or_else(|| cur.child_by_field_name("property"))
                .or_else(|| cur.child_by_field_name("field"));
            if let Some(an) = attr {
                if let Some(k) = clean_key(node_text(an, data)) {
                    record_key_by_role(cur.id(), k, ids, feat);
                }
            }
        }
        "struct_pattern" | "object_pattern" => {
            record_destructuring_keys(cur, data, feat);
        }
        _ => {}
    }
}

fn record_call_metrics(
    cur: Node<'_>,
    data: &[u8],
    callee_nodes: &mut HashSet<usize>,
    feat: &mut AstFeat,
) {
    let ir = ast_ir();
    let Some(fn_node) = cur.child_by_field_name("function") else {
        return;
    };
    callee_nodes.insert(fn_node.id());
    let ft = node_text(fn_node, data).rsplit('.').next().unwrap_or("");
    if ir.non_rule_calls.contains(ft) {
        feat.cli_calls += 1;
    }
    let Some(args_node) = cur.child_by_field_name("arguments") else {
        return;
    };
    let mut ac = args_node.walk();
    let named_args: Vec<Node<'_>> = args_node
        .children(&mut ac)
        .filter(|c| c.is_named() && !is_comment(c.kind()))
        .collect();
    if matches!(
        fn_node.kind(),
        "attribute" | "member_expression" | "field_expression"
    ) {
        if let Some(&first) = named_args.first() {
            if let Some(k) = str_literal(first, data, false).and_then(|s| clean_key(&s)) {
                if matches!(ft, "get" | "pop" | "remove" | "contains_key") {
                    feat.read_keys.insert(k);
                } else if matches!(ft, "setdefault" | "insert" | "entry") {
                    feat.write_keys.insert(k);
                }
            }
        }
    }
    if ft == "dict" || ft.chars().next().is_some_and(char::is_uppercase) {
        for arg in named_args {
            if arg.kind() == "keyword_argument" {
                if let Some(nm) = arg.child_by_field_name("name") {
                    if let Some(k) = clean_key(node_text(nm, data)) {
                        feat.write_keys.insert(k);
                    }
                }
            }
        }
    }
}

fn record_op_and_branch(cur: Node<'_>, data: &[u8], ids: &mut KeyTrackIds, feat: &mut AstFeat) {
    let ir = ast_ir();
    let kind = cur.kind();
    if ir.ts_branch_nodes.contains(kind) {
        feat.branches += 1;
        let cond = cur
            .child_by_field_name("condition")
            .or_else(|| cur.child_by_field_name("value"))
            .or_else(|| cur.child_by_field_name("subject"))
            .unwrap_or(cur);
        collect_decision(cond, data, feat);
        return;
    }
    match kind {
        "match_arm" => {
            if let Some(pat) = cur.child_by_field_name("pattern") {
                let cond_id = pat.child_by_field_name("condition").map(|cond| {
                    collect_decision(cond, data, feat);
                    cond.id()
                });
                collect_decision_literals(pat, cond_id, data, feat);
            }
        }
        "comparison_operator" | "boolean_operator" => {
            feat.compares += 1;
            collect_decision(cur, data, feat);
            if kind == "comparison_operator" {
                let mut cc = cur.walk();
                let has_in = cur
                    .children(&mut cc)
                    .any(|c| !c.is_named() && matches!(node_text(c, data).trim(), "in" | "not in"));
                if has_in {
                    let mut fc = cur.walk();
                    let first = cur
                        .children(&mut fc)
                        .find(|c| c.is_named() && !is_comment(c.kind()));
                    if let Some(first) = first {
                        if let Some(k) = str_literal(first, data, false).and_then(|s| clean_key(&s))
                        {
                            feat.read_keys.insert(k);
                        }
                    }
                }
            }
        }
        "binary_expression" => {
            let op = js_binary_op(cur, data);
            if ir.ts_js_cmp_ops.contains(op) {
                feat.compares += 1;
                collect_decision(cur, data, feat);
            } else if ir.ts_js_arith_ops.contains(op) {
                feat.binops += 1;
                collect_decision(cur, data, feat);
            } else if op == "in" {
                if let Some(lhs) = cur.child_by_field_name("left") {
                    if let Some(k) = str_literal(lhs, data, false).and_then(|s| clean_key(&s)) {
                        feat.read_keys.insert(k);
                    }
                }
            }
        }
        "binary_operator" => {
            if js_binary_op(cur, data) != "%" {
                feat.binops += 1;
                collect_decision(cur, data, feat);
            }
        }
        "call" | "call_expression" => {
            record_call_metrics(cur, data, &mut ids.callee_nodes, feat);
        }
        _ => {}
    }
}

fn extract_node(func_node: Node<'_>, data: &[u8]) -> AstFeat {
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
            .filter(|ch| ch.is_named() && !is_comment(ch.kind()))
            .count() as u32;
    }

    let mut ids = KeyTrackIds::default();
    let mut stack = vec![func_node];
    while let Some(cur) = stack.pop() {
        let kind = cur.kind();
        if is_comment(kind) {
            continue;
        }
        // 嵌套函数/闭包单独统计，不把内层分支/特征混进外层函数
        if cur.id() != func_node.id() && ir.ts_func_nodes.contains(kind) {
            continue;
        }
        if let Some(tag) = canon_tag(cur, data) {
            for ctag in nearest_canon_children(cur, data) {
                feat.skel.insert((tag.to_string(), ctag.to_string()));
            }
        }
        record_write_del_ids(cur, &mut ids);
        record_container_keys(cur, data, &ids, &mut feat);
        record_op_and_branch(cur, data, &mut ids, &mut feat);

        let mut cursor = cur.walk();
        let children: Vec<Node<'_>> = cur.children(&mut cursor).collect();
        for ch in children.into_iter().rev() {
            stack.push(ch);
        }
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
        if matches!(
            parent.kind(),
            "variable_declarator" | "assignment" | "assignment_expression" | "pair"
        ) {
            let lhs = parent
                .child_by_field_name("name")
                .or_else(|| parent.child_by_field_name("left"))
                .or_else(|| parent.child_by_field_name("key"))
                .or_else(|| parent.child(0));
            if let Some(n) = lhs {
                let txt = node_text(n, data).trim();
                if !txt.is_empty() {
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
            let feat = extract_node(cur, data);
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
    out.sort_by(|a, b| (a.start, a.end, a.name.as_str()).cmp(&(b.start, b.end, b.name.as_str())));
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
        let short = name.rsplit('.').next().unwrap_or(name);
        let mut best_overlap: Option<(bool, i64, u32, &ParsedFunc)> = None;
        for f in funcs.iter() {
            if f.start <= end1 && f.end >= start1 {
                let name_match = !short.is_empty() && f.name == short;
                let dist =
                    (f.start as i64 - start1 as i64).abs() + (f.end as i64 - end1 as i64).abs();
                let key = (!name_match, dist, f.start);
                let replace = match best_overlap {
                    None => true,
                    Some((nm, d, st, _)) => key < (nm, d, st),
                };
                if replace {
                    best_overlap = Some((!name_match, dist, f.start, f));
                }
            }
        }
        if let Some((_, _, _, f)) = best_overlap {
            return Some(f.feat.clone());
        }
        if short.is_empty() {
            return None;
        }
        let mut best_near: Option<(i64, u32, &ParsedFunc)> = None;
        for f in funcs.iter() {
            if f.name != short {
                continue;
            }
            if (f.start as i64 - start1 as i64).abs() > 5 {
                continue;
            }
            let dist = (f.start as i64 - start1 as i64).abs() + (f.end as i64 - end1 as i64).abs();
            let replace = match best_near {
                None => true,
                Some((d, st, _)) => (dist, f.start) < (d, st),
            };
            if replace {
                best_near = Some((dist, f.start, f));
            }
        }
        best_near.map(|(_, _, f)| f.feat.clone())
    }
}

fn norm_num_bits(bits: &BTreeSet<u64>) -> BTreeSet<u64> {
    bits.iter()
        .copied()
        .map(|b| {
            let v = f64::from_bits(b);
            if v == 0.0 {
                0.0_f64.to_bits()
            } else {
                b
            }
        })
        .collect()
}

pub fn pair_ast_metrics(f1: &AstFeat, f2: &AstFeat) -> PairAstMetrics {
    let ctx1: HashSet<&str> = f1
        .dec_syms
        .iter()
        .chain(f1.dec_strs.iter())
        .map(String::as_str)
        .collect();
    let ctx2: HashSet<&str> = f2
        .dec_syms
        .iter()
        .chain(f2.dec_strs.iter())
        .map(String::as_str)
        .collect();
    let dec_shared = ctx1.intersection(&ctx2).count();
    let union = f1.skel.union(&f2.skel).count();
    let skel_sim = if union > 0 {
        round4(f1.skel.intersection(&f2.skel).count() as f64 / union as f64)
    } else {
        0.0
    };
    let n1 = norm_num_bits(&f1.dec_nums);
    let n2 = norm_num_bits(&f2.dec_nums);
    let shares_ctx = f1.dec_syms.intersection(&f2.dec_syms).next().is_some()
        || f1.dec_strs.intersection(&f2.dec_strs).next().is_some();
    let mut num_diff = false;
    let mut diff_nums = Vec::new();
    if !n1.is_empty() && !n2.is_empty() && n1 != n2 && shares_ctx {
        num_diff = true;
        let mut formatted: Vec<String> = n1
            .symmetric_difference(&n2)
            .copied()
            .map(|b| fmt_diff_num(f64::from_bits(b)))
            .collect();
        formatted.sort();
        formatted.truncate(6);
        diff_nums = formatted;
    }
    PairAstMetrics {
        dec_shared,
        skel_sim,
        num_diff,
        diff_nums,
    }
}

/// 聚合组内全部成对成员的 AST 指标（最大骨架相似度、最大共享决策上下文、数值分歧与去重上限 6 项）。
pub fn group_ast_metrics(feats: &[&AstFeat]) -> PairAstMetrics {
    let mut best_sim = 0.0f64;
    let mut best_dec = 0usize;
    let mut num_diff = false;
    let mut diff_nums: Vec<String> = Vec::new();
    for i in 0..feats.len() {
        for j in (i + 1)..feats.len() {
            let m = pair_ast_metrics(feats[i], feats[j]);
            if m.skel_sim > best_sim {
                best_sim = m.skel_sim;
            }
            if m.dec_shared > best_dec {
                best_dec = m.dec_shared;
            }
            if m.num_diff {
                num_diff = true;
                for item in m.diff_nums {
                    if !diff_nums.contains(&item) && diff_nums.len() < 6 {
                        diff_nums.push(item);
                    }
                }
            }
        }
    }
    PairAstMetrics {
        dec_shared: best_dec,
        skel_sim: best_sim,
        num_diff,
        diff_nums,
    }
}

/// 组内是否存在明显的「写方 → 读方」生产者-消费者关系（严格反对称）。
pub fn group_producer_consumer(feats: &[&AstFeat]) -> bool {
    let n = feats.len();
    if n < 2 {
        return false;
    }
    let mut pc_pairs = 0usize;
    let mut same_w_pairs = 0usize;
    let mut consumers: HashSet<usize> = HashSet::new();
    for (i, fi) in feats.iter().enumerate() {
        let w1 = &fi.write_keys;
        let r1 = &fi.read_keys;
        for (j, fj) in feats.iter().enumerate().skip(i + 1) {
            let w2 = &fj.write_keys;
            let r2 = &fj.read_keys;
            let o12 = w1
                .difference(r1)
                .filter(|k| r2.contains(*k) && !w2.contains(*k))
                .count();
            let o21 = w2
                .difference(r2)
                .filter(|k| r1.contains(*k) && !w1.contains(*k))
                .count();
            let opp = o12.max(o21);
            let same = w1
                .intersection(w2)
                .chain(r1.intersection(r2))
                .collect::<HashSet<_>>()
                .len();
            if opp >= 2 && opp > same && (o12 == 0 || o21 == 0) {
                pc_pairs += 1;
                consumers.insert(if o12 > 0 { j } else { i });
            }
            if w1.intersection(w2).count() >= 2 {
                same_w_pairs += 1;
            }
        }
    }
    pc_pairs > 0
        && (same_w_pairs == 0
            || (pc_pairs >= 3 && same_w_pairs <= 1 && consumers.len() >= n.saturating_sub(2)))
}
