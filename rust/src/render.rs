//! 报告渲染：`text` / `md` / `json` / `pr-md`（PR sticky 评论，含无 judge 双模与写→读折叠）。

use serde_json::{json, Value};

use crate::i18n::Lang;
use crate::protocol;
use crate::store::Fork;

pub const PR_AUDIT_MARKER: &str = "<!-- divergence-pr-audit -->";
const PR_SUSPICION_TOP: usize = 5;

fn state_rank(state: &str) -> usize {
    protocol::statuses_in_order()
        .iter()
        .position(|&s| s == state)
        .unwrap_or(99)
}

fn sorted_forks(forks: &[Fork]) -> Vec<&Fork> {
    let mut out: Vec<&Fork> = forks.iter().collect();
    out.sort_by(|a, b| {
        state_rank(&a.state)
            .cmp(&state_rank(&b.state))
            .then_with(|| a.key.cmp(&b.key))
    });
    out
}

fn escape_md_cell(text: &str) -> String {
    text.replace(['\r', '\n'], " ")
        .replace('|', "\\|")
        .replace('`', "\\`")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
}

fn state_label(state: &str, lang: Lang) -> &str {
    if lang.is_zh() {
        return state;
    }
    let st = &protocol::spec().statuses;
    if state == st.action {
        "action"
    } else if state == st.consistent {
        "consistent"
    } else if state == st.pending {
        "review"
    } else if state == st.not_fork {
        "not-fork"
    } else if state == st.unjudged {
        "unjudged"
    } else {
        state
    }
}

fn summary_counts(forks: &[Fork]) -> String {
    summary_counts_lang(forks, Lang::Zh)
}

fn summary_counts_lang(forks: &[Fork], lang: Lang) -> String {
    protocol::count_states(forks.iter().map(|f| Some(f.state.as_str())))
        .into_iter()
        .map(|(k, v)| format!("{} {v}", state_label(k, lang)))
        .collect::<Vec<_>>()
        .join(" · ")
}

fn fork_title(f: &Fork) -> &str {
    f.ai.get("title").and_then(Value::as_str).unwrap_or("")
}

pub fn render_text(snapshot_meta: &Value, forks: &[Fork]) -> String {
    render_text_lang(snapshot_meta, forks, Lang::Zh)
}

pub fn render_text_lang(snapshot_meta: &Value, forks: &[Fork], lang: Lang) -> String {
    let mut lines = Vec::new();
    let name = snapshot_meta
        .get("name")
        .and_then(Value::as_str)
        .unwrap_or("work");
    let commit = snapshot_meta
        .get("commit_short")
        .or_else(|| snapshot_meta.get("commit"))
        .and_then(Value::as_str)
        .unwrap_or("");
    let short_commit: String = commit.chars().take(10).collect();
    lines.push(if lang.is_zh() {
        format!("快照 {name}")
    } else {
        format!("Snapshot {name}")
    });
    if !short_commit.is_empty() {
        let subj = snapshot_meta
            .get("commit_subject")
            .and_then(Value::as_str)
            .unwrap_or("");
        lines.push(if lang.is_zh() {
            format!("提交 {short_commit}  {subj}")
        } else {
            format!("Commit {short_commit}  {subj}")
        });
    }
    let counts = summary_counts_lang(forks, lang);
    lines.push(if lang.is_zh() {
        format!("候选 {}：{counts}", forks.len())
    } else {
        format!("Candidates {}: {counts}", forks.len())
    });
    let sorted = sorted_forks(forks);
    for st in protocol::statuses_in_order() {
        let group: Vec<&&Fork> = sorted.iter().filter(|f| f.state == st).collect();
        if group.is_empty() {
            continue;
        }
        let lbl = state_label(st, lang);
        lines.push(if lang.is_zh() {
            format!("\n## {lbl}（{}）", group.len())
        } else {
            format!("\n## {lbl} ({})", group.len())
        });
        for f in group {
            let title = fork_title(f);
            let label = if title.is_empty() {
                f.evidence.as_str()
            } else {
                title
            };
            lines.push(format!("  - [{lbl}] {label}  {}", f.key));
            if let Some(impact) = f.ai.get("impact").and_then(Value::as_str) {
                if !impact.is_empty() {
                    lines.push(format!("      impact: {impact}"));
                }
            }
            for m in f.members.iter().take(6) {
                lines.push(format!("      {m}"));
            }
        }
    }
    lines.join("\n") + "\n"
}

