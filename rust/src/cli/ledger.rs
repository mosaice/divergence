use std::path::PathBuf;
use std::process::ExitCode;

use serde_json::json;

use divergence::i18n::Lang;
use divergence::protocol;
use divergence::store;
use divergence::timefmt;

use super::{exit_code, load_cfg_and_layout, next_arg};

struct ParsedVerdictArgs {
    target: String,
    repo: PathBuf,
    config_path: Option<PathBuf>,
    feedback: Option<String>,
    verdict: Option<String>,
    consistent: Option<String>,
    severity: Option<String>,
    note: String,
    author: String,
    clear: bool,
    as_json: bool,
}

fn parse_verdict_args(args: &[String]) -> Result<ParsedVerdictArgs, String> {
    let mut target: Option<String> = None;
    let mut out = ParsedVerdictArgs {
        target: String::new(),
        repo: PathBuf::from("."),
        config_path: None,
        feedback: None,
        verdict: None,
        consistent: None,
        severity: None,
        note: String::new(),
        author: String::new(),
        clear: false,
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
            "--verdict" => out.verdict = Some(next_arg(args, &mut i, "--verdict")?.to_string()),
            "--consistent" => {
                out.consistent = Some(next_arg(args, &mut i, "--consistent")?.to_string());
            }
            "--severity" => out.severity = Some(next_arg(args, &mut i, "--severity")?.to_string()),
            "--note" => out.note = next_arg(args, &mut i, "--note")?.to_string(),
            "--author" => out.author = next_arg(args, &mut i, "--author")?.to_string(),
            "--clear" => out.clear = true,
            "--json" => out.as_json = true,
            other if other.starts_with('-') => return Err(format!("未知参数：{other}")),
            pos => {
                if target.is_some() {
                    return Err(format!("多余的位置参数：{pos}"));
                }
                target = Some(pos.to_string());
            }
        }
        i += 1;
    }
    out.target =
        target.ok_or_else(|| "用法：dv verdict <cid|key> [--verdict ...] [--clear]".to_string())?;
    Ok(out)
}

fn is_hex_key(s: &str) -> bool {
    s.len() == 16 && s.bytes().all(|b| b.is_ascii_hexdigit())
}

fn validate_verdict_fields(p: &ParsedVerdictArgs) -> Result<(), String> {
    if p.clear {
        if p.verdict.is_some() || p.consistent.is_some() || p.severity.is_some() {
            return Err("--clear 不能与 --verdict / --consistent / --severity 同用".to_string());
        }
        return Ok(());
    }
    let spec = protocol::spec();
    let v = p
        .verdict
        .as_deref()
        .ok_or_else(|| "必须指定 --verdict 或 --clear".to_string())?;
    if !spec.verdicts.iter().any(|x| x == v) {
        return Err(format!("--verdict 必须是 {} 之一", spec.verdicts.join("/")));
    }
    if let Some(c) = p.consistent.as_deref() {
        if !spec.consistents.iter().any(|x| x == c) {
            return Err(format!(
                "--consistent 必须是 {} 之一",
                spec.consistents.join("/")
            ));
        }
    }
    if let Some(s) = p.severity.as_deref() {
        if !s.is_empty() && !spec.severities.iter().any(|x| x == s) {
            return Err(format!(
                "--severity 必须是 {} 之一",
                spec.severities.join("/")
            ));
        }
    }
    Ok(())
}

type VerdictContext = (
    Vec<divergence::algo::Candidate>,
    std::collections::BTreeMap<String, String>,
);

fn load_verdict_context(layout: &divergence::layout::Layout) -> Result<VerdictContext, String> {
    let cands = if layout.candidates_jsonl().is_file() {
        store::read_candidates(layout).map_err(|e| e.to_string())?
    } else {
        Vec::new()
    };
    store::read_feedback(layout).map_err(|e| e.to_string())?;
    let bundles = if cands.is_empty() {
        std::collections::BTreeMap::new()
    } else {
        store::read_bundles_json(layout).map_err(|e| e.to_string())?
    };
    Ok((cands, bundles))
}

