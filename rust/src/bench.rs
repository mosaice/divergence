//! 离线回归基准（`dv bench`，除 `--out` 外只读 INV-7）：逐克隆评估 5 种植入变异族。

use std::collections::{BTreeMap, BTreeSet};
use std::path::Path;
use std::sync::OnceLock;
use std::time::Instant;

use regex::Regex;
use serde::Serialize;

static NUM_RE: OnceLock<Option<Regex>> = OnceLock::new();

use crate::algo::{ast_shape, fieldset, samename, Group};
use crate::ast_engine::AstCache;
use crate::config::Config;
use crate::dataset::{Dataset, FileId, SamenameEntry, SymId, Unit, UnitId};
use crate::i18n::Lang;
use crate::layout::Layout;
use crate::model::parse_member;
use crate::store;

const VARIANTS: &[&str] = &[
    "copy",
    "rename",
    "rename_fields",
    "const_change",
    "rename_fields_const",
];

struct XorShift64(u64);

impl XorShift64 {
    fn new(seed: u64) -> Self {
        Self(if seed == 0 {
            0x9E37_79B9_7F4A_7C15
        } else {
            seed
        })
    }

    fn next_u64(&mut self) -> u64 {
        let mut x = self.0;
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
        self.0 = x;
        x
    }

    fn shuffle<T>(&mut self, slice: &mut [T]) {
        for i in (1..slice.len()).rev() {
            let j = (self.next_u64() as usize) % (i + 1);
            slice.swap(i, j);
        }
    }
}

#[derive(Debug, Clone, Serialize)]
pub struct RecallSummary {
    pub overall: f64,
    pub hits: usize,
    pub total: usize,
    pub by_variant: BTreeMap<String, f64>,
}

#[derive(Debug, Clone, Serialize)]
pub struct CostSummary {
    pub baseline_seconds: f64,
    pub seconds: f64,
    pub runs: usize,
    pub groups: usize,
}

#[derive(Debug, Clone, Serialize)]
pub struct LabelsSummary {
    pub verdict_files_total: usize,
    pub fresh_matched: usize,
    pub stale_ignored: usize,
    pub orphan_ignored: usize,
}

#[derive(Debug, Clone, Serialize)]
pub struct BenchReport {
    pub seed: u64,
    pub clones: usize,
    pub units_sampled: usize,
    pub recall: BTreeMap<String, RecallSummary>,
    pub cost: BTreeMap<String, CostSummary>,
    pub labels: LabelsSummary,
}

fn round4(v: f64) -> f64 {
    ((v * 10_000.0).round()) / 10_000.0
}

fn mutate_number_in_span(lines: &[String], start0: usize, end0: usize) -> Vec<String> {
    let Some(num_re) = NUM_RE
        .get_or_init(|| Regex::new(r"\b(\d+(?:\.\d+)?)\b").ok())
        .as_ref()
    else {
        return lines.to_vec();
    };
    let mut out = lines.to_vec();
    if out.is_empty() {
        return out;
    }
    let lo = start0.min(out.len().saturating_sub(1));
    let hi = end0.min(out.len().saturating_sub(1));
    for line in out.iter_mut().take(hi + 1).skip(lo) {
        if let Some(m) = num_re.find(line) {
            let raw = m.as_str();
            if raw == "0" || raw == "1" {
                continue;
            }
            let repl = if raw.contains('.') {
                format!("{raw}9")
            } else {
                let n = raw.parse::<u64>().unwrap_or(42);
                (n.saturating_add(7)).to_string()
            };
            let mut updated = String::new();
            updated.push_str(&line[..m.start()]);
            updated.push_str(&repl);
            updated.push_str(&line[m.end()..]);
            *line = updated;
            break;
        }
    }
    out
}

