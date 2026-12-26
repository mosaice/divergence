//! `fieldset@8`：共享稀有字段/字面量 + complete-link + 严格数值分歧 + SCIP 继承/直接调用 + 按需 AST 规则门控。

mod literals;

pub use literals::literal_tokens;

use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};

use rayon::prelude::*;

use crate::ast_engine::{group_ast_metrics, group_producer_consumer, AstCache, AstFeat};
use crate::dataset::{Dataset, UnitId};
use crate::langs::lang_flags;
use crate::scipdesc::{method_owners, short_name};

use super::{round4, Group, GroupExtra, LayerDiagnostics, LayerSource};

pub const NAME: &str = "fieldset";
pub const VERSION: u32 = 8;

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

struct FeatureTable {
    feat_name: Vec<String>,
    feat_is_lit: Vec<bool>,
    unit_feats: Vec<Vec<usize>>,
}

struct IdfIndex {
    idf: Vec<f64>,
    sym_sets: Vec<HashSet<usize>>,
    lit_sets: Vec<HashSet<usize>>,
    feat_hash: Vec<HashSet<usize>>,
    sym_idf_sum: Vec<f64>,
    lit_idf_sum: Vec<f64>,
    postings: Vec<Vec<usize>>,
}

#[derive(Clone)]
struct ScoredPair {
    score: f64,
    sidf: f64,
    a: usize,
    b: usize,
    shared: Vec<usize>,
    literal_diff: bool,
    shared_len: usize,
}

struct RawGroup {
    score: f64,
    members: Vec<usize>,
    feats: Vec<usize>,
    literal_diff: Option<bool>,
}

struct ProcessedGroup {
    group: Group,
    dropped: bool,
    ast_parsed: bool,
    same_base: bool,
    pc: bool,
}

fn extract_all_literals(data: &Dataset) -> Vec<Vec<String>> {
    let by_file = data.units_by_file();
    let chunks: Vec<Vec<(UnitId, Vec<String>)>> = by_file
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

    let mut out = vec![Vec::new(); data.units.len()];
    for chunk in chunks {
        for (uid, toks) in chunk {
            out[uid.0 as usize] = toks;
        }
    }
    out
}

fn intern_feature(
    key: String,
    name: &str,
    is_lit: bool,
    feat_id: &mut HashMap<String, usize>,
    feat_name: &mut Vec<String>,
    feat_is_lit: &mut Vec<bool>,
) -> usize {
    if let Some(&id) = feat_id.get(&key) {
        return id;
    }
    let id = feat_name.len();
    feat_name.push(name.to_string());
    feat_is_lit.push(is_lit);
    feat_id.insert(key, id);
    id
}

fn build_features(data: &Dataset, unit_literals: &[Vec<String>]) -> FeatureTable {
    let mut feat_id: HashMap<String, usize> = HashMap::new();
    let mut feat_name = Vec::new();
    let mut feat_is_lit = Vec::new();
    let mut sym_feat: Vec<Option<usize>> = vec![None; data.sym_desc.len()];

    let mut sorted_syms: Vec<(&String, &crate::dataset::SymId)> = data.sym_ids.iter().collect();
    sorted_syms.sort_by_key(|(sym, _)| *sym);
    for (sym, &sid) in sorted_syms {
        if !data.defined.contains(sym) {
            continue;
        }
        let desc = &data.sym_desc[sid.0 as usize];
        let id = intern_feature(
            format!("s:{desc}"),
            short_name(desc),
            false,
            &mut feat_id,
            &mut feat_name,
            &mut feat_is_lit,
        );
        sym_feat[sid.0 as usize] = Some(id);
    }

    let mut unit_sets: Vec<BTreeSet<usize>> = vec![BTreeSet::new(); data.units.len()];
    for i in 0..data.ref_u.len() {
        if let Some(fid) = sym_feat[data.ref_s[i].0 as usize] {
            unit_sets[data.ref_u[i].0 as usize].insert(fid);
        }
    }
    for (u_idx, lits) in unit_literals.iter().enumerate() {
        for tok in lits {
            let id = intern_feature(
                format!("l:{tok}"),
                tok,
                true,
                &mut feat_id,
                &mut feat_name,
                &mut feat_is_lit,
            );
            unit_sets[u_idx].insert(id);
        }
    }
    let unit_feats = unit_sets
        .into_iter()
        .map(|s| s.into_iter().collect())
        .collect();
    FeatureTable {
        feat_name,
        feat_is_lit,
        unit_feats,
    }
}

