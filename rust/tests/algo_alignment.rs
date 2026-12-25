//! Seam 2 unit tests for Rust v7 algorithm alignment:
//! `round4`, `fieldset`, `ast_shape`, `overlap`, and `dataset`.

use std::collections::{BTreeSet, HashMap, HashSet};
use std::fs;
use std::path::Path;

use divergence::algo::ast_shape::{self, AstShapeParams};
use divergence::algo::fieldset::{self, FieldsetParams};
use divergence::algo::overlap::{self, OverlapParams};
use divergence::algo::{fmt_diff_num, round4, Group, GroupExtra, LayerSource};
use divergence::ast_engine::{group_ast_metrics, parse_functions, AstCache, AstFeat};
use divergence::config::Config;
use divergence::dataset::{Dataset, FileId, SourceCache, SymId, Unit, UnitId};
use divergence::indexfile::{ScipDocument, ScipOccurrence};
use prost::Message;

fn encode_varint(mut val: u64, out: &mut Vec<u8>) {
    loop {
        let mut byte = (val & 0x7f) as u8;
        val >>= 7;
        if val != 0 {
            byte |= 0x80;
        }
        out.push(byte);
        if val == 0 {
            break;
        }
    }
}

fn write_scip_file(path: &Path, docs: &[ScipDocument]) {
    let mut buf = Vec::new();
    for doc in docs {
        let bytes = doc.encode_to_vec();
        encode_varint((2 << 3) | 2, &mut buf);
        encode_varint(bytes.len() as u64, &mut buf);
        buf.extend_from_slice(&bytes);
    }
    fs::write(path, buf).expect("write binary scip");
}

fn make_dataset(repo: &Path, files: &[(&str, &str)], units: Vec<Unit>) -> Dataset {
    let mut file_list = Vec::new();
    let mut file_ids = HashMap::new();
    for (idx, (rel, content)) in files.iter().enumerate() {
        let full = repo.join(rel);
        if let Some(parent) = full.parent() {
            fs::create_dir_all(parent).expect("mkdir");
        }
        fs::write(&full, content).expect("write source");
        file_list.push((*rel).to_string());
        file_ids.insert((*rel).to_string(), FileId(idx as u32));
    }
    Dataset {
        files: file_list,
        file_ids,
        units,
        sym_desc: Vec::new(),
        sym_full: Vec::new(),
        sym_ids: HashMap::new(),
        ref_u: Vec::new(),
        ref_s: Vec::new(),
        defined: HashSet::new(),
        impl_bases: HashMap::new(),
        samename_entries: Vec::new(),
        ndocs: files.len(),
        sources: SourceCache::new(repo),
    }
}

fn add_symbol(ds: &mut Dataset, full: &str, desc: &str) -> SymId {
    let sid = SymId(ds.sym_desc.len() as u32);
    ds.sym_desc.push(desc.to_string());
    ds.sym_full.push(full.to_string());
    ds.sym_ids.insert(full.to_string(), sid);
    ds.defined.insert(full.to_string());
    sid
}

fn make_group(
    layer: &str,
    version: u32,
    members: &[&str],
    score: f64,
    evidence: &str,
    extra: GroupExtra,
) -> Group {
    Group {
        source: LayerSource {
            name: layer.to_string(),
            version,
        },
        members: members.iter().map(|s| (*s).to_string()).collect(),
        score,
        evidence: evidence.to_string(),
        extra,
    }
}

#[test]
fn round4_uses_exact_decimal_half_to_even() {
    assert_eq!(round4(0.03125), 0.0312);
    assert_eq!(round4(0.09375), 0.0938);
    assert_eq!(round4(0.00015), 0.0001);
    let zero = round4(-0.0);
    assert_eq!(zero, 0.0);
    assert!(zero.is_sign_positive());
    assert_eq!(fmt_diff_num(-0.0), "0");
    assert_eq!(fmt_diff_num(0.0), "0");
    assert_eq!(fmt_diff_num(100.0), "100");
    assert_eq!(fmt_diff_num(0.1234567), "0.123457");
    assert_eq!(fmt_diff_num(1e16), "1e+16");
    assert_eq!(fmt_diff_num(1e-7), "1e-07");
}

