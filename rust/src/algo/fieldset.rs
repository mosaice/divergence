//! `fieldset@7`：共享稀有字段/字面量 + complete-link + 严格数值分歧 + SCIP 继承 + 按需 AST 规则门控。

use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};

use rayon::prelude::*;
use regex::Regex;

use crate::ast_engine::{group_producer_consumer, pair_ast_metrics, AstCache, AstFeat};
use crate::dataset::{Dataset, UnitId};
use crate::langs::{
    self, is_common_literal, lang_flags, normalize_number, rs_char_end, rs_raw_start,
};
use crate::scipdesc::method_owners;

use super::{round4, Group, GroupExtra, LayerDiagnostics, LayerSource};

pub const NAME: &str = "fieldset";
pub const VERSION: u32 = 7;

const MAX_UNIT_LINES: usize = 400;

pub struct FieldsetParams {
    pub min_shared: usize,
    pub max_df: f64,
    pub max_df_abs: usize,
    pub df_floor: usize,
    pub top: usize,
    pub max_group: usize,
    pub ast_gate: bool,
}

impl Default for FieldsetParams {
    fn default() -> Self {
        Self {
            min_shared: 2,
            max_df: 0.0002,
            max_df_abs: 500,
            df_floor: 8,
            top: 2000,
            max_group: 30,
            ast_gate: true,
        }
    }
}

fn num_regex() -> &'static Regex {
    use std::sync::LazyLock;
    static RE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(
            r"^(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|(?:\d[\d_]*(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?)",
        )
        .expect("valid number regex")
    });
    &RE
}

fn rs_suffix_regex() -> &'static Regex {
    use std::sync::LazyLock;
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