fn compute_idf_and_postings(table: &FeatureTable, params: &FieldsetParams) -> IdfIndex {
    let n_units = table.unit_feats.len();
    let n_feat = table.feat_name.len();
    let mut df = vec![0usize; n_feat];
    for fl in &table.unit_feats {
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

    let mut sym_sets = vec![HashSet::new(); n_units];
    let mut lit_sets = vec![HashSet::new(); n_units];
    let mut feat_hash = vec![HashSet::new(); n_units];
    let mut sym_idf_sum = vec![0.0f64; n_units];
    let mut lit_idf_sum = vec![0.0f64; n_units];
    let mut postings = vec![Vec::new(); n_feat];

    for (u, fl) in table.unit_feats.iter().enumerate() {
        for &f in fl {
            if !rare[f] {
                continue;
            }
            feat_hash[u].insert(f);
            postings[f].push(u);
            if table.feat_is_lit[f] {
                lit_sets[u].insert(f);
                lit_idf_sum[u] += idf[f];
            } else {
                sym_sets[u].insert(f);
                sym_idf_sum[u] += idf[f];
            }
        }
    }

    IdfIndex {
        idf,
        sym_sets,
        lit_sets,
        feat_hash,
        sym_idf_sum,
        lit_idf_sum,
        postings,
    }
}

fn score_candidate_pairs(
    table: &FeatureTable,
    idx: &IdfIndex,
    params: &FieldsetParams,
) -> Vec<ScoredPair> {
    let mut pairs_seen: HashSet<(usize, usize)> = HashSet::new();
    for list in &idx.postings {
        if list.len() < 2 {
            continue;
        }
        for i in 0..list.len() {
            for j in (i + 1)..list.len() {
                let pair = if list[i] < list[j] {
                    (list[i], list[j])
                } else {
                    (list[j], list[i])
                };
                pairs_seen.insert(pair);
            }
        }
    }

    let mut scored = Vec::new();
    for (a, b) in pairs_seen {
        if let Some(sp) = score_one_pair(a, b, table, idx, params.min_shared) {
            scored.push(sp);
        }
    }
    scored.sort_by(|x, y| {
        y.score
            .total_cmp(&x.score)
            .then_with(|| y.shared_len.cmp(&x.shared_len))
            .then_with(|| y.sidf.total_cmp(&x.sidf))
            .then_with(|| x.a.cmp(&y.a))
            .then_with(|| x.b.cmp(&y.b))
    });
    scored.truncate(params.top);
    scored
}

fn score_one_pair(
    a: usize,
    b: usize,
    table: &FeatureTable,
    idx: &IdfIndex,
    min_shared: usize,
) -> Option<ScoredPair> {
    let (small, large) = if idx.feat_hash[a].len() <= idx.feat_hash[b].len() {
        (&idx.feat_hash[a], &idx.feat_hash[b])
    } else {
        (&idx.feat_hash[b], &idx.feat_hash[a])
    };
    let mut shared = Vec::new();
    let mut sidf = 0.0f64;
    let mut c_sym = 0usize;
    let mut c_lit = 0usize;
    let mut sym_sidf = 0.0f64;
    let mut lit_sidf = 0.0f64;
    for &f in small {
        if large.contains(&f) {
            shared.push(f);
            sidf += idx.idf[f];
            if table.feat_is_lit[f] {
                c_lit += 1;
                lit_sidf += idx.idf[f];
            } else {
                c_sym += 1;
                sym_sidf += idx.idf[f];
            }
        }
    }
    if shared.is_empty() || sidf <= 0.0 || (c_sym == 0 && c_lit == 0) {
        return None;
    }
    let lit_a = &idx.lit_sets[a];
    let lit_b = &idx.lit_sets[b];
    let literal_diff = !lit_a.is_empty() && !lit_b.is_empty() && lit_a != lit_b;
    if c_sym + c_lit + usize::from(literal_diff) < min_shared {
        return None;
    }

    let sym_union = idx.sym_idf_sum[a] + idx.sym_idf_sum[b] - sym_sidf;
    let symbol_sim = if sym_union > 0.0 {
        sym_sidf / sym_union
    } else {
        0.0
    };
    let lit_union = idx.lit_idf_sum[a] + idx.lit_idf_sum[b] - lit_sidf;
    let literal_sim = if lit_union > 0.0 {
        lit_sidf / lit_union
    } else {
        0.0
    };
    let count_term = (c_sym + c_lit) as f64 / (c_sym + c_lit + 2) as f64;
    let lit_diff_sig = if literal_diff { 1.0 } else { 0.0 };
    let score = if sym_union > 0.0 {
        (0.45 * symbol_sim + 0.35 * literal_sim + 0.10 * count_term + 0.10 * lit_diff_sig).min(1.0)
    } else {
        (0.55 * literal_sim + 0.15 * count_term + 0.10 * lit_diff_sig).min(1.0)
    };
    shared.sort_by(|&x, &y| {
        idx.idf[y]
            .total_cmp(&idx.idf[x])
            .then_with(|| table.feat_name[x].cmp(&table.feat_name[y]))
            .then_with(|| x.cmp(&y))
    });
    Some(ScoredPair {
        score,
        sidf,
        a,
        b,
        shared,
        literal_diff,
        shared_len: c_sym + c_lit,
    })
}

fn find_root(parent: &mut [usize], mut x: usize) -> usize {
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
}

fn cluster_complete_link(
    n_units: usize,
    scored: Vec<ScoredPair>,
    table: &FeatureTable,
    idx: &IdfIndex,
    params: &FieldsetParams,
) -> Vec<RawGroup> {
    let mut parent: Vec<usize> = (0..n_units).collect();
    let mut comps: BTreeMap<usize, Vec<usize>> = BTreeMap::new();
    let mut accepted: Vec<ScoredPair> = Vec::new();

    for pair in scored {
        comps.entry(pair.a).or_insert_with(|| vec![pair.a]);
        comps.entry(pair.b).or_insert_with(|| vec![pair.b]);
        let ra = find_root(&mut parent, pair.a);
        let rb = find_root(&mut parent, pair.b);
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
                let c_sym = idx.sym_sets[u].intersection(&idx.sym_sets[v]).count();
                let c_lit = idx.lit_sets[u].intersection(&idx.lit_sets[v]).count();
                if c_sym == 0 && c_lit == 0 {
                    return false;
                }
                let diff = !idx.lit_sets[u].is_empty()
                    && !idx.lit_sets[v].is_empty()
                    && idx.lit_sets[u] != idx.lit_sets[v];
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
    let mut best_diff: HashMap<usize, bool> = HashMap::new();
    let mut comp_feats: HashMap<usize, HashMap<usize, usize>> = HashMap::new();
    let mut sample_feats: HashMap<usize, Vec<usize>> = HashMap::new();

    for pair in &accepted {
        let r = find_root(&mut parent, pair.a);
        if pair.score > *best_score.get(&r).unwrap_or(&-1.0) {
            best_score.insert(r, pair.score);
            best_diff.insert(r, pair.literal_diff);
        }
        sample_feats.entry(r).or_insert_with(|| pair.shared.clone());
        let counter = comp_feats.entry(r).or_default();
        for &f in &pair.shared {
            *counter.entry(f).or_insert(0) += 1;
        }
    }

    let mut raw_groups = Vec::new();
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
                .then_with(|| idx.idf[b.0].total_cmp(&idx.idf[a.0]))
                .then_with(|| table.feat_name[a.0].cmp(&table.feat_name[b.0]))
                .then_with(|| a.0.cmp(&b.0))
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
            literal_diff: best_diff.get(&r).copied(),
        });
    }
    raw_groups.sort_by(|a, b| {
        b.score
            .total_cmp(&a.score)
            .then_with(|| b.members.len().cmp(&a.members.len()))
            .then_with(|| a.members.cmp(&b.members))
    });
    raw_groups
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

