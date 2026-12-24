//! 两期对比与 PR 增量锚定：可比性校验、重叠率配对、unified diff 解析与基线标注。

use std::collections::{BTreeMap, BTreeSet};
use std::sync::OnceLock;

use regex::Regex;
use serde::Serialize;
use serde_json::Value;

use crate::i18n::Lang;
use crate::model::{member_key, overlap_ratio, parse_member, MemberKey};
use crate::protocol;
use crate::render;
use crate::store::Fork;

pub const DEFAULT_MATCH_OVERLAP_MIN: f64 = 0.5;
static HUNK_RE: OnceLock<Option<Regex>> = OnceLock::new();

#[derive(Debug, Clone, Serialize)]
pub struct Comparability {
    pub comparable: bool,
    pub reasons: Vec<String>,
    pub warnings: Vec<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct DiffItem {
    pub key: String,
    pub state: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub from_state: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub overlap: Option<f64>,
    pub title: String,
    pub members: Vec<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct DiffSummary {
    pub match_overlap_min: f64,
    pub counts_a: BTreeMap<String, usize>,
    pub counts_b: BTreeMap<String, usize>,
    pub unchanged: Vec<DiffItem>,
    pub transitioned: Vec<DiffItem>,
    pub changed: Vec<DiffItem>,
    pub new: Vec<DiffItem>,
    pub vanished: Vec<DiffItem>,
    pub transitions: BTreeMap<String, usize>,
}

#[derive(Debug, Clone, Serialize)]
pub struct DiffReport {
    pub a: String,
    pub b: String,
    pub comparable: bool,
    pub reasons: Vec<String>,
    pub warnings: Vec<String>,
    pub match_overlap_min: f64,
    pub diff: DiffSummary,
}

fn algo_map(meta: &Value) -> BTreeMap<String, &Value> {
    let mut out = BTreeMap::new();
    let Some(algos) = meta.get("algorithms").and_then(Value::as_object) else {
        return out;
    };
    if let Some(layers) = algos.get("layers").and_then(Value::as_array) {
        for item in layers {
            if let Some(n) = item.get("name").and_then(Value::as_str) {
                out.insert(format!("layer:{n}"), item);
            }
        }
    }
    if let Some(m) = algos.get("merge") {
        if let Some(n) = m.get("name").and_then(Value::as_str) {
            out.insert(format!("merge:{n}"), m);
        }
    }
    out
}

fn check_algo_compat(meta_a: &Value, meta_b: &Value, reasons: &mut Vec<String>) {
    let ma = algo_map(meta_a);
    let mb = algo_map(meta_b);
    let keys_a: BTreeSet<&String> = ma.keys().collect();
    let keys_b: BTreeSet<&String> = mb.keys().collect();
    if keys_a != keys_b {
        reasons.push("算法组合不同".to_string());
        return;
    }
    for k in keys_a {
        let a = ma[k];
        let b = mb[k];
        let va = a.get("version").and_then(Value::as_u64);
        let vb = b.get("version").and_then(Value::as_u64);
        if va != vb {
            reasons.push(format!("{k} 版本不同（{va:?} → {vb:?}）"));
            continue;
        }
        let sa = a.get("impl_sha").and_then(Value::as_str).unwrap_or("");
        let sb = b.get("impl_sha").and_then(Value::as_str).unwrap_or("");
        if sa != sb {
            reasons.push(format!("{k} 同版本实现已变（忘了升 VERSION？{sa} → {sb}）"));
        }
        if a.get("params") != b.get("params") {
            reasons.push(format!("{k} 参数不同"));
        }
    }
}

fn check_judge_warnings(meta_a: &Value, meta_b: &Value, warnings: &mut Vec<String>) {
    let ja = meta_a.get("judge");
    let jb = meta_b.get("judge");
    let pa = ja
        .and_then(|v| v.get("prompt_sha"))
        .and_then(Value::as_str)
        .unwrap_or("");
    let pb = jb
        .and_then(|v| v.get("prompt_sha"))
        .and_then(Value::as_str)
        .unwrap_or("");
    if !pa.is_empty() && !pb.is_empty() && pa != pb {
        warnings.push("judge.prompt_sha 不同（AI 判定口径不同，不可直接对比）".into());
    }
    if ja.and_then(|v| v.get("models")) != jb.and_then(|v| v.get("models")) {
        warnings.push("judge.models 不同".into());
    }
}

/// 检查两期快照元数据的可比性（对齐 `diff.py::comparability`）。
pub fn comparability(meta_a: &Value, meta_b: &Value) -> Comparability {
    let mut reasons = Vec::new();
    let mut warnings = Vec::new();
    let va = meta_a.get("versions");
    let vb = meta_b.get("versions");
    if va.is_none() || vb.is_none() {
        reasons.push("快照缺少 versions 字段（格式不兼容）".to_string());
    } else {
        for k in ["candidates", "snapshot"] {
            let x = va.and_then(|v| v.get(k)).and_then(Value::as_u64);
            let y = vb.and_then(|v| v.get(k)).and_then(Value::as_u64);
            if x != y {
                reasons.push(format!("versions.{k} 不同（{x:?} → {y:?}）"));
            }
        }
    }
    let aa = meta_a.get("adapter").and_then(Value::as_str).unwrap_or("");
    let ab = meta_b.get("adapter").and_then(Value::as_str).unwrap_or("");
    if aa != ab {
        reasons.push(format!("adapter 不同（{aa} → {ab}）"));
    }
    let fa = meta_a
        .get("fingerprint")
        .and_then(Value::as_str)
        .unwrap_or("");
    let fb = meta_b
        .get("fingerprint")
        .and_then(Value::as_str)
        .unwrap_or("");
    if fa != fb {
        reasons.push(format!("fingerprint 不同（{fa} → {fb}）"));
    }
    check_algo_compat(meta_a, meta_b, &mut reasons);

    let ava = meta_a
        .get("adapter_version")
        .and_then(Value::as_str)
        .unwrap_or("");
    let avb = meta_b
        .get("adapter_version")
        .and_then(Value::as_str)
        .unwrap_or("");
    if ava != avb {
        warnings.push(format!("adapter_version 不同（{ava} → {avb}）"));
    }
    if meta_a.get("ast_backends") != meta_b.get("ast_backends") {
        warnings.push("ast_backends 不同".into());
    }
    check_judge_warnings(meta_a, meta_b, &mut warnings);

    Comparability {
        comparable: reasons.is_empty(),
        reasons,
        warnings,
    }
}

fn fork_title(f: &Fork) -> String {
    f.ai.get("title")
        .and_then(Value::as_str)
        .unwrap_or("")
        .to_string()
}

fn make_item(f: &Fork, from_state: Option<String>, overlap: Option<f64>) -> DiffItem {
    DiffItem {
        key: f.key.clone(),
        state: f.state.clone(),
        from_state,
        overlap,
        title: fork_title(f),
        members: f.members.clone(),
    }
}

fn state_counts(forks: &[Fork]) -> BTreeMap<String, usize> {
    protocol::count_states(forks.iter().map(|f| Some(f.state.as_str())))
        .into_iter()
        .map(|(k, v)| (k.to_string(), v))
        .collect()
}

fn member_keys(members: &[String]) -> BTreeSet<MemberKey> {
    members.iter().map(|m| member_key(m)).collect()
}

/// 对比两期 `forks`（先按稳定 `key` 配对，再用成员重叠率贪心配对）。
pub fn diff_forks(forks_a: &[Fork], forks_b: &[Fork], match_overlap_min: f64) -> DiffSummary {
    let map_a: BTreeMap<&str, &Fork> = forks_a.iter().map(|f| (f.key.as_str(), f)).collect();
    let map_b: BTreeMap<&str, &Fork> = forks_b.iter().map(|f| (f.key.as_str(), f)).collect();
    let mut unchanged = Vec::new();
    let mut transitioned = Vec::new();
    let mut changed = Vec::new();
    let mut transitions: BTreeMap<String, usize> = BTreeMap::new();
    let mut used_a = BTreeSet::new();
    let mut used_b = BTreeSet::new();

    for (k, fb) in &map_b {
        if let Some(fa) = map_a.get(k) {
            used_a.insert(*k);
            used_b.insert(*k);
            if fa.state == fb.state {
                unchanged.push(make_item(fb, None, None));
            } else {
                let t = format!("{}→{}", fa.state, fb.state);
                *transitions.entry(t).or_insert(0) += 1;
                transitioned.push(make_item(fb, Some(fa.state.clone()), None));
            }
        }
    }

    let rem_a: Vec<&Fork> = forks_a
        .iter()
        .filter(|f| !used_a.contains(f.key.as_str()))
        .collect();
    let rem_b: Vec<&Fork> = forks_b
        .iter()
        .filter(|f| !used_b.contains(f.key.as_str()))
        .collect();
    let mut pairs: Vec<(f64, usize, usize)> = Vec::new();
    let sets_a: Vec<BTreeSet<MemberKey>> = rem_a.iter().map(|f| member_keys(&f.members)).collect();
    let sets_b: Vec<BTreeSet<MemberKey>> = rem_b.iter().map(|f| member_keys(&f.members)).collect();
    for (ia, sa) in sets_a.iter().enumerate() {
        for (ib, sb) in sets_b.iter().enumerate() {
            let r = overlap_ratio(sa, sb);
            if r >= match_overlap_min {
                pairs.push((r, ia, ib));
            }
        }
    }
    pairs.sort_by(|x, y| {
        y.0.partial_cmp(&x.0)
            .unwrap_or(std::cmp::Ordering::Equal)
            .then_with(|| rem_a[x.1].key.cmp(&rem_a[y.1].key))
            .then_with(|| rem_b[x.2].key.cmp(&rem_b[y.2].key))
    });
    for (r, ia, ib) in pairs {
        let fa = rem_a[ia];
        let fb = rem_b[ib];
        if used_a.contains(fa.key.as_str()) || used_b.contains(fb.key.as_str()) {
            continue;
        }
        used_a.insert(fa.key.as_str());
        used_b.insert(fb.key.as_str());
        if fa.state != fb.state {
            let t = format!("{}→{}", fa.state, fb.state);
            *transitions.entry(t).or_insert(0) += 1;
        }
        changed.push(make_item(
            fb,
            Some(fa.state.clone()),
            Some((r * 100.0).round() / 100.0),
        ));
    }

    let new: Vec<DiffItem> = forks_b
        .iter()
        .filter(|f| !used_b.contains(f.key.as_str()))
        .map(|f| make_item(f, None, None))
        .collect();
    let vanished: Vec<DiffItem> = forks_a
        .iter()
        .filter(|f| !used_a.contains(f.key.as_str()))
        .map(|f| make_item(f, None, None))
        .collect();

    DiffSummary {
        match_overlap_min,
        counts_a: state_counts(forks_a),
        counts_b: state_counts(forks_b),
        unchanged,
        transitioned,
        changed,
        new,
        vanished,
        transitions,
    }
}

pub fn has_action(summary: &DiffSummary) -> bool {
    let action = protocol::spec().statuses.action.as_str();
    summary
        .new
        .iter()
        .chain(summary.changed.iter())
        .chain(summary.transitioned.iter())
        .any(|i| i.state == action)
}

fn unescape_git_quoted(inner: &str) -> String {
    let bytes = inner.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'\\' && i + 1 < bytes.len() {
            i += 1;
            match bytes[i] {
                b'"' => out.push(b'"'),
                b'\\' => out.push(b'\\'),
                b't' => out.push(b'\t'),
                b'n' => out.push(b'\n'),
                b'r' => out.push(b'\r'),
                b'0'..=b'7' if i + 2 < bytes.len() => {
                    let s = &inner[i..i + 3];
                    if let Ok(val) = u8::from_str_radix(s, 8) {
                        out.push(val);
                        i += 2;
                    } else {
                        out.push(bytes[i]);
                    }
                }
                other => out.push(other),
            }
        } else {
            out.push(bytes[i]);
        }
        i += 1;
    }
    String::from_utf8_lossy(&out).to_string()
}

fn unquote_git_path(raw: &str) -> String {
    let s = raw.trim();
    let s = if s.starts_with('"') && s.ends_with('"') && s.len() >= 2 {
        unescape_git_quoted(&s[1..s.len() - 1])
    } else {
        s.to_string()
    };
    s.strip_prefix("b/").unwrap_or(&s).replace('\\', "/")
}

/// 解析 `git diff -U0` 输出为 `相对路径 -> [(起行, 止行)]`（1 基闭区间）。
pub fn parse_unified_diff(diff_text: &str) -> BTreeMap<String, Vec<(usize, usize)>> {
    let hunk_re = HUNK_RE
        .get_or_init(|| Regex::new(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@").ok())
        .as_ref();
    let mut out: BTreeMap<String, Vec<(usize, usize)>> = BTreeMap::new();
    let mut cur_file: Option<String> = None;
    for line in diff_text.lines() {
        if let Some(rest) = line.strip_prefix("+++ ") {
            let trimmed = rest.trim();
            if trimmed == "/dev/null" {
                cur_file = None;
            } else {
                cur_file = Some(unquote_git_path(trimmed));
            }
            continue;
        }
        if let (Some(file), Some(re)) = (&cur_file, hunk_re) {
            if let Some(cap) = re.captures(line) {
                let start: usize = cap[1].parse().unwrap_or(1);
                let count: usize = cap
                    .get(2)
                    .and_then(|m| m.as_str().parse().ok())
                    .unwrap_or(1);
                let span = if count == 0 {
                    let pt = start.max(1);
                    (pt, pt.saturating_add(1))
                } else {
                    (start.max(1), start.saturating_add(count - 1).max(1))
                };
                out.entry(file.clone()).or_default().push(span);
            }
        }
    }
    out
}

pub fn filter_by_changes(
    forks: &[Fork],
    changed: &BTreeMap<String, Vec<(usize, usize)>>,
) -> Vec<Fork> {
    forks
        .iter()
        .filter(|f| {
            f.members.iter().any(|m| {
                let parsed = parse_member(m);
                let norm = parsed.path.replace('\\', "/");
                changed.get(&norm).is_some_and(|spans| {
                    spans.iter().any(|&(lo, hi)| {
                        (parsed.start as usize) <= hi && lo <= (parsed.end as usize)
                    })
                })
            })
        })
        .cloned()
        .collect()
}

pub fn filter_by_files(forks: &[Fork], files: &BTreeSet<String>) -> Vec<Fork> {
    forks
        .iter()
        .filter(|f| {
            f.members
                .iter()
                .any(|m| files.contains(&parse_member(m).path.replace('\\', "/")))
        })
        .cloned()
        .collect()
}

/// 为当前候选标注相对 baseline 的变化状态：`new` / `regressed` / `changed` / `unchanged`。
pub fn annotate_baseline(forks: &mut [Fork], baseline: &[Fork], match_overlap_min: f64) {
    let action = protocol::spec().statuses.action.as_str();
    let base_map: BTreeMap<&str, &Fork> = baseline.iter().map(|f| (f.key.as_str(), f)).collect();
    let base_sets: Vec<(usize, BTreeSet<MemberKey>)> = baseline
        .iter()
        .enumerate()
        .map(|(i, f)| (i, member_keys(&f.members)))
        .collect();
    for f in forks.iter_mut() {
        if let Some(bf) = base_map.get(f.key.as_str()) {
            f.baseline_state = Some(bf.state.clone());
            let status = if f.state == action && bf.state != action {
                "regressed"
            } else {
                "unchanged"
            };
            f.baseline_status = Some(status.to_string());
            continue;
        }
        let fset = member_keys(&f.members);
        let best = base_sets
            .iter()
            .map(|(i, bs)| (overlap_ratio(&fset, bs), *i))
            .max_by(|a, b| a.0.partial_cmp(&b.0).unwrap_or(std::cmp::Ordering::Equal));
        if let Some((_r, idx)) = best.filter(|(r, _)| *r >= match_overlap_min) {
            let bf = &baseline[idx];
            f.baseline_state = Some(bf.state.clone());
            let status = if f.state == action && bf.state != action {
                "regressed"
            } else {
                "changed"
            };
            f.baseline_status = Some(status.to_string());
        } else {
            f.baseline_status = Some("new".to_string());
            f.baseline_state = None;
        }
    }
}

pub fn render_diff_text_lang(report: &DiffReport, lang: Lang) -> String {
    let mut lines = Vec::new();
    lines.push(if lang.is_zh() {
        format!(
            "对比 {} → {}（match_overlap_min={:.2}）",
            report.a, report.b, report.match_overlap_min
        )
    } else {
        format!(
            "Diff {} -> {} (match_overlap_min={:.2})",
            report.a, report.b, report.match_overlap_min
        )
    });
    if !report.comparable {
        lines.push(lang.pick("Not comparable:", "口径不可比：").to_string());
        for r in &report.reasons {
            lines.push(format!("  ! {r}"));
        }
    }
    for w in &report.warnings {
        lines.push(format!("  {}{w}", lang.pick("note: ", "提示：")));
    }
    let d = &report.diff;
    lines.push(if lang.is_zh() {
        format!(
            "新增 {} · 消失 {} · 状态变化 {} · 成员变化 {} · 未变 {}",
            d.new.len(),
            d.vanished.len(),
            d.transitioned.len(),
            d.changed.len(),
            d.unchanged.len()
        )
    } else {
        format!(
            "new {} · vanished {} · transitioned {} · changed {} · unchanged {}",
            d.new.len(),
            d.vanished.len(),
            d.transitioned.len(),
            d.changed.len(),
            d.unchanged.len()
        )
    });
    for (label_en, label_zh, items) in [
        ("new", "新增", &d.new),
        ("transitioned", "状态变化", &d.transitioned),
        ("changed", "成员变化", &d.changed),
        ("vanished", "消失", &d.vanished),
    ] {
        if items.is_empty() {
            continue;
        }
        lines.push(if lang.is_zh() {
            format!("\n## {label_zh}（{}）", items.len())
        } else {
            format!("\n## {label_en} ({})", items.len())
        });
        for it in items {
            let extra = it
                .from_state
                .as_deref()
                .map(|s| {
                    let lbl = render::display_state(s, lang);
                    if lang.is_zh() {
                        format!("（原 {lbl}）")
                    } else {
                        format!(" (was {lbl})")
                    }
                })
                .unwrap_or_default();
            let title = if it.title.is_empty() {
                ""
            } else {
                it.title.as_str()
            };
            lines.push(format!(
                "  - [{}] {}{}  {}",
                render::display_state(&it.state, lang),
                title,
                extra,
                it.key
            ));
        }
    }
    lines.join("\n") + "\n"
}

pub fn render_diff_text(report: &DiffReport) -> String {
    render_diff_text_lang(report, Lang::Zh)
}

pub fn render_diff_md_lang(report: &DiffReport, lang: Lang) -> String {
    let mut lines = Vec::new();
    lines.push(if lang.is_zh() {
        format!("# 对比 `{}` → `{}`", report.a, report.b)
    } else {
        format!("# Diff `{}` -> `{}`", report.a, report.b)
    });
    lines.push(String::new());
    if !report.comparable {
        lines.push(
            lang.pick("> **Not comparable**:", "> **口径不可比**：")
                .to_string(),
        );
        for r in &report.reasons {
            lines.push(format!("> - {r}"));
        }
        lines.push(String::new());
    }
    for w in &report.warnings {
        lines.push(format!("- {}{w}", lang.pick("note: ", "提示：")));
    }
    let d = &report.diff;
    lines.push(if lang.is_zh() {
        format!(
            "- 新增 **{}** · 消失 **{}** · 状态变化 **{}** · 成员变化 **{}** · 未变 **{}**（`match_overlap_min={:.2}`）",
            d.new.len(),
            d.vanished.len(),
            d.transitioned.len(),
            d.changed.len(),
            d.unchanged.len(),
            report.match_overlap_min
        )
    } else {
        format!(
            "- new **{}** · vanished **{}** · transitioned **{}** · changed **{}** · unchanged **{}** (`match_overlap_min={:.2}`)",
            d.new.len(),
            d.vanished.len(),
            d.transitioned.len(),
            d.changed.len(),
            d.unchanged.len(),
            report.match_overlap_min
        )
    });
    lines.join("\n") + "\n"
}

pub fn render_diff_md(report: &DiffReport) -> String {
    render_diff_md_lang(report, Lang::Zh)
}