#[test]
fn fieldset_uses_short_name_and_deterministic_feat_name_tiebreak() {
    let tmp = tempfile::tempdir().expect("tempdir");
    let src_a = "def calc_a(o):\n    if o.zeta > 10:\n        return o.alpha + 1\n    return 0\n";
    let src_b = "def calc_b(o):\n    if o.zeta > 10:\n        return o.alpha + 2\n    return 0\n";
    let mut ds = make_dataset(
        tmp.path(),
        &[("a.py", src_a), ("b.py", src_b)],
        vec![
            Unit {
                file: FileId(0),
                start0: 0,
                end0: 3,
                name: "calc_a".to_string(),
                desc: "calc_a().".to_string(),
                full_sym: "scip-python python pkg 1 a/calc_a().".to_string(),
            },
            Unit {
                file: FileId(1),
                start0: 0,
                end0: 3,
                name: "calc_b".to_string(),
                desc: "calc_b().".to_string(),
                full_sym: "scip-python python pkg 1 b/calc_b().".to_string(),
            },
        ],
    );
    // Intentionally give `zeta` a lexicographically EARLIER full_sym than `alpha`
    // while both have identical df (2) and therefore identical IDF.
    let s_zeta = add_symbol(
        &mut ds,
        "scip-python python pkg 1 AModel#zeta.",
        "AModel#zeta.",
    );
    let s_alpha = add_symbol(
        &mut ds,
        "scip-python python pkg 1 ZModel#alpha.",
        "ZModel#alpha.",
    );
    // Add a 3rd dummy unit so df=2 < n_units=3 yields positive IDF for both features.
    ds.units.push(Unit {
        file: FileId(0),
        start0: 0,
        end0: 0,
        name: "other".to_string(),
        desc: "other().".to_string(),
        full_sym: "scip-python python pkg 1 a/other().".to_string(),
    });
    for u in [UnitId(0), UnitId(1)] {
        ds.ref_u.push(u);
        ds.ref_s.push(s_zeta);
        ds.ref_u.push(u);
        ds.ref_s.push(s_alpha);
    }

    let cache = AstCache::new();
    let (groups, _diag) = fieldset::run(&ds, &FieldsetParams::default(), &cache);
    assert_eq!(groups.len(), 1);
    let ev = &groups[0].evidence;
    assert!(
        ev.starts_with("fields:alpha,zeta"),
        "expected short_name sorted by feat_name on tied IDF, got: {ev}"
    );
}

#[test]
fn fieldset_merges_diff_nums_across_pairs_and_lexical() {
    let tmp = tempfile::tempdir().expect("tempdir");
    // Lexical literals give ["10","2","20","30","4"]; AST dec_nums on f2 adds 0 (skipped by lexical
    // as a common literal), verifying AST + lexical diff_nums merge across pairs.
    let src0 = "def f0(x, y, z):\n    if x > 10:\n        return x * 2\n    return 0\n";
    let src1 = "def f1(x, a, b):\n    if x > 20:\n        return x * 2\n    return 0\n";
    let src2 = concat!(
        "def f2(x, y, z):\n",
        "    if x > 30 and y > 0 and z == 'tier':\n",
        "        for i in range(x):\n",
        "            x = x + i\n",
        "        return x * 4\n",
        "    return 0\n",
    );
    let src_extra = "def f3():\n    return 0\n";
    let mut ds = make_dataset(
        tmp.path(),
        &[
            ("f0.py", src0),
            ("f1.py", src1),
            ("f2.py", src2),
            ("f3.py", src_extra),
        ],
        vec![
            Unit {
                file: FileId(0),
                start0: 0,
                end0: 3,
                name: "f0".to_string(),
                desc: "f0().".to_string(),
                full_sym: "scip-python python pkg 1 f0/f0().".to_string(),
            },
            Unit {
                file: FileId(1),
                start0: 0,
                end0: 3,
                name: "f1".to_string(),
                desc: "f1().".to_string(),
                full_sym: "scip-python python pkg 1 f1/f1().".to_string(),
            },
            Unit {
                file: FileId(2),
                start0: 0,
                end0: 5,
                name: "f2".to_string(),
                desc: "f2().".to_string(),
                full_sym: "scip-python python pkg 1 f2/f2().".to_string(),
            },
            Unit {
                file: FileId(3),
                start0: 0,
                end0: 1,
                name: "f3".to_string(),
                desc: "f3().".to_string(),
                full_sym: "scip-python python pkg 1 f3/f3().".to_string(),
            },
        ],
    );
    // Add shared symbols across f0, f1, f2 so complete-link puts all 3 into one group.
    let s1 = add_symbol(
        &mut ds,
        "scip-python python pkg 1 Order#amount.",
        "Order#amount.",
    );
    let s2 = add_symbol(
        &mut ds,
        "scip-python python pkg 1 Order#rate.",
        "Order#rate.",
    );
    for u in [UnitId(0), UnitId(1), UnitId(2)] {
        ds.ref_u.push(u);
        ds.ref_s.push(s1);
        ds.ref_u.push(u);
        ds.ref_s.push(s2);
    }
    // Give f0 a lexical-only number via a comment-free extra line or ensure lexical + AST diff merge:
    // Here lexical literals on f0={10,2}, f1={20,2}, f2={30,4} give lexical union-inter = ["10","2","20","30","4"].
    // Also add 0 in AST dec_nums of f2 (which lexical skips as common literal!) so AST diff_nums adds "0".
    let cache = AstCache::new();
    let (groups, _diag) = fieldset::run(&ds, &FieldsetParams::default(), &cache);
    assert_eq!(groups.len(), 1);
    let extra = &groups[0].extra;
    assert_eq!(extra.numeric_diff, Some(true));
    assert!(
        extra.diff_numbers.contains(&"0".to_string()),
        "expected AST diff_nums ('0') merged with lexical diff_nums, got: {:?}",
        extra.diff_numbers
    );
    assert!(
        extra.diff_numbers.contains(&"10".to_string())
            && extra.diff_numbers.contains(&"20".to_string())
            && extra.diff_numbers.contains(&"30".to_string()),
        "expected cross-pair diff_numbers merged, got: {:?}",
        extra.diff_numbers
    );
}

