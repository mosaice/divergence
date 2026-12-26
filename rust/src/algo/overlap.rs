//! `overlap@8`：跨层重叠合并（Jaccard）+ 分层保覆盖截断 + AST/SCIP 信号排序。

use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};

use crate::model::{cid_of, group_key, member_key, parse_member, MemberKey};

use super::{round4, Candidate, Group, GroupExtra, LayerSource};

pub const NAME: &str = "overlap";
pub const VERSION: u32 = 8;

pub struct OverlapParams {
    pub cross_layer_overlap_min: f64,
    pub max_members: usize,
}

impl Default for OverlapParams {
    fn default() -> Self {
        Self {
            cross_layer_overlap_min: 0.5,
            max_members: 30,
        }
    }
}

const MIN_GROUPS_FOR_PERCENTILE: usize = 5;

struct Item {
    source: LayerSource,
    members: Vec<String>,
    keys: BTreeSet<MemberKey>,
    score: f64,
    norm: f64,
    evidence: String,
    extra: GroupExtra,
}

struct Ranked {
    tier: u8,
    same_file: bool,
    rank_strength: f64,
    effective_num_diff: bool,
    has_literals: bool,
    literal_diff: bool,
    norm: f64,
    cand: Candidate,
}

fn score_position(score: f64, ordered: &[f64]) -> f64 {
    if ordered.len() <= 1 {
        return score;
    }
    let pos = ordered
        .iter()
        .position(|&s| s.to_bits() == score.to_bits())
        .unwrap_or(0);
    let pct = pos as f64 / (ordered.len() - 1) as f64;
    if ordered.len() < MIN_GROUPS_FOR_PERCENTILE {
        round4(0.5 * pct + 0.5 * score)
    } else {
        pct
    }
}

fn assign_norm_scores(items: &mut [Item]) {
    let mut pools: HashMap<&LayerSource, Vec<f64>> = HashMap::new();
    for it in items.iter() {
        pools.entry(&it.source).or_default().push(it.score);
    }
    let mut ordered_pools: HashMap<LayerSource, Vec<f64>> = HashMap::with_capacity(pools.len());
    for (src, mut scores) in pools {
        scores.sort_by(f64::total_cmp);
        scores.dedup_by(|a, b| a.to_bits() == b.to_bits());
        ordered_pools.insert(src.clone(), scores);
    }
    for it in items.iter_mut() {
        if let Some(ordered) = ordered_pools.get(&it.source) {
            it.norm = score_position(it.score, ordered);
        }
    }
}