fn has_same_base_impl(data: &Dataset, members: &[usize]) -> bool {
    if data.impl_bases.is_empty() {
        return false;
    }
    let infos: Vec<(String, BTreeSet<String>)> = members
        .iter()
        .map(|&u| unit_impl_info(&data.units[u].full_sym, &data.impl_bases))
        .collect();
    for i in 0..infos.len() {
        if infos[i].1.is_empty() {
            continue;
        }
        for j in (i + 1)..infos.len() {
            if !infos[j].1.is_empty()
                && infos[i].1.intersection(&infos[j].1).next().is_some()
                && (infos[i].0.is_empty() || infos[j].0.is_empty() || infos[i].0 != infos[j].0)
            {
                return true;
            }
        }
    }
    false
}

fn has_direct_call(data: &Dataset, members: &[usize]) -> bool {
    if data.call_edges.is_empty() || members.len() < 2 {
        return false;
    }
    let n = members.len();
    let total_pairs = n * (n - 1) / 2;
    let mut unidir_pairs = 0usize;
    for i in 0..n {
        let ui = members[i] as u32;
        for &uj_usize in &members[(i + 1)..] {
            let uj = uj_usize as u32;
            let ij = data.call_edges.contains(&(ui, uj));
            let ji = data.call_edges.contains(&(uj, ui));
            if ij ^ ji {
                unidir_pairs += 1;
            }
        }
    }
    unidir_pairs > 0 && unidir_pairs * 2 >= total_pairs
}