#[test]
fn fieldset_decouples_best_dec_from_best_skel_pair() {
    let tmp = tempfile::tempdir().expect("tempdir");
    // u0 & u1: identical skeleton (skel_sim=1.0), completely disjoint dec_syms & dec_nums -> dec_shared=0
    // u0 & u2: different skeleton (skel_sim<1.0), both use alpha, gamma, delta -> dec_shared=3
    let src0 = "def f0(alpha, gamma, delta):\n    if alpha > 10 and gamma > 20 and delta > 30:\n        return alpha * 2\n    return 0\n";
    let src1 = "def f1(beta, p, q):\n    if beta > 40 and p > 50 and q > 60:\n        return beta * 3\n    return 0\n";
    let src2 = concat!(
        "def f2(alpha, gamma, delta):\n",
        "    if alpha > 70 and gamma > 80 and delta > 90:\n",
        "        for i in range(alpha):\n",
        "            alpha = alpha + i\n",
        "        return alpha * 4\n",
        "    return 0\n",
    );
    let src3 = "def f3():\n    return 0\n";
    let mut ds = make_dataset(
        tmp.path(),
        &[
            ("f0.py", src0),
            ("f1.py", src1),
            ("f2.py", src2),
            ("f3.py", src3),
        ],
        vec![
            Unit {
                file: FileId(0),
                start0: 0,
                end0: 3,
                name: "f0".to_string(),
                desc: "f0().".to_string(),
                full_sym: "scip-python python pkg 1 f0/f0().".to_string(),
            },
            Unit {
                file: FileId(1),
                start0: 0,
                end0: 3,
                name: "f1".to_string(),
                desc: "f1().".to_string(),
                full_sym: "scip-python python pkg 1 f1/f1().".to_string(),
            },
            Unit {
                file: FileId(2),
                start0: 0,
                end0: 5,
                name: "f2".to_string(),
                desc: "f2().".to_string(),
                full_sym: "scip-python python pkg 1 f2/f2().".to_string(),
            },
            Unit {
                file: FileId(3),
                start0: 0,
                end0: 1,
                name: "f3".to_string(),
                desc: "f3().".to_string(),
                full_sym: "scip-python python pkg 1 f3/f3().".to_string(),
            },
        ],
    );
    let s1 = add_symbol(&mut ds, "scip-python python pkg 1 M#k1.", "M#k1.");
    let s2 = add_symbol(&mut ds, "scip-python python pkg 1 M#k2.", "M#k2.");
    for u in [UnitId(0), UnitId(1), UnitId(2)] {
        ds.ref_u.push(u);
        ds.ref_s.push(s1);
        ds.ref_u.push(u);
        ds.ref_s.push(s2);
    }
    let cache = AstCache::new();
    let (groups, _diag) = fieldset::run(&ds, &FieldsetParams::default(), &cache);
    assert_eq!(groups.len(), 1);
    assert_eq!(groups[0].extra.ast_skel_sim, Some(1.0));
    assert_eq!(
        groups[0].extra.ast_dec_shared,
        Some(3),
        "best_dec must be max(dec_s) across all pairs, decoupled from best_skel pair"
    );
}

