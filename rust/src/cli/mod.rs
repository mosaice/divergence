pub mod help;
pub mod judge;
pub mod ledger;
pub mod report;
pub mod scan;
pub mod tools;

use std::path::Path;
use std::process::ExitCode;

use divergence::config::Config;
use divergence::i18n::Lang;
use divergence::layout::{resolve_feedback_path, Layout};
use divergence::protocol;

pub fn exit_code(kind: &str) -> ExitCode {
    let ec = &protocol::spec().exit_codes;
    let code = match kind {
        "ok" => ec.ok,
        "findings" => ec.findings,
        "missing" => ec.missing,
        "judge_fail" => ec.judge_fail,
        _ => ec.usage,
    };
    ExitCode::from(code as u8)
}

pub fn next_arg<'a>(args: &'a [String], i: &mut usize, flag: &str) -> Result<&'a str, String> {
    *i += 1;
    args.get(*i)
        .map(String::as_str)
        .ok_or_else(|| format!("{flag} 缺少参数"))
}

pub fn split_csv(raw: &str) -> Vec<String> {
    raw.split(',')
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(str::to_string)
        .collect()
}

/// Strip global `--lang <en|zh>` / `--lang=<en|zh>` and split `--flag=value` into `["--flag", "value"]`
/// for all arguments before `--`. Everything after `--` is preserved verbatim.
pub fn normalize_args(raw: &[String]) -> Result<(Lang, Vec<String>), String> {
    let mut lang_override: Option<String> = None;
    let mut out = Vec::with_capacity(raw.len());
    let mut passthrough = false;
    let mut i = 0usize;
    while i < raw.len() {
        let arg = &raw[i];
        if passthrough {
            out.push(arg.clone());
            i += 1;
            continue;
        }
        if arg == "--" {
            passthrough = true;
            out.push(arg.clone());
            i += 1;
            continue;
        }
        if arg == "--lang" {
            i += 1;
            let val = raw
                .get(i)
                .ok_or_else(|| "--lang requires a value (en or zh)".to_string())?;
            lang_override = Some(val.clone());
            i += 1;
            continue;
        }
        if let Some(val) = arg.strip_prefix("--lang=") {
            lang_override = Some(val.to_string());
            i += 1;
            continue;
        }
        if arg.starts_with("--") {
            if let Some((flag, val)) = arg.split_once('=') {
                out.push(flag.to_string());
                out.push(val.to_string());
                i += 1;
                continue;
            }
        }
        out.push(arg.clone());
        i += 1;
    }
    let lang = Lang::detect(lang_override.as_deref())?;
    Ok((lang, out))
}

pub fn load_cfg_and_layout(
    repo: &Path,
    config_path: Option<&Path>,
    cli_feedback: Option<&str>,
) -> Result<(Config, Layout), String> {
    let cfg = Config::load(repo, config_path).map_err(|e| e.to_string())?;
    let fb = resolve_feedback_path(repo, &cfg.ledger.feedback_path, cli_feedback)
        .map_err(|e| e.to_string())?;
    Ok((cfg, Layout::new(repo, fb)))
}