pub fn render_md(snapshot_meta: &Value, forks: &[Fork]) -> String {
    render_md_lang(snapshot_meta, forks, Lang::Zh)
}

pub fn render_md_lang(snapshot_meta: &Value, forks: &[Fork], lang: Lang) -> String {
    let mut lines = Vec::new();
    let name = snapshot_meta
        .get("name")
        .and_then(Value::as_str)
        .unwrap_or("work");
    let escaped_name = escape_md_cell(name);
    lines.push(if lang.is_zh() {
        format!("# divergence 报告（`{escaped_name}`）")
    } else {
        format!("# divergence report (`{escaped_name}`)")
    });
    lines.push(String::new());
    let counts = summary_counts_lang(forks, lang);
    lines.push(if lang.is_zh() {
        format!("- 候选 **{}**：{counts}", forks.len())
    } else {
        format!("- Candidates **{}**: {counts}", forks.len())
    });
    let sorted = sorted_forks(forks);
    for st in protocol::statuses_in_order() {
        let group: Vec<&&Fork> = sorted.iter().filter(|f| f.state == st).collect();
        if group.is_empty() {
            continue;
        }
        let lbl = state_label(st, lang);
        if lang.is_zh() {
            lines.push(format!("\n## {lbl}（{}）\n", group.len()));
            lines.push("| key | 摘要 | 层 | 成员 |".to_string());
        } else {
            lines.push(format!("\n## {lbl} ({})\n", group.len()));
            lines.push("| key | summary | layers | members |".to_string());
        }
        lines.push("|---|---|---|---|".to_string());
        for f in group {
            let title = fork_title(f);
            let summary = if title.is_empty() { &f.evidence } else { title };
            let members = f
                .members
                .iter()
                .take(4)
                .map(|m| escape_md_cell(m))
                .collect::<Vec<_>>()
                .join("<br>");
            lines.push(format!(
                "| `{}` | {} | {} | {} |",
                f.key,
                escape_md_cell(summary),
                escape_md_cell(&f.layers.join(", ")),
                members
            ));
        }
    }
    lines.join("\n") + "\n"
}

pub fn render_json(snapshot_meta: &Value, forks: &[Fork]) -> Result<String, String> {
    let payload = json!({
        "snapshot": snapshot_meta,
        "forks": forks,
    });
    serde_json::to_string_pretty(&payload)
        .map(|s| s + "\n")
        .map_err(|e| format!("JSON 序列化失败：{e}"))
}

fn scan_priority(f: &Fork) -> (usize, usize) {
    let pc = f.extra.producer_consumer == Some(true);
    let num_diff = f.extra.numeric_diff == Some(true);
    let same_base = f.extra.same_base_impl == Some(true);
    let pc_pen = usize::from(pc);
    let strong = !pc && num_diff && !same_base;
    let bucket = if strong {
        0
    } else if !pc {
        1
    } else {
        2
    };
    (bucket, pc_pen)
}

fn format_signal_badges_lang(f: &Fork, lang: Lang) -> String {
    let mut tags = Vec::new();
    if f.extra.numeric_diff == Some(true) {
        if f.extra.diff_numbers.is_empty() {
            tags.push("numeric_diff".to_string());
        } else {
            tags.push(format!("numeric_diff({})", f.extra.diff_numbers.join(", ")));
        }
    }
    if let Some(skel) = f.extra.ast_skel_sim {
        tags.push(format!("ast_skel={skel:.2}"));
    }
    if f.extra.same_base_impl == Some(true) {
        tags.push("same_base_impl".to_string());
    }
    if f.extra.producer_consumer == Some(true) {
        tags.push(
            lang.pick("producer_consumer", "写→读(producer_consumer)")
                .to_string(),
        );
    }
    if tags.is_empty() {
        f.layers.join(", ")
    } else {
        tags.join(" · ")
    }
}