#[test]
fn ast_shape_rare_fallback_and_evidence_format() {
    let tmp = tempfile::tempdir().expect("tempdir");
    // 3 identical-shape functions; with df_floor=2, every shingle has df=3 > df_cut=2,
    // so `rare` is empty and fallback MUST kick in without skipping df > df_cut.
    let body = concat!(
        "def rule(x, y):\n",
        "    if x.total >= 100 and y.flag:\n",
        "        z = x.total * 0.8\n",
        "        return z + 1\n",
        "    return x.total\n",
    );
    let ds = make_dataset(
        tmp.path(),
        &[("a.py", body), ("b.py", body), ("c.py", body)],
        vec![
            Unit {
                file: FileId(0),
                start0: 0,
                end0: 4,
                name: "rule".to_string(),
                desc: "rule().".to_string(),
                full_sym: "scip-python python pkg 1 a/rule().".to_string(),
            },
            Unit {
                file: FileId(1),
                start0: 0,
                end0: 4,
                name: "rule".to_string(),
                desc: "rule().".to_string(),
                full_sym: "scip-python python pkg 1 b/rule().".to_string(),
            },
            Unit {
                file: FileId(2),
                start0: 0,
                end0: 4,
                name: "rule".to_string(),
                desc: "rule().".to_string(),
                full_sym: "scip-python python pkg 1 c/rule().".to_string(),
            },
        ],
    );
    let params = AstShapeParams {
        min_shingles: 4,
        min_sim: 0.65,
        max_df: 0.05,
        max_df_abs: 2,
        df_floor: 2,
        top: 50,
        max_group: 20,
    };
    let cache = AstCache::new();
    let (groups, _diag) = ast_shape::run(&ds, &params, &cache);
    assert_eq!(
        groups.len(),
        1,
        "rare empty fallback must still produce group"
    );
    assert_eq!(groups[0].members.len(), 3);
    assert!(
        groups[0].evidence.starts_with("ast_skel:1.00;shingles:"),
        "expected ast_skel:{{best_sim:.2}};shingles:{{min_sh}}, got: {}",
        groups[0].evidence
    );
}

#[test]
fn ast_shape_top_only_edges_and_min_heap_smallest_pair_tiebreak() {
    let tmp = tempfile::tempdir().expect("tempdir");
    // 3 identical-skeleton functions -> pairs (0,1), (0,2), (1,2) all have sim=1.0.
    // With top=1, min-heap MUST keep smallest (a,b) = (0,1) -> a.py and b.py.
    // With top=2, only (0,1) and (0,2) are in `top`; (1,2) is NOT in `top` edges,
    // so complete-link MUST NOT merge {0,1,2} into a 3-member cluster!
    let body = concat!(
        "def rule(x, y):\n",
        "    if x.total >= 100 and y.flag:\n",
        "        z = x.total * 0.8\n",
        "        return z + 1\n",
        "    return x.total\n",
    );
    let ds = make_dataset(
        tmp.path(),
        &[("a.py", body), ("b.py", body), ("c.py", body)],
        vec![
            Unit {
                file: FileId(0),
                start0: 0,
                end0: 4,
                name: "rule".to_string(),
                desc: "rule().".to_string(),
                full_sym: "scip-python python pkg 1 a/rule().".to_string(),
            },
            Unit {
                file: FileId(1),
                start0: 0,
                end0: 4,
                name: "rule".to_string(),
                desc: "rule().".to_string(),
                full_sym: "scip-python python pkg 1 b/rule().".to_string(),
            },
            Unit {
                file: FileId(2),
                start0: 0,
                end0: 4,
                name: "rule".to_string(),
                desc: "rule().".to_string(),
                full_sym: "scip-python python pkg 1 c/rule().".to_string(),
            },
        ],
    );
    let cache = AstCache::new();

    let params_top1 = AstShapeParams {
        min_shingles: 4,
        min_sim: 0.65,
        max_df: 0.05,
        max_df_abs: 200,
        df_floor: 8,
        top: 1,
        max_group: 20,
    };
    let (g1, _) = ast_shape::run(&ds, &params_top1, &cache);
    assert_eq!(g1.len(), 1);
    assert_eq!(
        g1[0].members,
        vec!["a.py:1-5:rule".to_string(), "b.py:1-5:rule".to_string()],
        "min-heap on equal sim must keep smallest (a, b)"
    );

    let params_top2 = AstShapeParams {
        top: 2,
        ..params_top1
    };
    let (g2, _) = ast_shape::run(&ds, &params_top2, &cache);
    assert_eq!(g2.len(), 1);
    assert_eq!(
        g2[0].members.len(),
        2,
        "Q7 #1: complete-link edges must be restricted to `top` pairs only"
    );
}