/// 从一个单元源码行集合里提取 `num:...` / `str:...` 字面量集合（全程字节切片，UTF-8 安全）。
pub fn literal_tokens(lines: &[String], hash_comments: bool, rust: bool) -> BTreeSet<String> {
    let spec = langs::languages_spec();
    let num_re = num_regex();
    let suf_re = rs_suffix_regex();
    let mut out = BTreeSet::new();
    let mut in_block = false;
    let mut block_depth = 0usize;
    let mut in_template = false;
    let mut in_triple: Option<&'static [u8]> = None;
    let mut in_raw_hashes: Option<usize> = None;
    let mut raw_buf: Vec<String> = Vec::new();
    let mut attr_depth = 0usize;

    for line in lines {
        let bytes = line.as_bytes();
        let n = bytes.len();
        let mut j = 0usize;

        if let Some(hashes) = in_raw_hashes {
            let closer = format!("\"{}", "#".repeat(hashes));
            if let Some(k) = line.find(&closer) {
                raw_buf.push(line[..k].to_string());
                let s = raw_buf.join("\n");
                if !s.is_empty() && s.chars().count() <= 120 && !is_common_literal(&s) {
                    out.insert(format!("str:{s}"));
                }
                raw_buf.clear();
                in_raw_hashes = None;
                j = k + closer.len();
            } else {
                raw_buf.push(line.clone());
                continue;
            }
        }

        if let Some(delim) = in_triple {
            let mut k = 0usize;
            while k < n {
                if bytes[k] == b'\\' {
                    k += 2;
                    continue;
                }
                if bytes[k..].starts_with(delim) {
                    j = k + 3;
                    in_triple = None;
                    break;
                }
                k += 1;
            }
            if in_triple.is_some() {
                continue;
            }
        }

        if in_template {
            let mut k = 0usize;
            while k < n {
                if bytes[k] == b'\\' {
                    k += 2;
                    continue;
                }
                if bytes[k] == b'`' {
                    in_template = false;
                    j = k + 1;
                    break;
                }
                k += 1;
            }
            if in_template {
                continue;
            }
        }

        while j < n {
            let ch = bytes[j];
            if rust && attr_depth > 0 {
                if ch == b'[' {
                    attr_depth += 1;
                } else if ch == b']' {
                    attr_depth -= 1;
                }
                j += 1;
                continue;
            }
            if rust && block_depth > 0 {
                if j + 1 < n && ch == b'/' && bytes[j + 1] == b'*' {
                    block_depth += 1;
                    j += 2;
                    continue;
                }
                if j + 1 < n && ch == b'*' && bytes[j + 1] == b'/' {
                    block_depth -= 1;
                    j += 2;
                    continue;
                }
                j += 1;
                continue;
            }
            if in_block {
                if let Some(k) = line[j..].find("*/") {
                    in_block = false;
                    j += k + 2;
                    continue;
                }
                break;
            }
            if !hash_comments && ch == b'/' && j + 1 < n && bytes[j + 1] == b'/' {
                break;
            }
            if !hash_comments && ch == b'/' && j + 1 < n && bytes[j + 1] == b'*' {
                if rust {
                    block_depth = 1;
                } else {
                    in_block = true;
                }
                j += 2;
                continue;
            }
            if !hash_comments && !rust && ch == b'/' {
                let mut k = j;
                while k > 0 && matches!(bytes[k - 1], b' ' | b'\t') {
                    k -= 1;
                }
                if k == 0 || spec.regex_prev.contains(&bytes[k - 1]) {
                    j += 1;
                    let mut in_class = false;
                    let mut closed = false;
                    while j < n {
                        let c = bytes[j];
                        if c == b'\\' {
                            j += 2;
                            continue;
                        }
                        if c == b'[' {
                            in_class = true;
                        } else if c == b']' {
                            in_class = false;
                        } else if c == b'/' && !in_class {
                            closed = true;
                            j += 1;
                            break;
                        }
                        j += 1;
                    }
                    if closed {
                        while j < n && bytes[j].is_ascii_alphabetic() {
                            j += 1;
                        }
                    }
                    continue;
                }
            }
            if rust
                && ch == b'#'
                && j + 1 < n
                && (bytes[j + 1] == b'['
                    || (bytes[j + 1] == b'!' && j + 2 < n && bytes[j + 2] == b'['))
            {
                attr_depth = 1;
                j += if bytes[j + 1] == b'[' { 2 } else { 3 };
                continue;
            }
            if ch == b'#' {
                if hash_comments {
                    break;
                }
                j += 1;
                continue;
            }
            if rust {
                if let Some((start_content, hashes)) = rs_raw_start(bytes, j) {
                    let closer = format!("\"{}", "#".repeat(hashes));
                    if let Some(rel_k) = line[start_content..].find(&closer) {
                        let s = &line[start_content..start_content + rel_k];
                        if !s.is_empty() && s.chars().count() <= 120 && !is_common_literal(s) {
                            out.insert(format!("str:{s}"));
                        }
                        j = start_content + rel_k + closer.len();
                        continue;
                    }
                    in_raw_hashes = Some(hashes);
                    raw_buf = vec![line[start_content..].to_string()];
                    break;
                }
                if ch == b'\'' {
                    j = rs_char_end(bytes, j).unwrap_or(j + 1);
                    continue;
                }
            }
            if hash_comments && (ch == b'\'' || ch == b'"') && j + 3 <= n {
                let delim: &'static [u8] = if ch == b'\'' && &bytes[j..j + 3] == b"'''" {
                    b"'''"
                } else if ch == b'"' && &bytes[j..j + 3] == b"\"\"\"" {
                    b"\"\"\""
                } else {
                    b""
                };
                if !delim.is_empty() {
                    j += 3;
                    let mut closed = false;
                    while j < n {
                        if bytes[j] == b'\\' {
                            j += 2;
                            continue;
                        }
                        if bytes[j..].starts_with(delim) {
                            j += 3;
                            closed = true;
                            break;
                        }
                        j += 1;
                    }
                    if !closed {
                        in_triple = Some(delim);
                        break;
                    }
                    continue;
                }
            }
            if ch == b'\'' || ch == b'"' {
                let quote = ch;
                j += 1;
                let mut buf = Vec::new();
                while j < n {
                    let c = bytes[j];
                    if c == b'\\' {
                        if j + 1 < n {
                            buf.push(unescape_char(bytes[j + 1]));
                        }
                        j += 2;
                        continue;
                    }
                    if c == quote {
                        j += 1;
                        break;
                    }
                    buf.push(c);
                    j += 1;
                }
                if let Ok(s) = String::from_utf8(buf) {
                    if !s.is_empty() && s.chars().count() <= 120 && !is_common_literal(&s) {
                        out.insert(format!("str:{s}"));
                    }
                }
                continue;
            }
            if ch == b'`' && !rust {
                j += 1;
                let mut closed = false;
                while j < n {
                    if bytes[j] == b'\\' {
                        j += 2;
                        continue;
                    }
                    if bytes[j] == b'`' {
                        closed = true;
                        j += 1;
                        break;
                    }
                    j += 1;
                }
                if !closed {
                    in_template = true;
                    break;
                }
                continue;
            }

            let is_dot_num = ch == b'.'
                && j + 1 < n
                && bytes[j + 1].is_ascii_digit()
                && (j == 0 || !is_ident_byte(bytes[j - 1]));
            let is_neg_num = ch == b'-'
                && j + 1 < n
                && (bytes[j + 1].is_ascii_digit()
                    || (bytes[j + 1] == b'.' && j + 2 < n && bytes[j + 2].is_ascii_digit()));
            if ch.is_ascii_digit() || is_dot_num || is_neg_num {
                let start_j = j;
                let mut neg = false;
                if ch == b'-' {
                    let mut k = j;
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
                        j += 1;
                        continue;
                    }
                    neg = true;
                    j += 1;
                }
                let prev_is_range = rust && j >= 2 && &bytes[j - 2..j] == b"..";
                if j > 0
                    && start_j == j
                    && !prev_is_range
                    && (bytes[j - 1].is_ascii_alphanumeric()
                        || bytes[j - 1] == b'_'
                        || bytes[j - 1] == b'.')
                {
                    j += 1;
                    continue;
                }
                if let Some(m) = num_re.find(&line[j..]) {
                    let raw = m.as_str();
                    if let Some(val) = normalize_number(raw) {
                        if !is_common_literal(&val) {
                            let prefix = if neg && val != "0" { "-" } else { "" };
                            out.insert(format!("num:{prefix}{val}"));
                        }
                    }
                    j += m.end();
                    if rust {
                        if let Some(sm) = suf_re.find(&line[j..]) {
                            j += sm.end();
                        }
                    }
                    continue;
                }
                j += 1;
                continue;
            }
            j += 1;
        }
    }
    out
}