fn clone_with_variant(
    base: &Dataset,
    uid: usize,
    idx: usize,
    variant: &str,
) -> (Dataset, String, String) {
    let mut ds = base.clone_for_bench();
    let orig = &base.units[uid];
    let orig_path = &base.files[orig.file.0 as usize];
    let ext = Path::new(orig_path)
        .extension()
        .and_then(|e| e.to_str())
        .unwrap_or("ts");
    let clone_path = format!("src/__bench_clone_{idx}_{variant}.{ext}");
    let new_fid = FileId(ds.files.len() as u32);
    ds.files.push(clone_path.clone());
    ds.file_ids.insert(clone_path.clone(), new_fid);

    let rename_fn = variant != "copy";
    let rename_fields = variant == "rename_fields" || variant == "rename_fields_const";
    let change_const = variant == "const_change" || variant == "rename_fields_const";

    let clone_name = if rename_fn {
        format!("{}_dvclone{idx}", orig.name)
    } else {
        orig.name.clone()
    };
    let new_uid = UnitId(ds.units.len() as u32);
    ds.units.push(Unit {
        file: new_fid,
        start0: orig.start0,
        end0: orig.end0,
        name: clone_name.clone(),
        desc: format!("{clone_name}()."),
        full_sym: format!("bench {clone_path}/{clone_name}()."),
    });
    ds.samename_entries.push(SamenameEntry {
        file: new_fid,
        start1: orig.start0 + 1,
        end1: orig.end0 + 1,
        name: clone_name.clone(),
    });

    for (pos, &u) in base.ref_u.iter().enumerate() {
        if u.0 as usize != uid {
            continue;
        }
        let sid = base.ref_s[pos];
        if !rename_fields {
            ds.ref_u.push(new_uid);
            ds.ref_s.push(sid);
        } else {
            let new_desc = format!(
                "{}_rf{idx}.",
                base.sym_desc[sid.0 as usize].trim_end_matches('.')
            );
            let new_full = format!("bench/{new_desc}");
            let new_sid = match ds.sym_ids.get(&new_full) {
                Some(&existing) => existing,
                None => {
                    let s = SymId(ds.sym_desc.len() as u32);
                    ds.sym_desc.push(new_desc);
                    ds.sym_full.push(new_full.clone());
                    ds.defined.insert(new_full.clone());
                    ds.sym_ids.insert(new_full, s);
                    s
                }
            };
            ds.ref_u.push(new_uid);
            ds.ref_s.push(new_sid);
        }
    }

    if let Some(src_lines) = base.sources.lines(orig_path) {
        let mut owned: Vec<String> = src_lines.iter().cloned().collect();
        if change_const {
            owned = mutate_number_in_span(&owned, orig.start0 as usize, orig.end0 as usize);
        }
        ds.sources.insert_synthetic(&clone_path, owned);
    }
    let orig_key = format!("{orig_path}:{}", orig.name);
    let clone_key = format!("{clone_path}:{clone_name}");
    (ds, orig_key, clone_key)
}

fn run_layer(name: &str, ds: &Dataset, cache: &AstCache) -> Result<(Vec<Group>, String), String> {
    let base = name.split('@').next().unwrap_or(name).trim();
    match base {
        "samename" => {
            let (g, d) = samename::run(ds, 2);
            Ok((g, format!("{}@{}", d.name, d.version)))
        }
        "fieldset" => {
            let (g, d) = fieldset::run(ds, &fieldset::FieldsetParams::default(), cache);
            Ok((g, format!("{}@{}", d.name, d.version)))
        }
        "ast_shape" => {
            let (g, d) = ast_shape::run(ds, &ast_shape::AstShapeParams::default(), cache);
            Ok((g, format!("{}@{}", d.name, d.version)))
        }
        other => Err(format!("未知算法层：{other}")),
    }
}

fn group_has_both(groups: &[Group], orig_key: &str, clone_key: &str) -> bool {
    groups.iter().any(|g| {
        let keys: BTreeSet<String> = g
            .members
            .iter()
            .map(|m| {
                let p = parse_member(m);
                format!("{}:{}", p.path, p.name)
            })
            .collect();
        keys.contains(orig_key) && keys.contains(clone_key)
    })
}

fn summarize_labels(repo: &Path) -> LabelsSummary {
    let layout = Layout::new(repo, None);
    let bundles = store::read_bundles_json(&layout).unwrap_or_default();
    let cand_keys: Option<BTreeSet<String>> = store::read_candidates(&layout)
        .ok()
        .map(|cs| cs.into_iter().map(|c| c.key).collect());
    let mut verdict_files_total = 0usize;
    let mut fresh_matched = 0usize;
    let mut stale_ignored = 0usize;
    let mut orphan_ignored = 0usize;
    if let Ok(entries) = std::fs::read_dir(&layout.judge_dir) {
        for entry in entries.flatten() {
            let p = entry.path();
            if p.extension().and_then(|s| s.to_str()) != Some("json") {
                continue;
            }
            let stem = p.file_stem().and_then(|s| s.to_str()).unwrap_or("");
            if stem.len() != 16 || !stem.bytes().all(|b| b.is_ascii_hexdigit()) {
                continue;
            }
            verdict_files_total += 1;
            let in_cands = match &cand_keys {
                Some(ks) => ks.contains(stem),
                None => true,
            };
            let Some(expected_sha) = bundles.get(stem).filter(|_| in_cands) else {
                orphan_ignored += 1;
                continue;
            };
            let Ok(raw) = store::read_json_value(&p) else {
                stale_ignored += 1;
                continue;
            };
            let ok = raw.get("key").and_then(serde_json::Value::as_str) == Some(stem)
                && raw.get("bundle_sha").and_then(serde_json::Value::as_str)
                    == Some(expected_sha.as_str())
                && raw.get("prompt_sha").and_then(serde_json::Value::as_str)
                    == Some(crate::judge::prompt_sha());
            if ok {
                fresh_matched += 1;
            } else {
                stale_ignored += 1;
            }
        }
    }
    LabelsSummary {
        verdict_files_total,
        fresh_matched,
        stale_ignored,
        orphan_ignored,
    }
}