#[test]
fn overlap_ranking_9_tuple_and_norm_and_has_literals_and_determinism() {
    // 1. Test `has_literals` via evidence ("literals:") vs extra, plus `literal_diff`,
    //    `effective_num_diff` (suppressed by producer_consumer), `size`, and `members.join(";")`.
    let g_has_lit_ev = make_group(
        "fieldset",
        7,
        &["a1.py:1-2:f", "b1.py:1-2:f"],
        0.5,
        "fields:x;literals:str:CN",
        GroupExtra {
            literal_diff: Some(false),
            ..Default::default()
        },
    );
    let g_has_lit_and_diff = make_group(
        "fieldset",
        7,
        &["a2.py:1-2:f", "b2.py:1-2:f"],
        0.5,
        "fields:x",
        GroupExtra {
            has_literals: Some(true),
            literal_diff: Some(true),
            ..Default::default()
        },
    );
    let g_no_lit = make_group(
        "fieldset",
        7,
        &["a3.py:1-2:f", "b3.py:1-2:f"],
        0.5,
        "fields:x",
        GroupExtra::default(),
    );
    let g_no_lit_earlier_mem = make_group(
        "fieldset",
        7,
        &["a0.py:1-2:f", "b0.py:1-2:f"],
        0.5,
        "fields:x",
        GroupExtra::default(),
    );
    let cands = overlap::run(
        vec![
            g_no_lit,
            g_has_lit_ev,
            g_no_lit_earlier_mem,
            g_has_lit_and_diff,
        ],
        &OverlapParams::default(),
    );
    assert_eq!(cands.len(), 4);
    assert_eq!(
        cands[0].members[0], "a2.py:1-2:f",
        "has_literals+literal_diff wins at rank_strength=0.50"
    );
    assert_eq!(cands[0].extra.has_literals, Some(true));
    assert_eq!(
        cands[1].members[0], "a1.py:1-2:f",
        "has_literals via evidence second"
    );
    assert_eq!(cands[1].extra.has_literals, Some(true));
    assert_eq!(
        cands[2].members[0], "a0.py:1-2:f",
        "members.join(';') lex tiebreak"
    );
    assert_eq!(cands[3].members[0], "a3.py:1-2:f");

    // Exact rank_strength=0.0 tie (`0.0 + 0.08 - 0.08 == 0.0` with zero ULP drift):
    // `effective_num_diff=true` must outrank `has_literals+literal_diff`.
    let g_eff_nd = make_group(
        "fieldset",
        7,
        &["z1.py:1-2:f", "z2.py:1-2:f"],
        0.0,
        "fields:x",
        GroupExtra {
            numeric_diff: Some(true),
            same_base_impl: Some(true),
            ..Default::default()
        },
    );
    let g_lit_only = make_group(
        "fieldset",
        7,
        &["a1.py:1-2:f", "b1.py:1-2:f"],
        0.0,
        "fields:x;literals:str:CN",
        GroupExtra {
            has_literals: Some(true),
            literal_diff: Some(true),
            ..Default::default()
        },
    );
    let nd_cands = overlap::run(vec![g_lit_only, g_eff_nd], &OverlapParams::default());
    assert_eq!(nd_cands.len(), 2);
    assert_eq!(
        nd_cands[0].members[0], "z1.py:1-2:f",
        "effective_num_diff must outrank has_literals+literal_diff on equal rank_strength"
    );
}