#[derive(Clone)]
struct PairMeta {
    shared_len: usize,
    literal_diff: bool,
}

#[derive(Clone)]
struct ScoredPair {
    score: f64,
    sidf: f64,
    a: usize,
    b: usize,
    shared: Vec<usize>,
    meta: PairMeta,
}

fn unit_impl_info(
    unit_sym: &str,
    impl_bases: &HashMap<String, BTreeSet<String>>,
) -> (String, BTreeSet<String>) {
    let mut bases = impl_bases.get(unit_sym).cloned().unwrap_or_default();
    let owners = method_owners(unit_sym);
    let owner = owners.first().cloned().unwrap_or_default();
    for own in owners {
        if let Some(extra) = impl_bases.get(&own) {
            bases.extend(extra.iter().cloned());
        }
    }
    (owner, bases)
}

fn group_numeric_diff(
    group_units: &[usize],
    unit_feats: &[Vec<usize>],
    feat_name: &[String],
    feat_is_lit: &[bool],
) -> (bool, Vec<String>) {
    let mut num_sets: Vec<BTreeSet<String>> = Vec::new();
    for &u in group_units {
        let nums: BTreeSet<String> = unit_feats[u]
            .iter()
            .filter_map(|&f| {
                if feat_is_lit[f] {
                    feat_name[f].strip_prefix("num:").map(str::to_string)
                } else {
                    None
                }
            })
            .collect();
        if !nums.is_empty() {
            num_sets.push(nums);
        }
    }
    if num_sets.len() < 2 {
        return (false, Vec::new());
    }
    let first = &num_sets[0];
    if num_sets[1..].iter().all(|s| s == first) {
        return (false, Vec::new());
    }
    let mut union = BTreeSet::new();
    for s in &num_sets {
        union.extend(s.iter().cloned());
    }
    let mut inter = num_sets[0].clone();
    for s in &num_sets[1..] {
        inter.retain(|x| s.contains(x));
    }
    let diff: Vec<String> = union.difference(&inter).take(6).cloned().collect();
    (true, diff)
}

