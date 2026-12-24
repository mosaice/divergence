//! `ast_shape@1`（opt-in）：归一化 AST 2-gram 骨架相似（专治全改名副本）。

use std::cmp::Reverse;
use std::collections::{BTreeMap, BinaryHeap, HashMap, HashSet};

use rayon::prelude::*;

use crate::ast_engine::{group_producer_consumer, pair_ast_metrics, AstCache, AstFeat};
use crate::dataset::Dataset;

use super::{round4, Group, GroupExtra, LayerDiagnostics, LayerSource};

pub const NAME: &str = "ast_shape";
pub const VERSION: u32 = 1;

pub struct AstShapeParams {
    pub min_shingles: usize,
    pub min_sim: f64,
    pub max_df: f64,
    pub max_df_abs: usize,
    pub df_floor: usize,
    pub top: usize,
    pub max_group: usize,
}

impl Default for AstShapeParams {
    fn default() -> Self {
        Self {
            min_shingles: 8,
            min_sim: 0.65,
            max_df: 0.05,
            max_df_abs: 200,
            df_floor: 8,
            top: 500,
            max_group: 20,
        }
    }
}

#[derive(Eq, PartialEq)]
struct HeapItem {
    sim_bits: u64,
    a: usize,
    b: usize,
}

impl Ord for HeapItem {
    fn cmp(&self, other: &Self) -> std::cmp::Ordering {
        let sa = f64::from_bits(self.sim_bits);
        let sb = f64::from_bits(other.sim_bits);
        sa.total_cmp(&sb)
            .then_with(|| self.a.cmp(&other.a))
            .then_with(|| self.b.cmp(&other.b))
    }
}

impl PartialOrd for HeapItem {
    fn partial_cmp(&self, other: &Self) -> Option<std::cmp::Ordering> {
        Some(self.cmp(other))
    }
}

fn collect_shingled_units(
    data: &Dataset,
    min_shingles: usize,
    ast_cache: &AstCache,
) -> Vec<(String, AstFeat)> {
    let by_file = data.units_by_file();
    let per_file: Vec<Vec<(String, AstFeat)>> = by_file
        .par_iter()
        .map(|(fid, unit_ids)| {
            let rel = &data.files[fid.0 as usize];
            let Some(bytes) = data.sources.bytes(rel) else {
                return Vec::new();
            };
            let mut out = Vec::new();
            for &uid in unit_ids {
                let u = &data.units[uid.0 as usize];
                let start1 = u.start0 + 1;
                let end1 = u.end0 + 1;
                if let Some(feat) = ast_cache.extract_function(rel, &bytes, start1, end1, &u.name) {
                    if feat.has_rule_logic && feat.skel.len() >= min_shingles {
                        out.push((format!("{rel}:{start1}-{end1}:{}", u.name), feat));
                    }
                }
            }
            out
        })
        .collect();
    let mut units: Vec<(String, AstFeat)> = per_file.into_iter().flatten().collect();
    units.sort_by(|a, b| a.0.cmp(&b.0));
    units
}

type TopPairs = Vec<(f64, usize, usize)>;
type EdgeMap = BTreeMap<(usize, usize), f64>;