fn jaccard(a: &BTreeSet<MemberKey>, b: &BTreeSet<MemberKey>) -> f64 {
    let inter = a.intersection(b).count();
    if inter == 0 {
        return 0.0;
    }
    inter as f64 / (a.len() + b.len() - inter) as f64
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

struct OverlapEdges {
    map: HashMap<(usize, usize), f64>,
    list: Vec<(f64, usize, usize)>,
}

fn collect_overlap_edges(items: &[Item], min_overlap: f64) -> OverlapEdges {
    let n = items.len();
    let mut map: HashMap<(usize, usize), f64> = HashMap::new();
    let mut list: Vec<(f64, usize, usize)> = Vec::new();
    if min_overlap > 0.0 {
        let mut postings: HashMap<&MemberKey, Vec<usize>> = HashMap::new();
        for (idx, item) in items.iter().enumerate() {
            for k in &item.keys {
                postings.entry(k).or_default().push(idx);
            }
        }
        let mut seen: HashSet<(usize, usize)> = HashSet::new();
        for group_idxs in postings.values() {
            if group_idxs.len() < 2 {
                continue;
            }
            for a in 0..group_idxs.len() {
                let i = group_idxs[a];
                for &j in &group_idxs[(a + 1)..] {
                    if items[i].source == items[j].source {
                        continue;
                    }
                    let pair = if i < j { (i, j) } else { (j, i) };
                    if !seen.insert(pair) {
                        continue;
                    }
                    let ratio = jaccard(&items[pair.0].keys, &items[pair.1].keys);
                    if ratio >= min_overlap {
                        map.insert(pair, ratio);
                        list.push((ratio, pair.0, pair.1));
                    }
                }
            }
        }
    } else {
        for i in 0..n {
            for j in (i + 1)..n {
                if items[i].source == items[j].source {
                    continue;
                }
                let ratio = jaccard(&items[i].keys, &items[j].keys);
                if ratio >= min_overlap {
                    map.insert((i, j), ratio);
                    list.push((ratio, i, j));
                }
            }
        }
    }
    list.sort_by(|a, b| {
        b.0.total_cmp(&a.0)
            .then_with(|| a.1.cmp(&b.1))
            .then_with(|| a.2.cmp(&b.2))
    });
    OverlapEdges { map, list }
}

fn build_clusters(items: &[Item], min_overlap: f64) -> BTreeMap<usize, Vec<usize>> {
    let n = items.len();
    let OverlapEdges {
        map: edge,
        list: edges,
    } = collect_overlap_edges(items, min_overlap);

    let mut parent: Vec<usize> = (0..n).collect();
    let mut comps: BTreeMap<usize, Vec<usize>> = (0..n).map(|i| (i, vec![i])).collect();
    for &(_, i, j) in &edges {
        let ra = find_root(&mut parent, i);
        let rb = find_root(&mut parent, j);
        if ra == rb {
            continue;
        }
        let ma = &comps[&ra];
        let mb = &comps[&rb];
        let coherent = ma.iter().all(|&x| {
            mb.iter().all(|&y| {
                let key = if x < y { (x, y) } else { (y, x) };
                edge.contains_key(&key)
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
    }
    comps
}

fn round_robin_truncate(
    cluster: &[&Item],
    all_members: Vec<String>,
    canon_by_key: &HashMap<MemberKey, String>,
    max_members: usize,
) -> (Vec<String>, Vec<String>) {
    if all_members.len() <= max_members {
        return (all_members, Vec::new());
    }
    let mut picked = Vec::with_capacity(max_members);
    let mut picked_keys: BTreeSet<MemberKey> = BTreeSet::new();
    let max_bucket = cluster.iter().map(|c| c.members.len()).max().unwrap_or(0);
    'outer: for row in 0..max_bucket {
        for c in cluster {
            if let Some(m) = c.members.get(row) {
                let mk = member_key(m);
                if picked_keys.insert(mk.clone()) {
                    picked.push(canon_by_key[&mk].clone());
                }
                if picked.len() >= max_members {
                    break 'outer;
                }
            }
        }
    }
    for m in &all_members {
        if picked.len() >= max_members {
            break;
        }
        let mk = member_key(m);
        if picked_keys.insert(mk) {
            picked.push(m.clone());
        }
    }
    let omitted = all_members
        .into_iter()
        .filter(|m| !picked_keys.contains(&member_key(m)))
        .collect();
    (picked, omitted)
}

fn merge_cluster(indices: Vec<usize>, items: &[Item], max_members: usize) -> Option<Ranked> {
    let mut cluster: Vec<&Item> = indices.into_iter().map(|i| &items[i]).collect();
    cluster.sort_by(|a, b| {
        a.keys
            .len()
            .cmp(&b.keys.len())
            .then_with(|| a.source.cmp(&b.source))
    });

    let mut evidence_parts = Vec::new();
    let mut sources = Vec::new();
    for c in &cluster {
        let ev = if c.evidence.is_empty() {
            "-"
        } else {
            c.evidence.as_str()
        };
        let tag = format!("{}:{ev}", c.source.name);
        if !evidence_parts.contains(&tag) {
            evidence_parts.push(tag);
        }
        if !sources.contains(&c.source) {
            sources.push(c.source.clone());
        }
    }
    sources.sort();

    let mut union_members = Vec::new();
    let mut used = BTreeSet::new();
    let mut canon_by_key = HashMap::new();
    for c in &cluster {
        for m in &c.members {
            let mk = member_key(m);
            if used.insert(mk.clone()) {
                canon_by_key.insert(mk, m.clone());
                union_members.push(m.clone());
            }
        }
    }
    if union_members.len() < 2 {
        return None;
    }
    let (mut union_members, omitted) =
        round_robin_truncate(&cluster, union_members, &canon_by_key, max_members);
    union_members.sort();

    let (tier, strength, rank_strength, effective_num_diff, has_literals, literal_diff, extra) =
        summarize_signals(&cluster, &sources, union_members.len());
    let norm = cluster.iter().map(|it| it.norm).fold(0.0_f64, f64::max);
    let same_file = union_members
        .iter()
        .map(|m| parse_member(m).path)
        .collect::<BTreeSet<_>>()
        .len()
        == 1;
    let mut layers = Vec::new();
    for s in &sources {
        if !layers.contains(&s.name) {
            layers.push(s.name.clone());
        }
    }
    let key = group_key(&union_members);
    let size = union_members.len();
    Some(Ranked {
        tier,
        same_file,
        rank_strength,
        effective_num_diff,
        has_literals,
        literal_diff,
        norm,
        cand: Candidate {
            cid: String::new(),
            key,
            layers,
            sources,
            score: round4(strength.clamp(0.0, 1.0)),
            size,
            evidence: evidence_parts.join(" | "),
            members: union_members,
            omitted,
            extra,
        },
    })
}

fn summarize_signals(
    cluster: &[&Item],
    sources: &[LayerSource],
    member_count: usize,
) -> (u8, f64, f64, bool, bool, bool, GroupExtra) {
    let has_fieldset = sources.iter().any(|s| s.name == "fieldset");
    let has_samename = sources.iter().any(|s| s.name == "samename");
    let has_ast_shape = sources.iter().any(|s| s.name == "ast_shape");
    let tier = u8::from(!(has_fieldset || has_ast_shape));

    let strength = cluster
        .iter()
        .filter(|c| matches!(c.source.name.as_str(), "fieldset" | "ast_shape"))
        .map(|c| c.score)
        .fold(None::<f64>, |acc, s| Some(acc.map_or(s, |a| a.max(s))))
        .unwrap_or_else(|| cluster.iter().map(|c| c.score).fold(0.0f64, f64::max));

    let numeric_diff = cluster
        .iter()
        .any(|c| c.extra.numeric_diff.unwrap_or(false) || c.extra.ast_num_diff.unwrap_or(false));
    let mut diff_numbers = Vec::new();
    for c in cluster {
        for num in &c.extra.diff_numbers {
            if !diff_numbers.contains(num) && diff_numbers.len() < 6 {
                diff_numbers.push(num.clone());
            }
        }
    }
    let same_base_impl = cluster
        .iter()
        .any(|c| c.extra.same_base_impl.unwrap_or(false));
    let producer_consumer = cluster
        .iter()
        .any(|c| c.extra.producer_consumer.unwrap_or(false));
    let direct_call = cluster.iter().any(|c| c.extra.direct_call.unwrap_or(false));
    let ast_skel_sim = cluster
        .iter()
        .filter_map(|c| c.extra.ast_skel_sim)
        .fold(None::<f64>, |acc, s| Some(acc.map_or(s, |a| a.max(s))))
        .map(round4);
    let ast_dec_shared = cluster.iter().filter_map(|c| c.extra.ast_dec_shared).max();
    let literal_diff = cluster
        .iter()
        .any(|c| c.extra.literal_diff.unwrap_or(false));
    let has_literals = cluster
        .iter()
        .any(|c| c.evidence.contains("literals:") || c.extra.has_literals.unwrap_or(false));

    let all_fieldset_single_lit = has_fieldset
        && cluster
            .iter()
            .filter(|c| c.source.name == "fieldset")
            .all(|c| c.extra.single_lit_only == Some(true));
    let single_lit_corroborated =
        ast_skel_sim.is_some_and(|s| s >= 0.65) && ast_dec_shared.is_some_and(|d| d >= 2);
    let demote_single_lit =
        all_fieldset_single_lit && !has_samename && !has_ast_shape && !single_lit_corroborated;
    let effective_num_diff =
        numeric_diff && !producer_consumer && !direct_call && !demote_single_lit;
    let multi_layer =
        (has_fieldset && (has_samename || has_ast_shape)) || (has_ast_shape && has_samename);
    let rank_strength = strength - 0.005 * (member_count.saturating_sub(2) as f64)
        + if multi_layer { 0.04 } else { 0.0 }
        + if effective_num_diff { 0.08 } else { 0.0 }
        + ast_skel_sim.map_or(0.0, |s| 0.10 * s)
        - if ast_dec_shared == Some(0) { 0.12 } else { 0.0 }
        - if same_base_impl { 0.08 } else { 0.0 }
        - if producer_consumer { 0.14 } else { 0.0 }
        - if direct_call { 0.14 } else { 0.0 }
        - if demote_single_lit { 0.14 } else { 0.0 };

    let extra = GroupExtra {
        numeric_diff: Some(numeric_diff),
        diff_numbers,
        same_base_impl: Some(same_base_impl),
        producer_consumer: Some(producer_consumer),
        ast_skel_sim,
        ast_dec_shared,
        ast_num_diff: None,
        literal_diff: Some(literal_diff),
        has_literals: Some(has_literals),
        single_lit_only: all_fieldset_single_lit.then_some(true),
        direct_call: direct_call.then_some(true),
    };
    (
        tier,
        strength,
        rank_strength,
        effective_num_diff,
        has_literals,
        literal_diff,
        extra,
    )
}

fn dedup_and_rank(mut ranked: Vec<Ranked>) -> Vec<Candidate> {
    ranked.sort_by(|a, b| {
        a.tier
            .cmp(&b.tier)
            .then_with(|| a.same_file.cmp(&b.same_file))
            .then_with(|| b.rank_strength.total_cmp(&a.rank_strength))
            .then_with(|| b.effective_num_diff.cmp(&a.effective_num_diff))
            .then_with(|| b.has_literals.cmp(&a.has_literals))
            .then_with(|| b.literal_diff.cmp(&a.literal_diff))
            .then_with(|| b.norm.total_cmp(&a.norm))
            .then_with(|| a.cand.size.cmp(&b.cand.size))
            .then_with(|| a.cand.members.join(";").cmp(&b.cand.members.join(";")))
    });

    let mut seen_keys = BTreeSet::new();
    let mut out = Vec::new();
    for r in ranked {
        if !seen_keys.insert(r.cand.key.clone()) {
            continue;
        }
        let mut cand = r.cand;
        cand.cid = cid_of(out.len() + 1);
        out.push(cand);
    }
    out
}

pub fn run(groups: Vec<Group>, params: &OverlapParams) -> Vec<Candidate> {
    let mut items: Vec<Item> = groups
        .into_iter()
        .map(|g| {
            let mut members = g.members;
            members.sort();
            members.dedup();
            let keys = members.iter().map(|m| member_key(m)).collect();
            Item {
                source: g.source,
                members,
                keys,
                score: round4(g.score.clamp(0.0, 1.0)),
                norm: 0.0,
                evidence: g.evidence.trim().to_string(),
                extra: g.extra,
            }
        })
        .collect();
    if items.is_empty() {
        return Vec::new();
    }
    assign_norm_scores(&mut items);
    items.sort_by(|a, b| {
        a.source
            .cmp(&b.source)
            .then_with(|| b.score.total_cmp(&a.score))
            .then_with(|| a.members.cmp(&b.members))
            .then_with(|| a.evidence.cmp(&b.evidence))
    });

    let comps = build_clusters(&items, params.cross_layer_overlap_min);
    let ranked = comps
        .into_values()
        .filter_map(|indices| merge_cluster(indices, &items, params.max_members))
        .collect();
    dedup_and_rank(ranked)
}
