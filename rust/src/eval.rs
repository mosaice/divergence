//! 真实标注评估（`dv eval`，只读 INV-7）：precision@k、AI 改判率、分层统计与 Cohen's kappa。

use std::collections::BTreeMap;
use std::fs;
use std::path::Path;

use serde::Serialize;
use serde_json::Value;

use crate::i18n::Lang;
use crate::protocol;
use crate::store::Fork;

#[derive(Debug, Clone, Serialize)]
pub struct PrecisionK {
    pub k: usize,
    pub total: usize,
    pub labeled: usize,
    pub positive: usize,
    pub precision: Option<f64>,
    pub precision_strict: Option<f64>,
}

#[derive(Debug, Clone, Serialize)]
pub struct BucketStat {
    pub labeled: usize,
    pub positive: usize,
    pub precision: Option<f64>,
}

#[derive(Debug, Clone, Serialize)]
pub struct Agreement {
    pub pairs: usize,
    pub agree: usize,
    pub rate: Option<f64>,
    pub kappa: Option<f64>,
}

#[derive(Debug, Clone, Serialize)]
pub struct EvalReport {
    pub snapshot: String,
    pub total_candidates: usize,
    pub labeled: usize,
    pub precision_at: Vec<PrecisionK>,
    pub ai_fork_reviewed: usize,
    pub ai_fork_overridden: usize,
    pub unreviewed_ai_fork: usize,
    pub pending_backlog: usize,
    pub stale: usize,
    pub by_origin: BTreeMap<String, BucketStat>,
    pub by_layers: BTreeMap<String, BucketStat>,
    pub by_score: BTreeMap<String, BucketStat>,
    pub by_size: BTreeMap<String, BucketStat>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub agreement: Option<Agreement>,
}

#[derive(Debug, Clone)]
pub struct LabelRow {
    pub label: String,
    pub origin: String,
}

fn parse_label_field(val: Option<&Value>, line_no: usize) -> Result<Option<String>, String> {
    match val {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(raw)) => {
            let norm = raw.trim().to_ascii_lowercase();
            match norm.as_str() {
                "" | "unknown" => Ok(None),
                "inconsistent" | "consistent" | "not_fork" => Ok(Some(norm)),
                other => Err(format!("labels 第 {line_no} 行含非法 label：{other:?}")),
            }
        }
        Some(_) => Err(format!("labels 第 {line_no} 行 label 必须是字符串或 null")),
    }
}

pub fn load_labels(path: &Path) -> Result<BTreeMap<String, LabelRow>, String> {
    let text =
        fs::read_to_string(path).map_err(|e| format!("读不到 labels {}：{e}", path.display()))?;
    let mut map = BTreeMap::new();
    for (i, line) in text.lines().enumerate() {
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        let line_no = i + 1;
        let val: Value = serde_json::from_str(trimmed)
            .map_err(|e| format!("labels 第 {line_no} 行 JSON 错误：{e}"))?;
        let key = val
            .get("key")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .ok_or_else(|| format!("labels 第 {line_no} 行缺少非空 key"))?;
        let Some(label) = parse_label_field(val.get("label"), line_no)? else {
            continue;
        };
        let origin = val
            .get("origin")
            .and_then(Value::as_str)
            .filter(|s| !s.is_empty())
            .unwrap_or("unknown")
            .to_string();
        map.insert(key.to_string(), LabelRow { label, origin });
    }
    Ok(map)
}

fn round4_opt(num: usize, den: usize) -> Option<f64> {
    if den == 0 {
        None
    } else {
        Some(((num as f64 / den as f64) * 10_000.0).round() / 10_000.0)
    }
}

fn bump_bucket(map: &mut BTreeMap<String, BucketStat>, key: String, positive: bool) {
    let entry = map.entry(key).or_insert(BucketStat {
        labeled: 0,
        positive: 0,
        precision: None,
    });
    entry.labeled += 1;
    if positive {
        entry.positive += 1;
    }
    entry.precision = round4_opt(entry.positive, entry.labeled);
}

fn score_bucket(score: f64) -> &'static str {
    if score < 0.5 {
        "<0.5"
    } else if score < 0.8 {
        "0.5-0.8"
    } else {
        ">=0.8"
    }
}

fn size_bucket(size: usize) -> &'static str {
    if size <= 3 {
        "2-3"
    } else if size <= 6 {
        "4-6"
    } else {
        "7+"
    }
}

fn compute_agreement(
    first: &BTreeMap<String, LabelRow>,
    second: &BTreeMap<String, LabelRow>,
) -> Agreement {
    let classes = ["inconsistent", "consistent", "not_fork"];
    let mut pairs = 0usize;
    let mut agree = 0usize;
    let mut c1: BTreeMap<&str, usize> = BTreeMap::new();
    let mut c2: BTreeMap<&str, usize> = BTreeMap::new();
    for (k, r1) in first {
        let Some(r2) = second.get(k) else {
            continue;
        };
        pairs += 1;
        if r1.label == r2.label {
            agree += 1;
        }
        *c1.entry(r1.label.as_str()).or_insert(0) += 1;
        *c2.entry(r2.label.as_str()).or_insert(0) += 1;
    }
    let rate = round4_opt(agree, pairs);
    let kappa = if pairs == 0 {
        None
    } else {
        let po = agree as f64 / pairs as f64;
        let pe: f64 = classes
            .iter()
            .map(|c| {
                let p1 = c1.get(c).copied().unwrap_or(0) as f64 / pairs as f64;
                let p2 = c2.get(c).copied().unwrap_or(0) as f64 / pairs as f64;
                p1 * p2
            })
            .sum();
        if (1.0 - pe).abs() < 1e-12 {
            Some(1.0)
        } else {
            Some((((po - pe) / (1.0 - pe)) * 10_000.0).round() / 10_000.0)
        }
    };
    Agreement {
        pairs,
        agree,
        rate,
        kappa,
    }
}

