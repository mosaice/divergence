use std::collections::BTreeSet;
use std::path::PathBuf;
use std::process::ExitCode;

use serde_json::json;

use divergence::diff::{
    annotate_baseline, comparability, diff_forks, filter_by_changes, filter_by_files, has_action,
    parse_unified_diff, render_diff_md_lang, render_diff_text_lang, DiffReport,
    DEFAULT_MATCH_OVERLAP_MIN,
};
use divergence::i18n::Lang;
use divergence::protocol;
use divergence::render;
use divergence::store;

use super::{exit_code, load_cfg_and_layout, next_arg, split_csv};

struct ParsedDiffArgs {
    q_a: String,
    q_b: String,
    repo: PathBuf,
    config_path: Option<PathBuf>,
    feedback: Option<String>,
    overlap_min: f64,
    format: String,
}

fn parse_diff_args(args: &[String]) -> Result<ParsedDiffArgs, String> {
    let mut repo = PathBuf::from(".");
    let mut config_path = None;
    let mut feedback = None;
    let mut overlap_min = DEFAULT_MATCH_OVERLAP_MIN;
    let mut format = "text".to_string();
    let mut positionals: Vec<String> = Vec::new();
    let mut i = 0usize;
    while i < args.len() {
        match args[i].as_str() {
            "--repo" => repo = PathBuf::from(next_arg(args, &mut i, "--repo")?),
            "--config" => config_path = Some(PathBuf::from(next_arg(args, &mut i, "--config")?)),
            "--feedback" => feedback = Some(next_arg(args, &mut i, "--feedback")?.to_string()),
            "--match-overlap-min" => {
                let v = next_arg(args, &mut i, "--match-overlap-min")?;
                match v.parse::<f64>() {
                    Ok(f) if (0.0..=1.0).contains(&f) => overlap_min = f,
                    _ => return Err(format!("--match-overlap-min 必须在 0..=1 之间：{v}")),
                }
            }
            "--format" => format = next_arg(args, &mut i, "--format")?.to_string(),
            other if other.starts_with('-') => return Err(format!("未知参数：{other}")),
            pos => positionals.push(pos.to_string()),
        }
        i += 1;
    }
    if positionals.len() != 2 {
        return Err(
            "用法：dv diff <A> <B> [--repo <dir>] [--config <file>] [--feedback <path>] [--match-overlap-min <f>] [--format <text|md|json>]"
                .to_string(),
        );
    }
    Ok(ParsedDiffArgs {
        q_a: positionals[0].clone(),
        q_b: positionals[1].clone(),
        repo,
        config_path,
        feedback,
        overlap_min,
        format,
    })
}

pub fn cmd_diff(args: &[String], lang: Lang) -> ExitCode {
    let parsed = match parse_diff_args(args) {
        Ok(p) => p,
        Err(e) => {
            eprintln!("dv diff: {e}");
            return exit_code("usage");
        }
    };
    let q_a = parsed.q_a;
    let q_b = parsed.q_b;
    let repo = parsed.repo;
    let config_path = parsed.config_path;
    let feedback = parsed.feedback;
    let overlap_min = parsed.overlap_min;
    let format = parsed.format;

    let (_cfg, layout) =
        match load_cfg_and_layout(&repo, config_path.as_deref(), feedback.as_deref()) {
            Ok(pair) => pair,
            Err(e) => {
                eprintln!("dv diff: {e}");
                return exit_code("usage");
            }
        };
    let (name_a, name_b) = match (
        store::resolve_snapshot(&layout, &q_a),
        store::resolve_snapshot(&layout, &q_b),
    ) {
        (Ok(a), Ok(b)) => (a, b),
        (Err(e), _) | (_, Err(e)) => {
            eprintln!("dv diff: {e}");
            return exit_code("usage");
        }
    };
    let ((meta_a, forks_a), (meta_b, forks_b)) = match (
        store::load_snapshot(&layout, &name_a),
        store::load_snapshot(&layout, &name_b),
    ) {
        (Ok(a), Ok(b)) => (a, b),
        (Err(e), _) | (_, Err(e)) => {
            eprintln!("dv diff: {e}");
            return exit_code("usage");
        }
    };
    let cmp = comparability(&meta_a, &meta_b);
    let summary = diff_forks(&forks_a, &forks_b, overlap_min);
    let action = has_action(&summary);
    let report = DiffReport {
        a: name_a,
        b: name_b,
        comparable: cmp.comparable,
        reasons: cmp.reasons,
        warnings: cmp.warnings,
        match_overlap_min: overlap_min,
        diff: summary,
    };
    match format.as_str() {
        "text" => print!("{}", render_diff_text_lang(&report, lang)),
        "md" => print!("{}", render_diff_md_lang(&report, lang)),
        "json" => match serde_json::to_string_pretty(&report) {
            Ok(s) => println!("{s}"),
            Err(e) => {
                eprintln!("dv diff: JSON 序列化失败：{e}");
                return exit_code("usage");
            }
        },
        other => {
            eprintln!("dv diff: 不支持的格式：{other}（可用：text, md, json）");
            return exit_code("usage");
        }
    }
    if !report.comparable {
        exit_code("usage")
    } else if action {
        exit_code("findings")
    } else {
        exit_code("ok")
    }
}

struct ParsedReportArgs {
    repo: PathBuf,
    config_path: Option<PathBuf>,
    feedback: Option<String>,
    snapshot: Option<String>,
    use_work: bool,
    changed: Option<String>,
    files: Option<String>,
    baseline: Option<String>,
    format: String,
}

