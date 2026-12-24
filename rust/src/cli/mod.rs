pub mod help;
pub mod judge;
pub mod ledger;
pub mod report;
pub mod scan;
pub mod tools;

use std::path::Path;
use std::process::ExitCode;

use divergence::config::Config;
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

pub fn usage() {
    println!(
        "dv {} (rust) — 跨语言业务规则分叉检测（原生二进制 .scip + 内置静态 Tree-sitter）

用法：
  dv scan [--repo <dir>] [--index <path.scip|dir>] [--adapter <auto|scip-rust|scip-python|scip-typescript|prebuilt>]
          [--skip-index] [--config <file>] [--out <dir>] [--layers <samename,fieldset,ast_shape>]
          [--bundles <N>] [--no-types] [--json]
  dv judge [--repo <dir>] [--config <file>] [--feedback <path>] [--endpoint <url>] [--model <name>]
           [--only <c1,k2>] [--changed <ref>] [--files <a,b>] [--parallel <N>] [--timeout <sec>]
           [--retries <N>] [--force] [--dry-run] [--json]
  dv verdict <cid|key> [--repo <dir>] [--config <file>] [--feedback <path>]
             [--verdict <fork|shared-shape|unrelated|unsure>] [--consistent <yes|no|unknown>]
             [--severity <high|medium|low>] [--note <text>] [--author <name>] [--clear] [--json]
  dv snapshot [--repo <dir>] [--config <file>] [--feedback <path>] [--force] [--json]
  dv diff <A> <B> [--repo <dir>] [--match-overlap-min <f>] [--format <text|md|json>]
  dv report [--repo <dir>] [--config <file>] [--feedback <path>] [--snapshot <name> | --work]
            [--changed <ref>] [--files <a,b>] [--baseline <ref>] [--format <text|md|json|pr-md>]
  dv config show [--repo <dir>] [--config <file>] [--json]
  dv layers [--json]
  dv adapters [--repo <dir>] [--config <file>] [--json]
  dv doctor [--repo <dir>] [--config <file>] [--json]
  dv eval [--repo <dir>] [--config <file>] [--snapshot <name>] [--labels <path>] [--second-labels <path>] [--json]
  dv bench [--repo <dir>] [--config <file>] [--index <path.scip>] [--layers <l1,l2>] [--clones <N>] [--seed <N>] [--out <file>] [--json]
  dv --version
  dv --help

提示：运行 `dv <命令> --help` 查看各子命令的详细参数与示例。",
        env!("CARGO_PKG_VERSION")
    );
}