#[test]
fn overlap_norm_score_position_and_deterministic_cluster_ordering() {
    // Two layers: fieldset has 2 groups (0.4, 0.8), ast_shape has 1 group (0.8).
    // For score=0.8:
    // - fieldset ordered=[0.4, 0.8] -> pct=1.0 -> norm=round4(0.5*1.0 + 0.5*0.8)=0.9
    // - ast_shape ordered=[0.8] -> len<=1 -> norm=0.8
    // Both have tier=0, same_file=false, rank_strength=0.8, all flags false ->
    // fieldset group MUST rank before ast_shape group due to higher norm (0.9 > 0.8)!
    let g_fs_low = make_group(
        "fieldset",
        7,
        &["z1.py:1-2:lo", "z2.py:1-2:lo"],
        0.4,
        "fields:lo",
        GroupExtra::default(),
    );
    let g_fs_hi = make_group(
        "fieldset",
        7,
        &["m1.py:1-2:hi", "m2.py:1-2:hi"],
        0.8,
        "fields:hi",
        GroupExtra::default(),
    );
    let g_ast_hi = make_group(
        "ast_shape",
        1,
        &["a1.py:1-2:hi", "a2.py:1-2:hi"],
        0.8,
        "ast_skel:0.80;shingles:10",
        GroupExtra::default(),
    );
    let cands = overlap::run(vec![g_ast_hi, g_fs_low, g_fs_hi], &OverlapParams::default());
    assert_eq!(cands.len(), 3);
    assert_eq!(
        cands[0].members[0], "m1.py:1-2:hi",
        "higher norm (0.9 vs 0.8) must win over earlier members ('a1.py')"
    );
    assert_eq!(cands[1].members[0], "a1.py:1-2:hi");

    // Cross-layer merge determinism: reversed input order must yield identical layers/sources/evidence/members.
    let fs_m = make_group(
        "fieldset",
        7,
        &["b.py:1-2:f", "a.py:1-2:f", "c.py:1-2:f"],
        0.7,
        "fields:x",
        GroupExtra::default(),
    );
    let sn_m = make_group(
        "samename",
        1,
        &["b.py:1-2:f", "a.py:1-2:f"],
        1.0,
        "name:f;files:2",
        GroupExtra::default(),
    );
    let r1 = overlap::run(vec![fs_m.clone(), sn_m.clone()], &OverlapParams::default());
    let r2 = overlap::run(vec![sn_m, fs_m], &OverlapParams::default());
    assert_eq!(r1.len(), 1);
    assert_eq!(r2.len(), 1);
    assert_eq!(
        r1[0].layers,
        vec!["fieldset".to_string(), "samename".to_string()]
    );
    assert_eq!(r1[0].layers, r2[0].layers);
    assert_eq!(r1[0].sources, r2[0].sources);
    // samename has 2 keys < fieldset's 3 keys -> cluster-size order puts samename evidence first
    assert_eq!(
        r1[0].evidence,
        "samename:name:f;files:2 | fieldset:fields:x"
    );
    assert_eq!(r1[0].evidence, r2[0].evidence);
    assert_eq!(
        r1[0].members,
        vec![
            "a.py:1-2:f".to_string(),
            "b.py:1-2:f".to_string(),
            "c.py:1-2:f".to_string()
        ]
    );
    assert_eq!(r1[0].members, r2[0].members);
}

#[test]
#[allow(clippy::approx_constant)]
fn fmt_diff_num_canonical_boundaries() {
    let cases: &[(f64, &str)] = &[
        (0.0, "0"),
        (-0.0, "0"),
        (1e-6, "0.000001"),
        (1e-5, "0.00001"),
        (2.5e-5, "0.000025"),
        (0.000_123_456, "0.000123"),
        (3.141_592_65, "3.141593"),
        (123.456_789, "123.456789"),
        (1234.5678, "1234.5678"),
        (1_000_000.0, "1000000"),
        (1_234_567.0, "1234567"),
        (1e-7, "1e-07"),
        (1e16, "1e+16"),
    ];
    for &(input, expected) in cases {
        assert_eq!(fmt_diff_num(input), expected, "fmt_diff_num({input:?})");
    }
}

#[test]
fn ast_decision_strings_count_unicode_chars_not_bytes() {
    let single_cjk =
        "export function check(x: string) {\n  if (x === \"是\") return 1;\n  return 0;\n}\n";
    let parsed_single = parse_functions("cjk1.ts", single_cjk.as_bytes());
    assert_eq!(parsed_single.len(), 1);
    assert!(
        parsed_single[0].feat.dec_strs.is_empty(),
        "single CJK char must be excluded by char count >= 2, got: {:?}",
        parsed_single[0].feat.dec_strs
    );

    let two_cjk =
        "export function check(x: string) {\n  if (x === \"是的\") return 1;\n  return 0;\n}\n";
    let parsed_two = parse_functions("cjk2.ts", two_cjk.as_bytes());
    assert_eq!(parsed_two.len(), 1);
    assert!(
        parsed_two[0].feat.dec_strs.contains("是的"),
        "two-char CJK string must be included in dec_strs"
    );
}

