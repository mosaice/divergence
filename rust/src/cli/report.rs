use std::collections::BTreeSet;
use std::path::PathBuf;
use std::process::ExitCode;

use serde_json::json;

use divergence::diff::{
    annotate_baseline, comparability, diff_forks, filter_by_changes, filter_by_files, has_action,
    parse_unified_diff, render_diff_md, render_diff_text, DiffReport, DEFAULT_MATCH_OVERLAP_MIN,
};
use divergence::layout::Layout;
use divergence::protocol;
use divergence::render;
use divergence::store;

use super::{exit_code, load_cfg_and_layout, next_arg};

pub fn cmd_diff(args: &[String]) -> ExitCode {
    if args.len() < 2 {
        eprintln!("dv diff: 用法：dv diff <A> <B> [--repo <dir>] [--match-overlap-min <f>] [--format <text|md|json>]");
        return exit_code("usage");
    }
    let q_a = args[0].clone();
    let q_b = args[1].clone();
    let mut repo = PathBuf::from(".");
    let mut overlap_min = DEFAULT_MATCH_OVERLAP_MIN;
    let mut format = "text".to_string();
    let mut i = 2usize;
    while i < args.len() {
        match args[i].as_str() {
            "--repo" => match next_arg(args, &mut i, "--repo") {
                Ok(v) => repo = PathBuf::from(v),
                Err(e) => {
                    eprintln!("dv diff: {e}");
                    return exit_code("usage");
                }
            },
            "--match-overlap-min" => match next_arg(args, &mut i, "--match-overlap-min") {
                Ok(v) => match v.parse::<f64>() {
                    Ok(f) if (0.0..=1.0).contains(&f) => overlap_min = f,
                    _ => {
                        eprintln!("dv diff: --match-overlap-min 必须在 0..=1 之间：{v}");
                        return exit_code("usage");
                    }
                },
                Err(e) => {
                    eprintln!("dv diff: {e}");
                    return exit_code("usage");
                }
            },
            "--format" => match next_arg(args, &mut i, "--format") {
                Ok(v) => format = v.to_string(),
                Err(e) => {
                    eprintln!("dv diff: {e}");
                    return exit_code("usage");
                }
            },
            other => {
                eprintln!("dv diff: 未知参数：{other}");
                return exit_code("usage");
            }
        }
        i += 1;
    }

    let layout = Layout::new(&repo, None);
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
        "text" => print!("{}", render_diff_text(&report)),
        "md" => print!("{}", render_diff_md(&report)),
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

pub fn cmd_report(args: &[String]) -> ExitCode {
    let parsed = match parse_report_args(args) {
        Ok(p) => p,
        Err(e) => {
            eprintln!("dv report: {e}");
            return exit_code("usage");
        }
    };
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

    let (meta, mut forks) = if parsed.use_work
        || (parsed.snapshot.is_none()
            && parsed.changed.is_none()
            && !layout.index_json.is_file()
            && layout.candidates_jsonl().is_file())
        || (parsed.changed.is_some()
            && parsed.snapshot.is_none()
            && layout.candidates_jsonl().is_file())
    {
        let cands = match store::read_candidates(&layout) {
            Ok(c) => c,
            Err(e) => {
                eprintln!("dv report: {e}");
                return exit_code("usage");
            }
        };
        let bundles = store::read_bundles_json(&layout).unwrap_or_default();
        let feedback = store::read_feedback(&layout).unwrap_or_default();
        let (fs, _stale) = store::build_forks(&layout, &cands, &bundles, &feedback);
        let wm = store::read_work_meta(&layout).unwrap_or_else(|_| json!({"name": "work"}));
        (wm, fs)
    } else {
        let q = parsed.snapshot.as_deref().unwrap_or("");
        let name = match store::resolve_snapshot(&layout, q) {
            Ok(n) => n,
            Err(e) => {
                eprintln!("dv report: {e}");
                return exit_code("usage");
            }
        };
        match store::load_snapshot(&layout, &name) {
            Ok(pair) => pair,
            Err(e) => {
                eprintln!("dv report: {e}");
                return exit_code("usage");
            }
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
        let fset: BTreeSet<String> = raw_files
            .split(',')
            .map(str::trim)
            .filter(|s| !s.is_empty())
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
        "text" => print!("{}", render::render_text(&meta, &forks)),
        "md" => print!("{}", render::render_md(&meta, &forks)),
        "pr-md" => print!("{}", render::render_pr_md(&forks)),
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

    let action = protocol::spec().statuses.action.as_str();
    if forks.iter().any(|f| f.state == action) {
        exit_code("findings")
    } else {
        exit_code("ok")
    }
}