pub fn evaluate(
    snapshot_name: &str,
    forks: &[Fork],
    labels: &BTreeMap<String, LabelRow>,
    second: Option<&BTreeMap<String, LabelRow>>,
) -> EvalReport {
    let st = &protocol::spec().statuses;
    let mut precision_at = Vec::new();
    for k in [10usize, 25, 50] {
        let slice = &forks[..forks.len().min(k)];
        let mut labeled = 0usize;
        let mut positive = 0usize;
        for f in slice {
            if let Some(row) = labels.get(&f.key) {
                labeled += 1;
                if row.label == "inconsistent" {
                    positive += 1;
                }
            }
        }
        precision_at.push(PrecisionK {
            k,
            total: slice.len(),
            labeled,
            positive,
            precision: round4_opt(positive, labeled),
            precision_strict: round4_opt(positive, slice.len()),
        });
    }

    let mut labeled_total = 0usize;
    let mut ai_fork_reviewed = 0usize;
    let mut ai_fork_overridden = 0usize;
    let mut unreviewed_ai_fork = 0usize;
    let mut pending_backlog = 0usize;
    let mut stale = 0usize;
    let mut by_origin = BTreeMap::new();
    let mut by_layers = BTreeMap::new();
    let mut by_score = BTreeMap::new();
    let mut by_size = BTreeMap::new();

    for f in forks {
        if f.stale {
            stale += 1;
        }
        if f.state == st.action || f.state == st.pending {
            pending_backlog += 1;
        }
        let ai_v = f.ai.get("verdict").and_then(Value::as_str).unwrap_or("");
        let h_v = f.human.get("verdict").and_then(Value::as_str).unwrap_or("");
        if ai_v == "fork" {
            if h_v.is_empty() {
                unreviewed_ai_fork += 1;
            } else {
                ai_fork_reviewed += 1;
                let ai_c =
                    f.ai.get("consistent")
                        .and_then(Value::as_str)
                        .unwrap_or("unknown");
                let h_c = f
                    .human
                    .get("consistent")
                    .and_then(Value::as_str)
                    .unwrap_or("unknown");
                let both_known = !matches!(h_c, "" | "unknown") && !matches!(ai_c, "" | "unknown");
                if h_v != ai_v || (both_known && h_c != ai_c) {
                    ai_fork_overridden += 1;
                }
            }
        }
        if let Some(row) = labels.get(&f.key) {
            labeled_total += 1;
            let pos = row.label == "inconsistent";
            bump_bucket(&mut by_origin, row.origin.clone(), pos);
            let mut lkeys = f.layers.clone();
            lkeys.sort();
            lkeys.dedup();
            bump_bucket(&mut by_layers, lkeys.join("+"), pos);
            bump_bucket(&mut by_score, score_bucket(f.score).to_string(), pos);
            bump_bucket(&mut by_size, size_bucket(f.size).to_string(), pos);
        }
    }

    EvalReport {
        snapshot: snapshot_name.to_string(),
        total_candidates: forks.len(),
        labeled: labeled_total,
        precision_at,
        ai_fork_reviewed,
        ai_fork_overridden,
        unreviewed_ai_fork,
        pending_backlog,
        stale,
        by_origin,
        by_layers,
        by_score,
        by_size,
        agreement: second.map(|s| compute_agreement(labels, s)),
    }
}

pub fn render_text_lang(rep: &EvalReport, lang: Lang) -> String {
    let mut lines = vec![if lang.is_zh() {
        format!(
            "评估快照 {}（候选 {}，已标注 {}，待复核堆积 {}，stale {}）",
            rep.snapshot, rep.total_candidates, rep.labeled, rep.pending_backlog, rep.stale
        )
    } else {
        format!(
            "Eval snapshot {} (candidates {}, labeled {}, backlog {}, stale {})",
            rep.snapshot, rep.total_candidates, rep.labeled, rep.pending_backlog, rep.stale
        )
    }];
    for p in &rep.precision_at {
        let p_str = p
            .precision
            .map_or("-".to_string(), |v| format!("{:.2}%", v * 100.0));
        let s_str = p
            .precision_strict
            .map_or("-".to_string(), |v| format!("{:.2}%", v * 100.0));
        lines.push(if lang.is_zh() {
            format!(
                "  precision@{:<2}: {p_str}（{}/{} 已标，严格下界 {s_str}）",
                p.k, p.positive, p.labeled
            )
        } else {
            format!(
                "  precision@{:<2}: {p_str} ({}/{} labeled, strict lower bound {s_str})",
                p.k, p.positive, p.labeled
            )
        });
    }
    if let Some(ag) = &rep.agreement {
        let rate = ag
            .rate
            .map_or("-".to_string(), |v| format!("{:.2}%", v * 100.0));
        let kappa = ag.kappa.map_or("-".to_string(), |v| format!("{v:.4}"));
        lines.push(if lang.is_zh() {
            format!(
                "  标注一致性: {rate}（{}/{}，kappa={kappa}）",
                ag.agree, ag.pairs
            )
        } else {
            format!(
                "  agreement: {rate} ({}/{}, kappa={kappa})",
                ag.agree, ag.pairs
            )
        });
    }
    lines.join("\n") + "\n"
}

pub fn render_text(rep: &EvalReport) -> String {
    render_text_lang(rep, Lang::Zh)
}