fn render_pr_md_scan_only(forks: &[Fork], lang: Lang) -> String {
    let mut ordered: Vec<&Fork> = forks.iter().collect();
    ordered.sort_by(|a, b| {
        scan_priority(a)
            .cmp(&scan_priority(b))
            .then_with(|| b.score.total_cmp(&a.score))
            .then_with(|| a.key.cmp(&b.key))
    });

    let mut lines = vec![
        PR_AUDIT_MARKER.to_string(),
        lang.pick(
            "## divergence PR audit (scan-only mode)",
            "## divergence PR 增量审计（无 judge 线索模式）",
        )
        .to_string(),
        String::new(),
        if lang.is_zh() {
            format!(
                "命中本次改动的跨文件候选 **{}** 组（未配置模型端点，仅输出确定性信号排序）。",
                forks.len()
            )
        } else {
            format!(
                "Matched **{}** cross-file candidate group(s) (no LLM endpoint configured; deterministic signals only).",
                forks.len()
            )
        },
        String::new(),
    ];
    let top: Vec<&&Fork> = ordered.iter().take(PR_SUSPICION_TOP).collect();
    for f in top {
        lines.push(format!(
            "### `{}` — {}",
            f.key,
            escape_md_cell(&format_signal_badges_lang(f, lang))
        ));
        if let Some(st) = &f.baseline_status {
            lines.push(format!("- baseline: `{st}`"));
        }
        lines.push(format!("- evidence: {}", escape_md_cell(&f.evidence)));
        for m in f.members.iter().take(6) {
            lines.push(format!("  - `{}`", escape_md_cell(m)));
        }
        lines.push(String::new());
    }
    if ordered.len() > PR_SUSPICION_TOP {
        let rest = ordered.len() - PR_SUSPICION_TOP;
        lines.push(if lang.is_zh() {
            format!("<details><summary>其余 {rest} 组候选</summary>\n")
        } else {
            format!("<details><summary>Other {rest} candidate(s)</summary>\n")
        });
        lines.push(
            lang.pick("| key | signals | members |", "| key | 信号 | 成员 |")
                .to_string(),
        );
        lines.push("|---|---|---|".to_string());
        for f in ordered.iter().skip(PR_SUSPICION_TOP) {
            let mems = f
                .members
                .iter()
                .take(3)
                .map(|m| escape_md_cell(m))
                .collect::<Vec<_>>()
                .join("<br>");
            lines.push(format!(
                "| `{}` | {} | {} |",
                f.key,
                escape_md_cell(&format_signal_badges_lang(f, lang)),
                mems
            ));
        }
        lines.push("\n</details>\n".to_string());
    }
    lines.push(
        lang.pick(
            "<details><summary>Human confirmation command</summary>\n",
            "<details><summary>人工确认命令</summary>\n",
        )
        .to_string(),
    );
    lines.push("```bash".to_string());
    lines.push(
        lang.pick(
            "dv verdict <key> --verdict unrelated --note \"reason\"",
            "dv verdict <key> --verdict unrelated --note \"原因\"",
        )
        .to_string(),
    );
    lines.push("```".to_string());
    lines.push("</details>".to_string());
    lines.join("\n") + "\n"
}

fn render_pr_md_judged(forks: &[Fork], lang: Lang) -> String {
    let st = &protocol::spec().statuses;
    let sorted = sorted_forks(forks);
    let mut lines = vec![
        PR_AUDIT_MARKER.to_string(),
        lang.pick("## divergence PR audit", "## divergence PR 增量审计")
            .to_string(),
        String::new(),
        if lang.is_zh() {
            format!("命中候选 **{}**：{}", forks.len(), summary_counts(forks))
        } else {
            format!(
                "Matched **{}** candidate(s): {}",
                forks.len(),
                summary_counts_lang(forks, lang)
            )
        },
        String::new(),
    ];
    let action_items: Vec<&&Fork> = sorted.iter().filter(|f| f.state == st.action).collect();
    if !action_items.is_empty() {
        lines.push(if lang.is_zh() {
            format!("### 要处理（{}）\n", action_items.len())
        } else {
            format!("### action ({})\n", action_items.len())
        });
        for f in action_items {
            let title = fork_title(f);
            let label = if title.is_empty() { &f.evidence } else { title };
            let bstat = f
                .baseline_status
                .as_deref()
                .map(|s| format!(" [{s}]"))
                .unwrap_or_default();
            lines.push(format!(
                "- `{}`{} **{}**",
                f.key,
                bstat,
                escape_md_cell(label)
            ));
            if let Some(impact) = f.ai.get("impact").and_then(Value::as_str) {
                if !impact.is_empty() {
                    lines.push(format!(
                        "  - {}{}",
                        lang.pick("impact: ", "影响："),
                        escape_md_cell(impact)
                    ));
                }
            }
            for m in f.members.iter().take(4) {
                lines.push(format!("  - `{}`", escape_md_cell(m)));
            }
        }
        lines.push(String::new());
    }
    let others: Vec<&&Fork> = sorted.iter().filter(|f| f.state != st.action).collect();
    if !others.is_empty() {
        let n = others.len();
        lines.push(if lang.is_zh() {
            format!("<details><summary>其余 {n} 组（待复核/一致/非分叉/未判断）</summary>\n")
        } else {
            format!("<details><summary>Other {n} group(s) (pending/consistent/not_fork/unjudged)</summary>\n")
        });
        lines.push(
            lang.pick("| state | key | summary |", "| 状态 | key | 摘要 |")
                .to_string(),
        );
        lines.push("|---|---|---|".to_string());
        for f in others {
            let title = fork_title(f);
            let label = if title.is_empty() { &f.evidence } else { title };
            lines.push(format!(
                "| {} | `{}` | {} |",
                state_label(&f.state, lang),
                f.key,
                escape_md_cell(label)
            ));
        }
        lines.push("\n</details>\n".to_string());
    }
    lines.push(
        lang.pick(
            "<details><summary>Human override command</summary>\n",
            "<details><summary>人工覆盖命令</summary>\n",
        )
        .to_string(),
    );
    lines.push("```bash".to_string());
    lines.push(
        lang.pick(
            "dv verdict <key> --verdict unrelated --note \"reason\"",
            "dv verdict <key> --verdict unrelated --note \"原因\"",
        )
        .to_string(),
    );
    lines.push("```".to_string());
    lines.push("</details>".to_string());
    lines.join("\n") + "\n"
}