#[test]
fn extract_function_non_overlap_ranks_by_span_distance() {
    // Function `x` at lines 5..=6 (0 binops) vs lines 14..=40 (1 binop).
    // Query span 10..=12: both satisfy |start - 10| <= 5 (5 and 4),
    // and span distance |5-10|+|6-12| = 11 < |14-10|+|40-12| = 32, so lines 5..=6 must win.
    let mut lines = vec![String::new(); 40];
    lines[4] = "def x(a):".to_string(); // line 5
    lines[5] = "    return a".to_string(); // line 6 (0 binops)
    lines[13] = "def x(a):".to_string(); // line 14
    lines[14] = "    v = a + 1".to_string(); // line 15 (1 binop)
    for line in lines.iter_mut().take(39).skip(15) {
        *line = "    pass".to_string();
    }
    lines[39] = "    return v".to_string(); // line 40
    let src = format!("{}\n", lines.join("\n"));

    let cache = AstCache::new();
    let feat = cache
        .extract_function("span_tie.py", src.as_bytes(), 10, 12, "x")
        .expect("should match non-overlapping function within 5 lines");
    assert_eq!(
        feat.binops, 0,
        "non-overlap tie-break must rank by |s-s1|+|e-e1| (5..=6 dist 11 < 14..=40 dist 32)"
    );
}

#[test]
fn overlap_diff_numbers_follows_cluster_size_order_and_caps_at_six() {
    let g_fs_2 = make_group(
        "fieldset",
        7,
        &["a.py:1-2:f", "b.py:1-2:f"],
        0.7,
        "fields:x",
        GroupExtra {
            numeric_diff: Some(true),
            diff_numbers: vec!["5".to_string()],
            ..Default::default()
        },
    );
    let g_ast_3 = make_group(
        "ast_shape",
        1,
        &["a.py:1-2:f", "b.py:1-2:f", "c.py:1-2:f"],
        0.8,
        "ast_skel:0.80;shingles:10",
        GroupExtra {
            numeric_diff: Some(true),
            diff_numbers: vec!["7".to_string()],
            ..Default::default()
        },
    );
    let c1 = overlap::run(
        vec![g_ast_3.clone(), g_fs_2.clone()],
        &OverlapParams::default(),
    );
    let c2 = overlap::run(vec![g_fs_2, g_ast_3], &OverlapParams::default());
    assert_eq!(c1.len(), 1);
    assert_eq!(c2.len(), 1);
    assert_eq!(
        c1[0].extra.diff_numbers,
        vec!["5".to_string(), "7".to_string()]
    );
    assert_eq!(
        c2[0].extra.diff_numbers,
        vec!["5".to_string(), "7".to_string()]
    );

    // When merged diff_numbers exceed 6 items, deduplicate and keep first 6 in cluster-size order.
    let g_small = make_group(
        "fieldset",
        7,
        &["a.py:1-2:f", "b.py:1-2:f"],
        0.7,
        "fields:x",
        GroupExtra {
            numeric_diff: Some(true),
            diff_numbers: vec![
                "1".to_string(),
                "2".to_string(),
                "3".to_string(),
                "4".to_string(),
            ],
            ..Default::default()
        },
    );
    let g_large = make_group(
        "ast_shape",
        1,
        &["a.py:1-2:f", "b.py:1-2:f", "c.py:1-2:f"],
        0.8,
        "ast_skel:0.80;shingles:10",
        GroupExtra {
            numeric_diff: Some(true),
            diff_numbers: vec![
                "3".to_string(),
                "5".to_string(),
                "6".to_string(),
                "7".to_string(),
                "8".to_string(),
            ],
            ..Default::default()
        },
    );
    let capped = overlap::run(vec![g_large, g_small], &OverlapParams::default());
    assert_eq!(capped.len(), 1);
    assert_eq!(
        capped[0].extra.diff_numbers,
        vec!["1", "2", "3", "4", "5", "6"]
            .into_iter()
            .map(str::to_string)
            .collect::<Vec<_>>()
    );
}