fn parse_report_args(args: &[String]) -> Result<ParsedReportArgs, String> {
    let mut out = ParsedReportArgs {
        repo: PathBuf::from("."),
        config_path: None,
        feedback: None,
        snapshot: None,
        use_work: false,
        changed: None,
        files: None,
        baseline: None,
        format: "text".to_string(),
    };
    let mut i = 0usize;
    while i < args.len() {
        match args[i].as_str() {
            "--repo" => out.repo = PathBuf::from(next_arg(args, &mut i, "--repo")?),
            "--config" => {
                out.config_path = Some(PathBuf::from(next_arg(args, &mut i, "--config")?));
            }
            "--feedback" => out.feedback = Some(next_arg(args, &mut i, "--feedback")?.to_string()),
            "--snapshot" => out.snapshot = Some(next_arg(args, &mut i, "--snapshot")?.to_string()),
            "--work" => out.use_work = true,
            "--changed" => out.changed = Some(next_arg(args, &mut i, "--changed")?.to_string()),
            "--files" => out.files = Some(next_arg(args, &mut i, "--files")?.to_string()),
            "--baseline" => out.baseline = Some(next_arg(args, &mut i, "--baseline")?.to_string()),
            "--format" => out.format = next_arg(args, &mut i, "--format")?.to_string(),
            other => return Err(format!("未知参数：{other}")),
        }
        i += 1;
    }
    Ok(out)
}

fn load_report_data(
    layout: &divergence::layout::Layout,
    is_work: bool,
    snapshot: Option<&str>,
) -> Result<(serde_json::Value, Vec<store::Fork>), String> {
    if is_work {
        let cands = store::read_candidates(layout).map_err(|e| e.to_string())?;
        let bundles = store::read_bundles_json(layout).map_err(|e| e.to_string())?;
        let feedback = store::read_feedback(layout).map_err(|e| e.to_string())?;
        let (fs, _stale) = store::build_forks(layout, &cands, &bundles, &feedback);
        let wm = if layout.work_meta().is_file() {
            store::read_work_meta(layout).map_err(|e| e.to_string())?
        } else {
            json!({"name": "work"})
        };
        Ok((wm, fs))
    } else {
        let name =
            store::resolve_snapshot(layout, snapshot.unwrap_or("")).map_err(|e| e.to_string())?;
        store::load_snapshot(layout, &name).map_err(|e| e.to_string())
    }
}

pub fn cmd_report(args: &[String], lang: Lang) -> ExitCode {
    let parsed = match parse_report_args(args) {
        Ok(p) => p,
        Err(e) => {
            eprintln!("dv report: {e}");
            return exit_code("usage");
        }
    };
    if parsed.use_work && parsed.snapshot.is_some() {
        eprintln!("dv report: 不能同时指定 --work 与 --snapshot");
        return exit_code("usage");
    }
    let (_cfg, layout) = match load_cfg_and_layout(
        &parsed.repo,
        parsed.config_path.as_deref(),
        parsed.feedback.as_deref(),
    ) {
        Ok(pair) => pair,
        Err(e) => {
            eprintln!("dv report: {e}");
            return exit_code("usage");
        }
    };

    let is_work =
        parsed.use_work || (parsed.snapshot.is_none() && layout.candidates_jsonl().is_file());
    let (meta, mut forks) = match load_report_data(&layout, is_work, parsed.snapshot.as_deref()) {
        Ok(pair) => pair,
        Err(e) => {
            eprintln!("dv report: {e}");
            return exit_code("usage");
        }
    };

    if let Some(ref base_ref) = parsed.changed {
        match store::git_diff_u0(&parsed.repo, base_ref) {
            Ok(txt) => {
                let ranges = parse_unified_diff(&txt);
                forks = filter_by_changes(&forks, &ranges);
            }
            Err(e) => {
                eprintln!("dv report: {e}");
                return exit_code("usage");
            }
        }
    }
    if let Some(ref raw_files) = parsed.files {
        let fset: BTreeSet<String> = split_csv(raw_files)
            .into_iter()
            .map(|s| s.replace('\\', "/"))
            .collect();
        forks = filter_by_files(&forks, &fset);
    }
    if let Some(ref base) = parsed.baseline {
        match store::load_baseline(&layout, base) {
            Ok((_bmeta, bforks)) => {
                annotate_baseline(&mut forks, &bforks, DEFAULT_MATCH_OVERLAP_MIN);
            }
            Err(e) => {
                eprintln!("dv report: {e}");
                return exit_code("usage");
            }
        }
    }

    match parsed.format.as_str() {
        "text" => print!("{}", render::render_text_lang(&meta, &forks, lang)),
        "md" => print!("{}", render::render_md_lang(&meta, &forks, lang)),
        "pr-md" => print!("{}", render::render_pr_md_lang(&forks, lang)),
        "json" => match render::render_json(&meta, &forks) {
            Ok(s) => print!("{s}"),
            Err(e) => {
                eprintln!("dv report: {e}");
                return exit_code("usage");
            }
        },
        other => {
            eprintln!("dv report: 不支持的格式：{other}（可用：text, md, json, pr-md）");
            return exit_code("usage");
        }
    }

    let unjudged = protocol::spec().statuses.unjudged.as_str();
    if is_work
        && matches!(parsed.format.as_str(), "text" | "md")
        && forks.iter().any(|f| f.state == unjudged)
    {
        let bundles_display = layout.bundles_dir.join("<key>.md");
        let review_display = layout.review_md();
        println!(
            "\n{}: {}\n{}: {}",
            lang.pick("Evidence packs", "材料包"),
            bundles_display.display(),
            lang.pick(
                "Review rubric (for humans or Coding Agents)",
                "裁定口径（供人或 Coding Agent 参考）"
            ),
            review_display.display()
        );
    }

    let action = protocol::spec().statuses.action.as_str();
    if forks.iter().any(|f| f.state == action) {
        exit_code("findings")
    } else {
        exit_code("ok")
    }
}