fn group_numeric_diff(group_units: &[usize], table: &FeatureTable) -> (bool, Vec<String>) {
    let mut num_sets: Vec<BTreeSet<String>> = Vec::new();
    for &u in group_units {
        let nums: BTreeSet<String> = table.unit_feats[u]
            .iter()
            .filter_map(|&f| {
                if table.feat_is_lit[f] {
                    table.feat_name[f].strip_prefix("num:").map(str::to_string)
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
    (true, union.difference(&inter).take(6).cloned().collect())
}

fn build_evidence(feats: &[usize], table: &FeatureTable) -> (String, bool, bool) {
    let mut syms = Vec::new();
    let mut lits = Vec::new();
    for &f in feats {
        let target = if table.feat_is_lit[f] {
            &mut lits
        } else {
            &mut syms
        };
        let name = &table.feat_name[f];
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
    let single_lit_only = syms.is_empty() && lits.len() == 1;
    (evidence, !lits.is_empty(), single_lit_only)
}

fn enrich_group_with_ast(
    g: &RawGroup,
    data: &Dataset,
    table: &FeatureTable,
    ast_gate: bool,
    ast_cache: &AstCache,
) -> ProcessedGroup {
    let (evidence, has_literals, is_single_lit_only) = build_evidence(&g.feats, table);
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
    let same_base_impl = has_same_base_impl(data, &g.members);
    let direct_call = has_direct_call(data, &g.members);
    let (mut num_diff, mut diff_nums) = group_numeric_diff(&g.members, table);

    let parsed_feats: Vec<AstFeat> = g
        .members
        .iter()
        .filter_map(|&u| {
            let unit = &data.units[u];
            let rel = &data.files[unit.file.0 as usize];
            let bytes = data.sources.bytes(rel)?;
            ast_cache.extract_function(rel, &bytes, unit.start0 + 1, unit.end0 + 1, &unit.name)
        })
        .collect();

    let mut ast_parsed = false;
    let mut ast_skel_sim = None;
    let mut ast_dec_shared = None;
    let mut ast_num_diff = None;
    let mut producer_consumer = None;

    if parsed_feats.len() >= 2 {
        ast_parsed = true;
        let rule_members = parsed_feats.iter().filter(|f| f.has_rule_logic).count();
        if ast_gate && rule_members < 2 {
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
        let refs: Vec<&AstFeat> = parsed_feats.iter().collect();
        let metrics = group_ast_metrics(&refs);
        let pc = group_producer_consumer(&refs);
        ast_skel_sim = Some(round4(metrics.skel_sim));
        ast_dec_shared = Some(metrics.dec_shared);
        ast_num_diff = Some(metrics.num_diff);
        producer_consumer = Some(pc);
        if metrics.num_diff {
            num_diff = true;
            for item in metrics.diff_nums {
                if !diff_nums.contains(&item) && diff_nums.len() < 6 {
                    diff_nums.push(item);
                }
            }
        }
    }

    ProcessedGroup {
        group: Group {
            source: LayerSource {
                name: NAME.to_string(),
                version: VERSION,
            },
            members,
            score: g.score,
            evidence,
            extra: GroupExtra {
                numeric_diff: Some(num_diff),
                diff_numbers: diff_nums,
                same_base_impl: Some(same_base_impl),
                producer_consumer,
                ast_skel_sim,
                ast_dec_shared,
                ast_num_diff,
                literal_diff: g.literal_diff,
                has_literals: Some(has_literals),
                single_lit_only: is_single_lit_only.then_some(true),
                direct_call: direct_call.then_some(true),
            },
        },
        dropped: false,
        ast_parsed,
        same_base: same_base_impl,
        pc: producer_consumer.unwrap_or(false),
    }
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

    let unit_literals = extract_all_literals(data);
    let table = build_features(data, &unit_literals);
    if table.feat_name.is_empty() {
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

    let idf_index = compute_idf_and_postings(&table, params);
    let scored = score_candidate_pairs(&table, &idf_index, params);
    let raw_groups = cluster_complete_link(n_units, scored, &table, &idf_index, params);
    let processed: Vec<ProcessedGroup> = raw_groups
        .par_iter()
        .map(|g| enrich_group_with_ast(g, data, &table, params.ast_gate, ast_cache))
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
        } else {
            groups.push(item.group);
        }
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