pub fn run(
    repo: &Path,
    index_path: &Path,
    cfg: &Config,
    layers: &[String],
    clones: usize,
    seed: u64,
) -> Result<BenchReport, String> {
    let base = Dataset::build(&[index_path.to_path_buf()], repo, cfg).map_err(|e| e.to_string())?;
    let mut idxs: Vec<usize> = (0..base.units.len()).collect();
    let mut rng = XorShift64::new(seed);
    rng.shuffle(&mut idxs);
    idxs.truncate(clones.min(idxs.len()));

    let cache = AstCache::new();
    let mut recall_map = BTreeMap::new();
    let mut cost_map = BTreeMap::new();

    for layer in layers {
        let t_base = Instant::now();
        let (base_groups, label) = run_layer(layer, &base, &cache)?;
        let baseline_sec = t_base.elapsed().as_secs_f64();

        let t_all = Instant::now();
        let mut runs = 1usize;
        let mut total_hits = 0usize;
        let mut total_trials = 0usize;
        let mut by_variant = BTreeMap::new();
        for &variant in VARIANTS {
            let mut vhits = 0usize;
            for (ci, &uid) in idxs.iter().enumerate() {
                let (ds, orig_key, clone_key) = clone_with_variant(&base, uid, ci, variant);
                let (gs, _) = run_layer(layer, &ds, &cache)?;
                runs += 1;
                total_trials += 1;
                if group_has_both(&gs, &orig_key, &clone_key) {
                    vhits += 1;
                    total_hits += 1;
                }
            }
            let rate = if idxs.is_empty() {
                0.0
            } else {
                round4(vhits as f64 / idxs.len() as f64)
            };
            by_variant.insert(variant.to_string(), rate);
        }
        let overall = if total_trials == 0 {
            0.0
        } else {
            round4(total_hits as f64 / total_trials as f64)
        };
        recall_map.insert(
            label.clone(),
            RecallSummary {
                overall,
                hits: total_hits,
                total: total_trials,
                by_variant,
            },
        );
        cost_map.insert(
            label,
            CostSummary {
                baseline_seconds: round4(baseline_sec),
                seconds: round4(baseline_sec + t_all.elapsed().as_secs_f64()),
                runs,
                groups: base_groups.len(),
            },
        );
    }

    Ok(BenchReport {
        seed,
        clones,
        units_sampled: idxs.len(),
        recall: recall_map,
        cost: cost_map,
        labels: summarize_labels(repo),
    })
}

pub fn render_text_lang(rep: &BenchReport, lang: Lang) -> String {
    let mut lines = vec![if lang.is_zh() {
        format!(
            "bench（seed={}，采样 {} 个单元，每层 5 种变异族）",
            rep.seed, rep.units_sampled
        )
    } else {
        format!(
            "bench (seed={}, sampled {} units, 5 mutation variants per layer)",
            rep.seed, rep.units_sampled
        )
    }];
    for (label, r) in &rep.recall {
        let parts: Vec<String> = r
            .by_variant
            .iter()
            .map(|(k, v)| format!("{k}={v:.4}"))
            .collect();
        lines.push(if lang.is_zh() {
            format!(
                "  {label}: overall={:.4}（{}/{}） {}",
                r.overall,
                r.hits,
                r.total,
                parts.join(" ")
            )
        } else {
            format!(
                "  {label}: overall={:.4} ({}/{}) {}",
                r.overall,
                r.hits,
                r.total,
                parts.join(" ")
            )
        });
    }
    lines.join("\n") + "\n"
}

pub fn render_text(rep: &BenchReport) -> String {
    render_text_lang(rep, Lang::Zh)
}