fn find_top_pairs(units: &[(String, AstFeat)], params: &AstShapeParams) -> (TopPairs, EdgeMap) {
    let mut postings: HashMap<&(String, String), Vec<usize>> = HashMap::new();
    for (u_idx, (_, feat)) in units.iter().enumerate() {
        for sh in &feat.skel {
            postings.entry(sh).or_default().push(u_idx);
        }
    }
    let df_cut = params.df_floor.max(
        params
            .max_df_abs
            .min((params.max_df * units.len() as f64) as usize),
    );
    let mut pairs: HashSet<(usize, usize)> = HashSet::new();
    for list in postings.values() {
        if list.len() < 2 || list.len() > df_cut {
            continue;
        }
        for i in 0..list.len() {
            for j in (i + 1)..list.len() {
                pairs.insert((list[i], list[j]));
            }
        }
    }

    let mut heap: BinaryHeap<Reverse<HeapItem>> = BinaryHeap::new();
    let mut edges: BTreeMap<(usize, usize), f64> = BTreeMap::new();
    for (a, b) in pairs {
        let la = units[a].1.skel.len() as f64;
        let lb = units[b].1.skel.len() as f64;
        if la < params.min_sim * lb || lb < params.min_sim * la {
            continue;
        }
        let inter = units[a].1.skel.intersection(&units[b].1.skel).count() as f64;
        let union = la + lb - inter;
        if union <= 0.0 {
            continue;
        }
        let sim = inter / union;
        if sim < params.min_sim {
            continue;
        }
        edges.insert((a, b), sim);
        heap.push(Reverse(HeapItem {
            sim_bits: sim.to_bits(),
            a,
            b,
        }));
        if heap.len() > params.top {
            heap.pop();
        }
    }

    let mut top_pairs: Vec<(f64, usize, usize)> = heap
        .into_iter()
        .map(|Reverse(it)| (f64::from_bits(it.sim_bits), it.a, it.b))
        .collect();
    top_pairs.sort_by(|x, y| {
        y.0.total_cmp(&x.0)
            .then_with(|| x.1.cmp(&y.1))
            .then_with(|| x.2.cmp(&y.2))
    });
    (top_pairs, edges)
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

fn cluster_pairs(
    n: usize,
    top_pairs: &[(f64, usize, usize)],
    edges: &BTreeMap<(usize, usize), f64>,
    max_group: usize,
) -> BTreeMap<usize, Vec<usize>> {
    let mut parent: Vec<usize> = (0..n).collect();
    let mut comps: BTreeMap<usize, Vec<usize>> = BTreeMap::new();
    for &(_, a, b) in top_pairs {
        comps.entry(a).or_insert_with(|| vec![a]);
        comps.entry(b).or_insert_with(|| vec![b]);
        let ra = find_root(&mut parent, a);
        let rb = find_root(&mut parent, b);
        if ra == rb {
            continue;
        }
        let ma = &comps[&ra];
        let mb = &comps[&rb];
        if ma.len() + mb.len() > max_group {
            continue;
        }
        let coherent = ma.iter().all(|&x| {
            mb.iter().all(|&y| {
                let key = if x < y { (x, y) } else { (y, x) };
                edges.contains_key(&key)
            })
        });
        if !coherent {
            continue;
        }
        let mut merged = comps.remove(&rb).unwrap_or_default();
        if let Some(target) = comps.get_mut(&ra) {
            target.append(&mut merged);
            target.sort_unstable();
        }
        parent[rb] = ra;
    }
    comps
}

fn build_group(mem: &[usize], units: &[(String, AstFeat)]) -> (Group, bool) {
    let mut best_sim = 0.0f64;
    let mut best_dec = 0usize;
    let mut num_diff = false;
    let mut diff_nums = Vec::new();
    for i in 0..mem.len() {
        for j in (i + 1)..mem.len() {
            let m = pair_ast_metrics(&units[mem[i]].1, &units[mem[j]].1);
            if m.skel_sim > best_sim {
                best_sim = m.skel_sim;
                best_dec = m.dec_shared;
            }
            if m.num_diff && !num_diff {
                num_diff = true;
                diff_nums = m.diff_nums.into_iter().map(|v| format!("{v}")).collect();
            }
        }
    }
    let refs: Vec<&AstFeat> = mem.iter().map(|&idx| &units[idx].1).collect();
    let pc = group_producer_consumer(&refs);
    let mut members: Vec<String> = mem.iter().map(|&idx| units[idx].0.clone()).collect();
    members.sort();
    let group = Group {
        source: LayerSource {
            name: NAME.to_string(),
            version: VERSION,
        },
        members,
        score: round4(best_sim.min(1.0)),
        evidence: format!("ast_skel:{best_sim:.2}"),
        extra: GroupExtra {
            numeric_diff: Some(num_diff),
            diff_numbers: diff_nums,
            ast_skel_sim: Some(round4(best_sim)),
            ast_dec_shared: Some(best_dec),
            ast_num_diff: Some(num_diff),
            producer_consumer: Some(pc),
            ..Default::default()
        },
    };
    (group, pc)
}

pub fn run(
    data: &Dataset,
    params: &AstShapeParams,
    ast_cache: &AstCache,
) -> (Vec<Group>, LayerDiagnostics) {
    let units = collect_shingled_units(data, params.min_shingles, ast_cache);
    let n = units.len();
    if n < 2 {
        return (
            Vec::new(),
            LayerDiagnostics {
                name: NAME.to_string(),
                version: VERSION,
                units: n,
                ..Default::default()
            },
        );
    }

    let (top_pairs, edges) = find_top_pairs(&units, params);
    let comps = cluster_pairs(n, &top_pairs, &edges, params.max_group);
    let mut groups = Vec::new();
    let mut pc_groups = 0usize;
    for mem in comps.into_values() {
        if mem.len() < 2 {
            continue;
        }
        let (group, pc) = build_group(&mem, &units);
        if pc {
            pc_groups += 1;
        }
        groups.push(group);
    }
    groups.sort_by(|a, b| {
        b.score
            .total_cmp(&a.score)
            .then_with(|| b.members.len().cmp(&a.members.len()))
            .then_with(|| a.members.cmp(&b.members))
    });

    let diag = LayerDiagnostics {
        name: NAME.to_string(),
        version: VERSION,
        units: n,
        groups: groups.len(),
        ast_parsed_groups: groups.len(),
        pc_groups,
        ..Default::default()
    };
    (groups, diag)
}
