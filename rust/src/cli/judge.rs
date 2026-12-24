use std::path::PathBuf;
use std::process::ExitCode;

use divergence::i18n::Lang;
use divergence::judge::run::{run_judge, JudgeOptions};

use super::{exit_code, load_cfg_and_layout, next_arg, split_csv};

struct ParsedJudgeArgs {
    repo: PathBuf,
    config_path: Option<PathBuf>,
    feedback: Option<String>,
    opts: JudgeOptions,
    quiet: bool,
    as_json: bool,
}

fn parse_judge_args(args: &[String]) -> Result<ParsedJudgeArgs, String> {
    let mut out = ParsedJudgeArgs {
        repo: PathBuf::from("."),
        config_path: None,
        feedback: None,
        opts: JudgeOptions::default(),
        quiet: false,
        as_json: false,
    };
    let mut i = 0usize;
    while i < args.len() {
        match args[i].as_str() {
            "--repo" => out.repo = PathBuf::from(next_arg(args, &mut i, "--repo")?),
            "--config" => {
                out.config_path = Some(PathBuf::from(next_arg(args, &mut i, "--config")?));
            }
            "--feedback" => out.feedback = Some(next_arg(args, &mut i, "--feedback")?.to_string()),
            "--endpoint" => {
                out.opts.endpoint = Some(next_arg(args, &mut i, "--endpoint")?.to_string());
            }
            "--model" => out.opts.model = Some(next_arg(args, &mut i, "--model")?.to_string()),
            "--only" => {
                let list = split_csv(next_arg(args, &mut i, "--only")?);
                if list.is_empty() {
                    return Err("--only 不能为空".to_string());
                }
                out.opts.only = Some(list);
            }
            "--changed" => {
                out.opts.changed = Some(next_arg(args, &mut i, "--changed")?.to_string());
            }
            "--files" => out.opts.files = Some(split_csv(next_arg(args, &mut i, "--files")?)),
            "--parallel" => {
                let raw = next_arg(args, &mut i, "--parallel")?;
                let n = raw
                    .parse::<usize>()
                    .map_err(|_| format!("--parallel 必须是正整数：{raw}"))?;
                if n < 1 {
                    return Err("--parallel 必须 >= 1".to_string());
                }
                out.opts.parallel = Some(n);
            }
            "--timeout" => {
                let raw = next_arg(args, &mut i, "--timeout")?;
                out.opts.timeout_sec = Some(
                    raw.parse::<f64>()
                        .map_err(|_| format!("--timeout 必须是数字：{raw}"))?,
                );
            }
            "--retries" => {
                let raw = next_arg(args, &mut i, "--retries")?;
                out.opts.retries = Some(
                    raw.parse::<usize>()
                        .map_err(|_| format!("--retries 必须是非负整数：{raw}"))?,
                );
            }
            "--force" => out.opts.force = true,
            "--dry-run" => out.opts.dry_run = true,
            "--json" => out.as_json = true,
            "--quiet" | "-q" => out.quiet = true,
            other => return Err(format!("未知参数：{other}")),
        }
        i += 1;
    }
    Ok(out)
}

pub fn cmd_judge(args: &[String], lang: Lang) -> ExitCode {
    let parsed = match parse_judge_args(args) {
        Ok(p) => p,
        Err(e) => {
            eprintln!("dv judge: {e}");
            return exit_code("usage");
        }
    };
    let (cfg, layout) = match load_cfg_and_layout(
        &parsed.repo,
        parsed.config_path.as_deref(),
        parsed.feedback.as_deref(),
    ) {
        Ok(pair) => pair,
        Err(e) => {
            eprintln!("dv judge: {e}");
            return exit_code("usage");
        }
    };
    match run_judge(&cfg, &layout, &parsed.opts) {
        Ok(summary) => {
            for e in &summary.errors {
                eprintln!("dv judge: {e}");
            }
            if parsed.as_json {
                match serde_json::to_string_pretty(&summary) {
                    Ok(s) => println!("{s}"),
                    Err(e) => {
                        eprintln!("dv judge: JSON 序列化失败：{e}");
                        return exit_code("usage");
                    }
                }
            } else if parsed.quiet {
                // suppress stdout summary in quiet mode
            } else if summary.dry_run {
                if lang.is_zh() {
                    println!(
                        "dv judge (dry-run): 总计 {} · 待判 {} · 缓存跳过 {} · 人工跳过 {} · 无材料包 {}",
                        summary.total,
                        summary.todo,
                        summary.skipped_cached,
                        summary.skipped_human,
                        summary.missing
                    );
                } else {
                    println!(
                        "dv judge (dry-run): total {} · todo {} · cached {} · human-skipped {} · missing-bundle {}",
                        summary.total,
                        summary.todo,
                        summary.skipped_cached,
                        summary.skipped_human,
                        summary.missing
                    );
                }
            } else if lang.is_zh() {
                println!(
                    "dv judge: 待判 {} · 成功 {} · 失败 {} · 缓存跳过 {} · 人工跳过 {} · 无材料包 {}",
                    summary.todo,
                    summary.ok,
                    summary.failed,
                    summary.skipped_cached,
                    summary.skipped_human,
                    summary.missing
                );
            } else {
                println!(
                    "dv judge: todo {} · ok {} · failed {} · cached {} · human-skipped {} · missing-bundle {}",
                    summary.todo,
                    summary.ok,
                    summary.failed,
                    summary.skipped_cached,
                    summary.skipped_human,
                    summary.missing
                );
            }
            if summary.failed > 0 {
                exit_code("judge_fail")
            } else if summary.has_action {
                exit_code("findings")
            } else {
                exit_code("ok")
            }
        }
        Err(e) => {
            eprintln!("dv judge: {e}");
            if e.usage {
                exit_code("usage")
            } else {
                exit_code("judge_fail")
            }
        }
    }
}
