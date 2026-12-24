//! `overlap@7`：跨层重叠合并（Jaccard）+ 分层保覆盖截断 + AST/SCIP 信号排序。

use std::collections::{BTreeMap, BTreeSet, HashMap};

use crate::model::{cid_of, group_key, member_key, parse_member, MemberKey};

use super::{round4, Candidate, Group, GroupExtra, LayerSource};

pub const NAME: &str = "overlap";
pub const VERSION: u32 = 7;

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

struct Item {
    source: LayerSource,
    members: Vec<String>,
    keys: BTreeSet<MemberKey>,
    score: f64,
    evidence: String,
    extra: GroupExtra,
}

fn jaccard(a: &BTreeSet<MemberKey>, b: &BTreeSet<MemberKey>) -> f64 {
    let inter = a.intersection(b).count();
    if inter == 0 {
        return 0.0;
    }
    let union = a.len() + b.len() - inter;
    inter as f64 / union as f64
}

pub fn run(groups: Vec<Group>, params: &OverlapParams) -> Vec<Candidate> {
    let mut items: Vec<Item> = groups
        .into_iter()
        .map(|g| {
            let mut members = g.members;
            members.sort();
            members.dedup();
            let keys: BTreeSet<MemberKey> = members.iter().map(|m| member_key(m)).collect();
            let score = round4(g.score.clamp(0.0, 1.0));
            Item {
                source: g.source,
                members,
                keys,
                score,
                evidence: g.evidence.trim().to_string(),
                extra: g.extra,
            }
        })
        .collect();

    // 确定性排序输入组
    items.sort_by(|a, b| {
        a.source
            .cmp(&b.source)
            .then_with(|| b.score.total_cmp(&a.score))
            .then_with(|| a.members.cmp(&b.members))
    });

    let n = items.len();
    if n == 0 {
        return Vec::new();
    }

    // 跨层 Jaccard 边 + complete-link 聚类
    let mut edge: HashMap<(usize, usize), f64> = HashMap::new();
    let mut edges: Vec<(f64, usize, usize)> = Vec::new();
    for i in 0..n {
        for j in (i + 1)..n {
            if items[i].source == items[j].source {
                continue;
            }
            let ratio = jaccard(&items[i].keys, &items[j].keys);
            if ratio >= params.cross_layer_overlap_min {
                edge.insert((i, j), ratio);
                edges.push((ratio, i, j));
            }
        }
    }
    edges.sort_by(|a, b| {
        b.0.total_cmp(&a.0)
            .then_with(|| a.1.cmp(&b.1))
            .then_with(|| a.2.cmp(&b.2))
    });

    let mut parent: Vec<usize> = (0..n).collect();
    let mut comps: BTreeMap<usize, Vec<usize>> = (0..n).map(|i| (i, vec![i])).collect();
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
    for &(_, i, j) in &edges {
        let ra = find(&mut parent, i);
        let rb = find(&mut parent, j);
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

    struct Ranked {
        tier: u8,
        rank_strength: f64,
        cand: Candidate,
    }
    let mut ranked: Vec<Ranked> = Vec::new();
    for indices in comps.into_values() {
        let mut cluster: Vec<&Item> = indices.into_iter().map(|i| &items[i]).collect();
        cluster.sort_by(|a, b| {
            a.keys
                .len()
                .cmp(&b.keys.len())
                .then_with(|| a.source.cmp(&b.source))
        });

        let mut evidence_parts: Vec<String> = Vec::new();
        let mut sources: Vec<LayerSource> = Vec::new();
        for c in &cluster {
            let ev = if c.evidence.is_empty() {
                "-"
            } else {
                c.evidence.as_str()
            };
            let tag = format!("{}:{}", c.source.name, ev);
            if !evidence_parts.contains(&tag) {
                evidence_parts.push(tag);
            }
            if !sources.contains(&c.source) {
                sources.push(c.source.clone());
            }
        }
        sources.sort();

        // 按 member_key 去重
        let mut union_members: Vec<String> = Vec::new();
        let mut used: BTreeSet<MemberKey> = BTreeSet::new();
        let mut canon_by_key: HashMap<MemberKey, String> = HashMap::new();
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
            continue;
        }

        // 轮询截断
        let mut omitted = Vec::new();
        if union_members.len() > params.max_members {
            let all_members = union_members;
            let mut picked = Vec::with_capacity(params.max_members);
            let mut picked_keys: BTreeSet<MemberKey> = BTreeSet::new();
            let max_bucket = cluster.iter().map(|c| c.members.len()).max().unwrap_or(0);
            'outer: for row in 0..max_bucket {
                for c in &cluster {
                    if let Some(m) = c.members.get(row) {
                        let mk = member_key(m);
                        if picked_keys.insert(mk.clone()) {
                            picked.push(canon_by_key[&mk].clone());
                        }
                        if picked.len() >= params.max_members {
                            break 'outer;
                        }
                    }
                }
            }
            for m in &all_members {
                if picked.len() >= params.max_members {
                    break;
                }
                let mk = member_key(m);
                if picked_keys.insert(mk) {
                    picked.push(m.clone());
                }
            }
            omitted = all_members
                .into_iter()
                .filter(|m| !picked_keys.contains(&member_key(m)))
                .collect();
            union_members = picked;
        }
        union_members.sort();

        let has_fieldset = sources.iter().any(|s| s.name == "fieldset");
        let has_samename = sources.iter().any(|s| s.name == "samename");
        let has_ast_shape = sources.iter().any(|s| s.name == "ast_shape");
        let tier = if has_fieldset || has_ast_shape { 0 } else { 1 };

        let strength = cluster
            .iter()
            .filter(|c| matches!(c.source.name.as_str(), "fieldset" | "ast_shape"))
            .map(|c| c.score)
            .fold(None::<f64>, |acc, s| Some(acc.map_or(s, |a| a.max(s))))
            .unwrap_or_else(|| cluster.iter().map(|c| c.score).fold(0.0f64, f64::max));

        let numeric_diff = cluster.iter().any(|c| {
            c.extra.numeric_diff.unwrap_or(false) || c.extra.ast_num_diff.unwrap_or(false)
        });
        let mut diff_numbers = Vec::new();
        for c in &cluster {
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
        let effective_num_diff = numeric_diff && !producer_consumer;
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

        let multi_layer =
            (has_fieldset && (has_samename || has_ast_shape)) || (has_ast_shape && has_samename);
        let rank_strength = strength - 0.005 * (union_members.len().saturating_sub(2) as f64)
            + if multi_layer { 0.04 } else { 0.0 }
            + if effective_num_diff { 0.08 } else { 0.0 }
            + ast_skel_sim.map_or(0.0, |s| 0.10 * s)
            - if ast_dec_shared == Some(0) { 0.12 } else { 0.0 }
            - if same_base_impl { 0.08 } else { 0.0 }
            - if producer_consumer { 0.14 } else { 0.0 };

        let layers: Vec<String> = {
            let mut l = Vec::new();
            for s in &sources {
                if !l.contains(&s.name) {
                    l.push(s.name.clone());
                }
            }
            l
        };
        let key = group_key(&union_members);
        let size = union_members.len();
        let cand = Candidate {
            cid: String::new(),
            key,
            layers,
            sources,
            score: round4(strength.clamp(0.0, 1.0)),
            size,
            evidence: evidence_parts.join(" | "),
            members: union_members,
            omitted,
            extra: GroupExtra {
                numeric_diff: Some(numeric_diff),
                diff_numbers,
                same_base_impl: Some(same_base_impl),
                producer_consumer: Some(producer_consumer),
                ast_skel_sim,
                ast_dec_shared,
                ast_num_diff: None,
                literal_diff: Some(literal_diff),
                has_literals: Some(has_literals),
            },
        };
        ranked.push(Ranked {
            tier,
            rank_strength,
            cand,
        });
    }

    // 确定性排序 + 按 key 去重 + 分配 cid
    ranked.sort_by(|a, b| {
        let same_file_a = a
            .cand
            .members
            .iter()
            .map(|m| parse_member(m).path)
            .collect::<BTreeSet<_>>()
            .len()
            == 1;
        let same_file_b = b
            .cand
            .members
            .iter()
            .map(|m| parse_member(m).path)
            .collect::<BTreeSet<_>>()
            .len()
            == 1;
        a.tier
            .cmp(&b.tier)
            .then_with(|| same_file_a.cmp(&same_file_b))
            .then_with(|| b.rank_strength.total_cmp(&a.rank_strength))
            .then_with(|| b.cand.score.total_cmp(&a.cand.score))
            .then_with(|| a.cand.key.cmp(&b.cand.key))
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