pub fn run(
    data: &Dataset,
    params: &FieldsetParams,
    ast_cache: &AstCache,
) -> (Vec<Group>, LayerDiagnostics) {
    let n_units = data.units.len();
    if n_units == 0 {
        return (
            Vec::new(),
            LayerDiagnostics {
                name: NAME.to_string(),
                version: VERSION,
                ..Default::default()
            },
        );
    }

    // 1. 并行提取单元字面量
    let by_file = data.units_by_file();
    let extracted_chunks: Vec<Vec<(UnitId, Vec<String>)>> = by_file
        .par_iter()
        .map(|(fid, uids)| {
            let rel = &data.files[fid.0 as usize];
            let Some(lines) = data.sources.lines(rel) else {
                return Vec::new();
            };
            let flags = lang_flags(rel);
            let mut chunk = Vec::with_capacity(uids.len());
            for &uid in uids {
                let u = &data.units[uid.0 as usize];
                let lo = (u.start0 as usize).min(lines.len());
                let hi = lines
                    .len()
                    .min((u.end0 as usize + 1).max(lo))
                    .min(lo + MAX_UNIT_LINES);
                let toks: Vec<String> =
                    literal_tokens(&lines[lo..hi], flags.hash_comments, flags.rust_lex)
                        .into_iter()
                        .collect();
                chunk.push((uid, toks));
            }
            chunk
        })
        .collect();

    let mut unit_literals: Vec<Vec<String>> = vec![Vec::new(); n_units];
    for chunk in extracted_chunks {
        for (uid, toks) in chunk {
            unit_literals[uid.0 as usize] = toks;
        }
    }

    // 2. 构建统一符号 + 字面量特征表
    let mut feat_id: HashMap<String, usize> = HashMap::new();
    let mut feat_name: Vec<String> = Vec::new();
    let mut feat_is_lit: Vec<bool> = Vec::new();
    let mut sym_feat: Vec<Option<usize>> = vec![None; data.sym_desc.len()];

    let mut sorted_syms: Vec<(&String, &crate::dataset::SymId)> = data.sym_ids.iter().collect();
    sorted_syms.sort_by_key(|(sym, _)| *sym);
    for (sym, &sid) in sorted_syms {
        if !data.defined.contains(sym) {
            continue;
        }
        let desc = &data.sym_desc[sid.0 as usize];
        let key = format!("s:{desc}");
        let fid = match feat_id.get(&key).copied() {
            Some(id) => id,
            None => {
                let id = feat_name.len();
                feat_name.push(desc.clone());
                feat_is_lit.push(false);
                feat_id.insert(key, id);
                id
            }
        };
        sym_feat[sid.0 as usize] = Some(fid);
    }

    let mut unit_sets: Vec<BTreeSet<usize>> = vec![BTreeSet::new(); n_units];
    for i in 0..data.ref_u.len() {
        if let Some(fid) = sym_feat[data.ref_s[i].0 as usize] {
            unit_sets[data.ref_u[i].0 as usize].insert(fid);
        }
    }
    for (u_idx, lits) in unit_literals.iter().enumerate() {
        for tok in lits {
            let key = format!("l:{tok}");
            let fid = match feat_id.get(&key).copied() {
                Some(id) => id,
                None => {
                    let id = feat_name.len();
                    feat_name.push(tok.clone());
                    feat_is_lit.push(true);
                    feat_id.insert(key, id);
                    id
                }
            };
            unit_sets[u_idx].insert(fid);
        }
    }
    let unit_feats: Vec<Vec<usize>> = unit_sets
        .into_iter()
        .map(|s| s.into_iter().collect())
        .collect();
    let n_feat = feat_name.len();
    if n_feat == 0 {
        return (
            Vec::new(),
            LayerDiagnostics {
                name: NAME.to_string(),
                version: VERSION,
                units: n_units,
                ..Default::default()
            },
        );
    }

    // 3. DF / IDF 过滤
    let mut df = vec![0usize; n_feat];
    for fl in &unit_feats {
        for &f in fl {
            df[f] += 1;
        }
    }
    let thr = (params.max_df_abs as f64)
        .min((params.max_df * n_units as f64).max(params.df_floor as f64));
    let mut rare = vec![false; n_feat];
    let mut idf = vec![0.0f64; n_feat];
    for f in 0..n_feat {
        if df[f] == 0 || (df[f] as f64) > thr {
            continue;
        }
        rare[f] = true;
        idf[f] = if df[f] < n_units {
            (n_units as f64 / df[f] as f64).ln()
        } else {
            0.0
        };
    }

    let mut sym_sets: Vec<HashSet<usize>> = vec![HashSet::new(); n_units];
    let mut lit_sets: Vec<HashSet<usize>> = vec![HashSet::new(); n_units];
    let mut feat_hash: Vec<HashSet<usize>> = vec![HashSet::new(); n_units];
    let mut sym_idf_sum = vec![0.0f64; n_units];
    let mut lit_idf_sum = vec![0.0f64; n_units];
    let mut postings: Vec<Vec<usize>> = vec![Vec::new(); n_feat];

    for (u, fl) in unit_feats.iter().enumerate() {
        for &f in fl {
            if !rare[f] {
                continue;
            }
            feat_hash[u].insert(f);
            postings[f].push(u);
            if feat_is_lit[f] {
                lit_sets[u].insert(f);
                lit_idf_sum[u] += idf[f];
            } else {
                sym_sets[u].insert(f);
                sym_idf_sum[u] += idf[f];
            }
        }
    }

    // 4. 倒排配对计分
    let mut pairs_seen: HashSet<(usize, usize)> = HashSet::new();
    for list in &postings {
        if list.len() < 2 {
            continue;
        }
        for i in 0..list.len() {
            for j in (i + 1)..list.len() {
                let (a, b) = if list[i] < list[j] {
                    (list[i], list[j])
                } else {
                    (list[j], list[i])
                };
                pairs_seen.insert((a, b));
            }
        }
    }

    let mut scored: Vec<ScoredPair> = Vec::new();
    for (a, b) in pairs_seen {
        let (small, large) = if feat_hash[a].len() <= feat_hash[b].len() {
            (&feat_hash[a], &feat_hash[b])
        } else {
            (&feat_hash[b], &feat_hash[a])
        };
        let mut shared = Vec::new();
        let mut sidf = 0.0f64;
        for &f in small {
            if large.contains(&f) {
                shared.push(f);
                sidf += idf[f];
            }
        }
        if shared.is_empty() || sidf <= 0.0 {
            continue;
        }
        let mut c_sym = 0usize;
        let mut c_lit = 0usize;
        let mut sym_sidf = 0.0f64;
        let mut lit_sidf = 0.0f64;
        for &f in &shared {
            if feat_is_lit[f] {
                c_lit += 1;
                lit_sidf += idf[f];
            } else {
                c_sym += 1;
                sym_sidf += idf[f];
            }
        }
        if c_sym == 0 && c_lit == 0 {
            continue;
        }
        let lit_a = &lit_sets[a];
        let lit_b = &lit_sets[b];
        let literal_diff = !lit_a.is_empty() && !lit_b.is_empty() && lit_a != lit_b;
        let evidence_count = c_sym + c_lit + usize::from(literal_diff);
        if evidence_count < params.min_shared {
            continue;
        }
        let sym_union = sym_idf_sum[a] + sym_idf_sum[b] - sym_sidf;
        let symbol_sim = if sym_union > 0.0 {
            sym_sidf / sym_union
        } else {
            0.0
        };
        let lit_union = lit_idf_sum[a] + lit_idf_sum[b] - lit_sidf;
        let literal_sim = if lit_union > 0.0 {
            lit_sidf / lit_union
        } else {
            0.0
        };
        let count_term = (c_sym + c_lit) as f64 / (c_sym + c_lit + 2) as f64;
        let lit_diff_sig = if literal_diff { 1.0 } else { 0.0 };
        let score = if sym_union > 0.0 {
            (0.45 * symbol_sim + 0.35 * literal_sim + 0.10 * count_term + 0.10 * lit_diff_sig)
                .min(1.0)
        } else {
            (0.55 * literal_sim + 0.15 * count_term + 0.10 * lit_diff_sig).min(1.0)
        };
        shared.sort_by(|&x, &y| idf[y].total_cmp(&idf[x]).then_with(|| x.cmp(&y)));
        scored.push(ScoredPair {
            score,
            sidf,
            a,
            b,
            shared,
            meta: PairMeta {
                shared_len: c_sym + c_lit,
                literal_diff,
            },
        });
    }

    scored.sort_by(|x, y| {
        y.score
            .total_cmp(&x.score)
            .then_with(|| y.meta.shared_len.cmp(&x.meta.shared_len))
            .then_with(|| y.sidf.total_cmp(&x.sidf))
            .then_with(|| x.a.cmp(&y.a))
            .then_with(|| x.b.cmp(&y.b))
    });
    scored.truncate(params.top);

    // 5. complete-link 并查集聚类
    let mut parent: Vec<usize> = (0..n_units).collect();
    let mut comps: BTreeMap<usize, Vec<usize>> = BTreeMap::new();
    let find = |parent: &mut [usize], mut x: usize| -> usize {
        let mut r = x;
        while parent[r] != r {
            r = parent[r];
        }
        while parent[x] != r {
            let nxt = parent[x];
            parent[x] = r;
            x = nxt;
        }
        r
    };

    let mut accepted: Vec<ScoredPair> = Vec::new();
    for pair in scored {
        comps.entry(pair.a).or_insert_with(|| vec![pair.a]);
        comps.entry(pair.b).or_insert_with(|| vec![pair.b]);
        let ra = find(&mut parent, pair.a);
        let rb = find(&mut parent, pair.b);
        if ra == rb {
            accepted.push(pair);
            continue;
        }
        let ma = &comps[&ra];
        let mb = &comps[&rb];
        if ma.len() + mb.len() > params.max_group {
            continue;
        }
        let coherent = ma.iter().all(|&u| {
            mb.iter().all(|&v| {
                let c_sym = sym_sets[u].intersection(&sym_sets[v]).count();
                let c_lit = lit_sets[u].intersection(&lit_sets[v]).count();
                if c_sym == 0 && c_lit == 0 {
                    return false;
                }
                let diff = !lit_sets[u].is_empty()
                    && !lit_sets[v].is_empty()
                    && lit_sets[u] != lit_sets[v];
                c_sym + c_lit + usize::from(diff) >= params.min_shared
            })
        });
        if !coherent {
            continue;
        }
        let mut merged = comps.remove(&rb).unwrap_or_default();
        if let Some(target) = comps.get_mut(&ra) {
            target.append(&mut merged);
        }
        parent[rb] = ra;
        accepted.push(pair);
    }

    let mut best_score: HashMap<usize, f64> = HashMap::new();
    let mut best_meta: HashMap<usize, PairMeta> = HashMap::new();
    let mut comp_feats: HashMap<usize, HashMap<usize, usize>> = HashMap::new();
    let mut sample_feats: HashMap<usize, Vec<usize>> = HashMap::new();

    for pair in &accepted {
        let r = find(&mut parent, pair.a);
        if pair.score > *best_score.get(&r).unwrap_or(&-1.0) {
            best_score.insert(r, pair.score);
            best_meta.insert(r, pair.meta.clone());
        }
        sample_feats.entry(r).or_insert_with(|| pair.shared.clone());
        let counter = comp_feats.entry(r).or_default();
        for &f in &pair.shared {
            *counter.entry(f).or_insert(0) += 1;
        }
    }

    struct RawGroup {
        score: f64,
        members: Vec<usize>,
        feats: Vec<usize>,
        meta: Option<PairMeta>,
    }
    let mut raw_groups: Vec<RawGroup> = Vec::new();
    for (r, mut mem) in comps {
        if mem.len() < 2 {
            continue;
        }
        mem.sort_unstable();
        let mut feats: Vec<(usize, usize)> = comp_feats
            .get(&r)
            .map(|m| {
                m.iter()
                    .filter(|(_, &c)| c >= 2)
                    .map(|(&f, &c)| (f, c))
                    .collect()
            })
            .unwrap_or_default();
        feats.sort_by(|a, b| {
            b.1.cmp(&a.1)
                .then_with(|| idf[b.0].total_cmp(&idf[a.0]))
                .then_with(|| feat_name[a.0].cmp(&feat_name[b.0]))
        });
        let mut feat_ids: Vec<usize> = feats.into_iter().take(10).map(|(f, _)| f).collect();
        if feat_ids.is_empty() {
            if let Some(s) = sample_feats.get(&r) {
                feat_ids = s.iter().take(10).copied().collect();
            }
        }
        raw_groups.push(RawGroup {
            score: round4(*best_score.get(&r).unwrap_or(&0.0)),
            members: mem,
            feats: feat_ids,
            meta: best_meta.get(&r).cloned(),
        });
    }
    raw_groups.sort_by(|a, b| {
        b.score
            .total_cmp(&a.score)
            .then_with(|| b.members.len().cmp(&a.members.len()))
            .then_with(|| a.members.cmp(&b.members))
    });

    // 6. 并行候选级后处理（SCIP 继承 + 数值分歧 + 按需 AST 门控）
    struct ProcessedGroup {
        group: Group,
        dropped: bool,
        ast_parsed: bool,
        same_base: bool,
        pc: bool,
    }
    let processed: Vec<ProcessedGroup> = raw_groups
        .par_iter()
        .map(|g| {
            let mut syms = Vec::new();
            let mut lits = Vec::new();
            for &f in &g.feats {
                let target = if feat_is_lit[f] { &mut lits } else { &mut syms };
                let name = &feat_name[f];
                if !target.contains(name) && target.len() < 10 {
                    target.push(name.clone());
                }
            }
            let mut evidence = String::new();
            if !syms.is_empty() {
                evidence.push_str("fields:");
                evidence.push_str(&syms.join(","));
            }
            if !lits.is_empty() {
                if !evidence.is_empty() {
                    evidence.push(';');
                }
                evidence.push_str("literals:");
                evidence.push_str(&lits.join(","));
            }

            let members: Vec<String> = g
                .members
                .iter()
                .map(|&u| {
                    let unit = &data.units[u];
                    format!(
                        "{}:{}-{}:{}",
                        data.files[unit.file.0 as usize],
                        unit.start0 + 1,
                        unit.end0 + 1,
                        unit.name
                    )
                })
                .collect();

            let mut same_base_impl = false;
            if !data.impl_bases.is_empty() {
                let infos: Vec<(String, BTreeSet<String>)> = g
                    .members
                    .iter()
                    .map(|&u| unit_impl_info(&data.units[u].full_sym, &data.impl_bases))
                    .collect();
                'outer: for i in 0..infos.len() {
                    if infos[i].1.is_empty() {
                        continue;
                    }
                    for j in (i + 1)..infos.len() {
                        if !infos[j].1.is_empty()
                            && infos[i].1.intersection(&infos[j].1).next().is_some()
                            && (infos[i].0.is_empty()
                                || infos[j].0.is_empty()
                                || infos[i].0 != infos[j].0)
                        {
                            same_base_impl = true;
                            break 'outer;
                        }
                    }
                }
            }

            let (mut num_diff, mut diff_nums) =
                group_numeric_diff(&g.members, &unit_feats, &feat_name, &feat_is_lit);

            let mut parsed_feats: Vec<AstFeat> = Vec::new();
            for &u in &g.members {
                let unit = &data.units[u];
                let rel = &data.files[unit.file.0 as usize];
                if let Some(bytes) = data.sources.bytes(rel) {
                    if let Some(feat) = ast_cache.extract_function(
                        rel,
                        &bytes,
                        unit.start0 + 1,
                        unit.end0 + 1,
                        &unit.name,
                    ) {
                        parsed_feats.push(feat);
                    }
                }
            }

            let mut ast_parsed = false;
            let mut ast_skel_sim = None;
            let mut ast_dec_shared = None;
            let mut ast_num_diff = None;
            let mut producer_consumer = None;

            if parsed_feats.len() >= 2 {
                ast_parsed = true;
                let rule_members = parsed_feats.iter().filter(|f| f.has_rule_logic).count();
                if params.ast_gate && rule_members < 2 {
                    return ProcessedGroup {
                        group: Group {
                            source: LayerSource {
                                name: NAME.to_string(),
                                version: VERSION,
                            },
                            members: Vec::new(),
                            score: 0.0,
                            evidence: String::new(),
                            extra: GroupExtra::default(),
                        },
                        dropped: true,
                        ast_parsed: true,
                        same_base: same_base_impl,
                        pc: false,
                    };
                }
                let mut best_sim = 0.0f64;
                let mut best_dec = 0usize;
                let mut a_num_diff = false;
                let mut a_diff_nums: Vec<String> = Vec::new();
                for i in 0..parsed_feats.len() {
                    for j in (i + 1)..parsed_feats.len() {
                        let m = pair_ast_metrics(&parsed_feats[i], &parsed_feats[j]);
                        if m.skel_sim > best_sim {
                            best_sim = m.skel_sim;
                            best_dec = m.dec_shared;
                        }
                        if m.num_diff && !a_num_diff {
                            a_num_diff = true;
                            a_diff_nums = m.diff_nums.into_iter().map(|v| format!("{v}")).collect();
                        }
                    }
                }
                let refs: Vec<&AstFeat> = parsed_feats.iter().collect();
                let pc = group_producer_consumer(&refs);
                ast_skel_sim = Some(round4(best_sim));
                ast_dec_shared = Some(best_dec);
                ast_num_diff = Some(a_num_diff);
                producer_consumer = Some(pc);
                if !num_diff && a_num_diff {
                    num_diff = true;
                    diff_nums = a_diff_nums;
                }
            }

            let extra = GroupExtra {
                numeric_diff: Some(num_diff),
                diff_numbers: diff_nums,
                same_base_impl: Some(same_base_impl),
                producer_consumer,
                ast_skel_sim,
                ast_dec_shared,
                ast_num_diff,
                literal_diff: g.meta.as_ref().map(|m| m.literal_diff),
                has_literals: Some(!lits.is_empty()),
            };
            let pc_flag = producer_consumer.unwrap_or(false);
            ProcessedGroup {
                group: Group {
                    source: LayerSource {
                        name: NAME.to_string(),
                        version: VERSION,
                    },
                    members,
                    score: g.score,
                    evidence,
                    extra,
                },
                dropped: false,
                ast_parsed,
                same_base: same_base_impl,
                pc: pc_flag,
            }
        })
        .collect();

    let mut groups = Vec::new();
    let mut ast_gate_dropped = 0usize;
    let mut ast_parsed_groups = 0usize;
    let mut same_base_groups = 0usize;
    let mut pc_groups = 0usize;

    for item in processed {
        if item.ast_parsed {
            ast_parsed_groups += 1;
        }
        if item.same_base {
            same_base_groups += 1;
        }
        if item.pc {
            pc_groups += 1;
        }
        if item.dropped {
            ast_gate_dropped += 1;
            continue;
        }
        groups.push(item.group);
    }

    let diag = LayerDiagnostics {
        name: NAME.to_string(),
        version: VERSION,
        units: n_units,
        groups: groups.len(),
        ast_gate_dropped,
        ast_parsed_groups,
        same_base_groups,
        pc_groups,
    };
    (groups, diag)
}