/// 渲染 PR sticky 评论 Markdown（无 judge 自动切线索模式）。
pub fn render_pr_md_lang(forks: &[Fork], lang: Lang) -> String {
    if forks.is_empty() {
        return format!(
            "{PR_AUDIT_MARKER}\n{}\n",
            lang.pick(
                "## divergence PR audit\n\nNo cross-file divergence candidates matched this change.",
                "## divergence PR 增量审计\n\n本次改动未命中跨文件分叉候选。"
            )
        );
    }
    let unjudged = protocol::spec().statuses.unjudged.as_str();
    let all_unjudged = forks.iter().all(|f| f.state == unjudged);
    if all_unjudged {
        render_pr_md_scan_only(forks, lang)
    } else {
        render_pr_md_judged(forks, lang)
    }
}

pub fn render_pr_md(forks: &[Fork]) -> String {
    render_pr_md_lang(forks, Lang::Zh)
}

#[cfg(test)]
mod tests {
    use super::{escape_md_cell, render_md_lang, render_text_lang};
    use crate::algo::GroupExtra;
    use crate::i18n::Lang;
    use crate::store::Fork;
    use serde_json::json;

    fn sample_fork() -> Fork {
        Fork {
            key: "0123456789abcdef".to_string(),
            cid: "c001".to_string(),
            layers: vec!["fieldset".to_string()],
            sources: Vec::new(),
            score: 0.9,
            size: 2,
            evidence: "a|b\nc".to_string(),
            members: vec!["src/a.ts:1-5:f".to_string(), "src/b.ts:1-5:f".to_string()],
            omitted: Vec::new(),
            state: "要处理".to_string(),
            stale: false,
            ai: json!({"title": "US tax rate | mismatch"}),
            human: json!({}),
            extra: GroupExtra::default(),
            baseline_status: None,
            baseline_state: None,
        }
    }

    #[test]
    fn escape_md_cell_sanitizes_pipes_newlines_and_html() {
        assert_eq!(escape_md_cell("a|b\nc<d>`e`"), "a\\|b c&lt;d&gt;\\`e\\`");
    }

    #[test]
    fn render_supports_english_and_chinese() {
        let meta =
            json!({"name": "snap-1", "commit_short": "abcdef1234", "commit_subject": "init"});
        let forks = vec![sample_fork()];

        let en_txt = render_text_lang(&meta, &forks, Lang::En);
        assert!(en_txt.contains("Snapshot snap-1"));
        assert!(en_txt.contains("Candidates 1: action 1"));
        assert!(en_txt.contains("## action (1)"));

        let zh_txt = render_text_lang(&meta, &forks, Lang::Zh);
        assert!(zh_txt.contains("快照 snap-1"));
        assert!(zh_txt.contains("## 要处理（1）"));

        let en_md = render_md_lang(&meta, &forks, Lang::En);
        assert!(en_md.contains("| key | summary | layers | members |"));
        assert!(en_md.contains("US tax rate \\| mismatch"));

        let en_pr = super::render_pr_md_lang(&forks, Lang::En);
        assert!(en_pr.contains("## divergence PR audit"));
        assert!(en_pr.contains("### action (1)"));
        assert!(!en_pr.contains("要处理"));
    }
}