pub fn usage(lang: Lang) {
    let ver = env!("CARGO_PKG_VERSION");
    if lang.is_zh() {
        println!(
            "dv {ver} (rust) — 跨语言业务规则分叉检测（原生二进制 .scip + 内置静态 Tree-sitter）

用法：
  dv <命令> [参数]

核心命令：
  dv scan [--repo <dir>] [--index <path.scip|dir>] [--adapter <auto|scip-rust|scip-python|scip-typescript|prebuilt>]
          [--skip-index] [--config <file>] [--out <dir>] [--layers <samename,fieldset,ast_shape>]
          [--bundles <N>] [--no-types] [--quiet] [--json]
  dv report [--repo <dir>] [--config <file>] [--feedback <path>] [--snapshot <name> | --work]
            [--changed <ref>] [--files <a,b>] [--baseline <ref>] [--format <text|md|json|pr-md>]
  dv judge [--repo <dir>] [--config <file>] [--feedback <path>] [--endpoint <url>] [--model <name>]
           [--only <c001,key>] [--changed <ref>] [--files <a,b>] [--parallel <N>] [--timeout <sec>]
           [--retries <N>] [--force] [--dry-run] [--quiet] [--json]
  dv doctor [--repo <dir>] [--config <file>] [--json]

可选账本与快照：
  dv verdict <cid|key> [--repo <dir>] [--config <file>] [--feedback <path>]
             [--verdict <fork|shared-shape|unrelated|unsure>] [--consistent <yes|no|unknown>]
             [--severity <high|medium|low>] [--note <text>] [--author <name>] [--clear] [--json]
  dv snapshot [--repo <dir>] [--config <file>] [--feedback <path>] [--force] [--json]
  dv diff <A> <B> [--repo <dir>] [--config <file>] [--feedback <path>]
          [--match-overlap-min <f>] [--format <text|md|json>]

诊断与维护：
  dv config show [--repo <dir>] [--config <file>] [--json]
  dv layers [--json]
  dv adapters [--repo <dir>] [--config <file>] [--json]
  dv eval [--repo <dir>] [--config <file>] [--snapshot <name>] [--labels <path>] [--second-labels <path>] [--json]
  dv bench [--repo <dir>] [--config <file>] [--index <path.scip>] [--layers <l1,l2>] [--clones <N>] [--seed <N>] [--out <file>] [--json]

全局选项：
  --lang <en|zh>   切换输出语言（也可设置环境变量 DV_LANG=en|zh）
  --version        打印版本号
  --help           打印帮助信息

提示：运行 `dv <命令> --help` 查看各子命令的详细参数与示例。"
        );
    } else {
        println!(
            "dv {ver} (rust) — Cross-language business rule divergence detection (native .scip + built-in Tree-sitter)

Usage:
  dv <command> [options]

Core commands:
  dv scan [--repo <dir>] [--index <path.scip|dir>] [--adapter <auto|scip-rust|scip-python|scip-typescript|prebuilt>]
          [--skip-index] [--config <file>] [--out <dir>] [--layers <samename,fieldset,ast_shape>]
          [--bundles <N>] [--no-types] [--quiet] [--json]
  dv report [--repo <dir>] [--config <file>] [--feedback <path>] [--snapshot <name> | --work]
            [--changed <ref>] [--files <a,b>] [--baseline <ref>] [--format <text|md|json|pr-md>]
  dv judge [--repo <dir>] [--config <file>] [--feedback <path>] [--endpoint <url>] [--model <name>]
           [--only <c001,key>] [--changed <ref>] [--files <a,b>] [--parallel <N>] [--timeout <sec>]
           [--retries <N>] [--force] [--dry-run] [--quiet] [--json]
  dv doctor [--repo <dir>] [--config <file>] [--json]

Optional ledger & snapshots:
  dv verdict <cid|key> [--repo <dir>] [--config <file>] [--feedback <path>]
             [--verdict <fork|shared-shape|unrelated|unsure>] [--consistent <yes|no|unknown>]
             [--severity <high|medium|low>] [--note <text>] [--author <name>] [--clear] [--json]
  dv snapshot [--repo <dir>] [--config <file>] [--feedback <path>] [--force] [--json]
  dv diff <A> <B> [--repo <dir>] [--config <file>] [--feedback <path>]
          [--match-overlap-min <f>] [--format <text|md|json>]

Diagnostics & maintenance:
  dv config show [--repo <dir>] [--config <file>] [--json]
  dv layers [--json]
  dv adapters [--repo <dir>] [--config <file>] [--json]
  dv eval [--repo <dir>] [--config <file>] [--snapshot <name>] [--labels <path>] [--second-labels <path>] [--json]
  dv bench [--repo <dir>] [--config <file>] [--index <path.scip>] [--layers <l1,l2>] [--clones <N>] [--seed <N>] [--out <file>] [--json]

Global options:
  --lang <en|zh>   Output language override (or set DV_LANG=en|zh)
  --version        Print version
  --help           Print help

Tip: run `dv <command> --help` for detailed flags and examples."
        );
    }
}