#[test]
fn dataset_skips_samename_occurrences_with_empty_ranges() {
    let tmp = tempfile::tempdir().expect("tempdir");
    let scip_path = tmp.path().join("index.scip");
    let docs = vec![
        ScipDocument {
            relative_path: "a.py".to_string(),
            language: "python".to_string(),
            position_encoding: 1,
            symbols: Vec::new(),
            occurrences: vec![
                // Empty enclosing_range AND empty range -> MUST be skipped and NOT poison seen set
                ScipOccurrence {
                    range: Vec::new(),
                    enclosing_range: Vec::new(),
                    symbol: "scip-python python pkg 1 a/ghost().".to_string(),
                    symbol_roles: 1,
                },
                // Empty range first, then a real definition of `calc` later in same file
                ScipOccurrence {
                    range: Vec::new(),
                    enclosing_range: Vec::new(),
                    symbol: "scip-python python pkg 1 a/calc().".to_string(),
                    symbol_roles: 1,
                },
                ScipOccurrence {
                    range: vec![4, 0, 4, 10],
                    enclosing_range: vec![4, 0, 8, 0],
                    symbol: "scip-python python pkg 1 a/calc().".to_string(),
                    symbol_roles: 1,
                },
            ],
        },
        ScipDocument {
            relative_path: "b.py".to_string(),
            language: "python".to_string(),
            position_encoding: 1,
            symbols: Vec::new(),
            occurrences: vec![
                ScipOccurrence {
                    range: Vec::new(),
                    enclosing_range: Vec::new(),
                    symbol: "scip-python python pkg 1 b/ghost().".to_string(),
                    symbol_roles: 1,
                },
                ScipOccurrence {
                    range: vec![2, 0, 2, 10],
                    enclosing_range: vec![2, 0, 5, 0],
                    symbol: "scip-python python pkg 1 b/calc().".to_string(),
                    symbol_roles: 1,
                },
            ],
        },
    ];
    write_scip_file(&scip_path, &docs);
    let ds = Dataset::build(&[scip_path], tmp.path(), &Config::default()).expect("build dataset");
    let names: Vec<&str> = ds
        .samename_entries
        .iter()
        .map(|e| e.name.as_str())
        .collect();
    assert!(
        !names.contains(&"ghost"),
        "occurrences with empty enclosing_range and range must be skipped, got: {names:?}"
    );
    let calc_entries: Vec<(u32, u32)> = ds
        .samename_entries
        .iter()
        .filter(|e| e.name == "calc")
        .map(|e| (e.start1, e.end1))
        .collect();
    assert_eq!(
        calc_entries,
        vec![(5, 9), (3, 6)],
        "empty-range occurrence must not poison later valid definition in same file"
    );
}

#[test]
fn group_ast_metrics_handles_small_groups_max_aggregation_and_dedup_cap() {
    let make_feat = |syms: &[&str], nums: &[f64], skel: &[(&str, &str)]| AstFeat {
        branches: 1,
        compares: 1,
        binops: 0,
        cli_calls: 0,
        stmt_count: 2,
        has_rule_logic: true,
        dec_syms: syms.iter().map(|s| (*s).to_string()).collect(),
        dec_nums: nums.iter().map(|n| n.to_bits()).collect(),
        dec_strs: BTreeSet::new(),
        write_keys: BTreeSet::new(),
        read_keys: BTreeSet::new(),
        skel: skel
            .iter()
            .map(|(a, b)| ((*a).to_string(), (*b).to_string()))
            .collect(),
    };

    // <2 feats -> default zero metrics
    let empty = group_ast_metrics(&[]);
    assert_eq!(empty.dec_shared, 0);
    assert_eq!(empty.skel_sim, 0.0);
    assert!(!empty.num_diff);
    assert!(empty.diff_nums.is_empty());

    let a = make_feat(&["ctx"], &[1.0, 2.0], &[("IF", "CMP"), ("CMP", "RET")]);
    let single = group_ast_metrics(&[&a]);
    assert_eq!(single.dec_shared, 0);
    assert_eq!(single.skel_sim, 0.0);
    assert!(!single.num_diff);
    assert!(single.diff_nums.is_empty());

    // 3 feats: max skel_sim comes from (a, b)=1.0, max dec_shared comes from (b, c)=3,
    // diff_nums preserves pair iteration order with deduplication and caps at 6 items.
    let b = make_feat(
        &["ctx", "d1", "d2"],
        &[3.0, 4.0],
        &[("IF", "CMP"), ("CMP", "RET")],
    );
    let c = make_feat(
        &["ctx", "d1", "d2"],
        &[3.0, 5.0, 6.0, 7.0, 8.0],
        &[("IF", "CMP")],
    );
    let agg = group_ast_metrics(&[&a, &b, &c]);
    assert_eq!(agg.skel_sim, 1.0);
    assert_eq!(agg.dec_shared, 3);
    assert!(agg.num_diff);
    assert_eq!(
        agg.diff_nums,
        vec!["1", "2", "3", "4", "5", "6"]
            .into_iter()
            .map(str::to_string)
            .collect::<Vec<_>>()
    );
}