pub fn cmd_verdict(args: &[String], lang: Lang) -> ExitCode {
    let parsed = match parse_verdict_args(args) {
        Ok(p) => p,
        Err(e) => {
            eprintln!("dv verdict: {e}");
            return exit_code("usage");
        }
    };
    if let Err(e) = validate_verdict_fields(&parsed) {
        eprintln!("dv verdict: {e}");
        return exit_code("usage");
    }
    let (_cfg, layout) = match load_cfg_and_layout(
        &parsed.repo,
        parsed.config_path.as_deref(),
        parsed.feedback.as_deref(),
    ) {
        Ok(pair) => pair,
        Err(e) => {
            eprintln!("dv verdict: {e}");
            return exit_code("usage");
        }
    };
    let (cands, bundles) = match load_verdict_context(&layout) {
        Ok(ctx) => ctx,
        Err(e) => {
            eprintln!("dv verdict: {e}");
            return exit_code("usage");
        }
    };
    let matched = cands
        .iter()
        .find(|c| c.key.eq_ignore_ascii_case(&parsed.target) || c.cid == parsed.target);
    let (cid, key) = match matched {
        Some(c) => (c.cid.clone(), c.key.clone()),
        None if is_hex_key(&parsed.target) => (String::new(), parsed.target.to_ascii_lowercase()),
        None => {
            eprintln!(
                "dv verdict: 找不到候选 {}（先跑 dv scan 或传入 16 位 hex key）",
                parsed.target
            );
            return exit_code("usage");
        }
    };

    let entry = json!({
        "cid": cid,
        "key": key,
        "verdict": if parsed.clear { "" } else { parsed.verdict.as_deref().unwrap_or("") },
        "consistent": if parsed.clear { "unknown" } else { parsed.consistent.as_deref().unwrap_or("unknown") },
        "severity": if parsed.clear { "" } else { parsed.severity.as_deref().unwrap_or("") },
        "note": parsed.note,
        "author": parsed.author,
        "source": "human",
        "at": timefmt::now_iso_utc(),
    });
    if let Err(e) = store::append_feedback(&layout, &entry) {
        eprintln!("dv verdict: {e}");
        return exit_code("usage");
    }
    if !cands.is_empty() {
        let feedback = match store::read_feedback(&layout) {
            Ok(fb) => fb,
            Err(e) => {
                eprintln!("dv verdict: {e}");
                return exit_code("usage");
            }
        };
        let (forks, _stale) = store::build_forks(&layout, &cands, &bundles, &feedback);
        if let Err(e) = store::collect(&layout, &forks) {
            eprintln!("dv verdict: {e}");
            return exit_code("usage");
        }
    }
    if parsed.as_json {
        match serde_json::to_string_pretty(&entry) {
            Ok(s) => println!("{s}"),
            Err(e) => {
                eprintln!("dv verdict: JSON 序列化失败：{e}");
                return exit_code("usage");
            }
        }
    } else if parsed.clear {
        println!(
            "{}",
            lang.pick(
                &format!("Cleared human verdict for {key}"),
                &format!("已清除 {key} 的人工结论")
            )
        );
    } else {
        let v = entry["verdict"].as_str().unwrap_or("");
        let c = entry["consistent"].as_str().unwrap_or("unknown");
        println!(
            "{}",
            lang.pick(
                &format!("Recorded {key}: verdict={v} consistent={c}"),
                &format!("已记录 {key}：verdict={v} consistent={c}")
            )
        );
    }
    exit_code("ok")
}

pub fn cmd_snapshot(args: &[String], lang: Lang) -> ExitCode {
    let mut repo = PathBuf::from(".");
    let mut config_path = None;
    let mut feedback = None;
    let mut force = false;
    let mut as_json = false;
    let mut i = 0usize;
    while i < args.len() {
        match args[i].as_str() {
            "--repo" => match next_arg(args, &mut i, "--repo") {
                Ok(v) => repo = PathBuf::from(v),
                Err(e) => {
                    eprintln!("dv snapshot: {e}");
                    return exit_code("usage");
                }
            },
            "--config" => match next_arg(args, &mut i, "--config") {
                Ok(v) => config_path = Some(PathBuf::from(v)),
                Err(e) => {
                    eprintln!("dv snapshot: {e}");
                    return exit_code("usage");
                }
            },
            "--feedback" => match next_arg(args, &mut i, "--feedback") {
                Ok(v) => feedback = Some(v.to_string()),
                Err(e) => {
                    eprintln!("dv snapshot: {e}");
                    return exit_code("usage");
                }
            },
            "--force" => force = true,
            "--json" => as_json = true,
            other => {
                eprintln!("dv snapshot: 未知参数：{other}");
                return exit_code("usage");
            }
        }
        i += 1;
    }
    let (_cfg, layout) =
        match load_cfg_and_layout(&repo, config_path.as_deref(), feedback.as_deref()) {
            Ok(pair) => pair,
            Err(e) => {
                eprintln!("dv snapshot: {e}");
                return exit_code("usage");
            }
        };
    match store::save_snapshot(&repo, &layout, force) {
        Ok(meta) => {
            if as_json {
                match serde_json::to_string_pretty(&meta) {
                    Ok(s) => println!("{s}"),
                    Err(e) => {
                        eprintln!("dv snapshot: JSON 序列化失败：{e}");
                        return exit_code("usage");
                    }
                }
            } else {
                let name = meta["name"].as_str().unwrap_or("");
                let total = meta["total"].as_u64().unwrap_or(0);
                let stale = meta["stale"].as_u64().unwrap_or(0);
                let forced = meta["forced"].as_bool().unwrap_or(false);
                println!(
                    "{}",
                    lang.pick(
                        &format!(
                            "Saved snapshot {name} (candidates {total}, stale {stale}, forced={forced})"
                        ),
                        &format!("已存档快照 {name}（候选 {total}，stale {stale}，forced={forced}）")
                    )
                );
            }
            exit_code("ok")
        }
        Err(e) => {
            eprintln!("dv snapshot: {e}");
            exit_code("usage")
        }
    }
}
