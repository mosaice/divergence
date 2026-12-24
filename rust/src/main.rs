use std::env;
use std::path::PathBuf;
use std::process::ExitCode;

use divergence::bundle::BundleParams;
use divergence::config::Config;
use divergence::protocol;
use divergence::scan::{run_scan, ScanOptions};

struct ParsedScanArgs {
    repo: PathBuf,
    index: Option<PathBuf>,
    adapter: Option<String>,
    skip_index: bool,
    config_path: Option<PathBuf>,
    out_dir: Option<PathBuf>,
    layers_override: Option<Vec<String>>,
    types: bool,
    as_json: bool,
}

fn usage() {
    println!(
        "dv {} (rust) — 跨语言业务规则分叉检测（原生二进制 .scip + 内置静态 Tree-sitter）

用法：
  dv scan [--repo <dir>] [--index <path.scip|dir>] [--adapter <auto|scip-rust|scip-python|scip-typescript|prebuilt>]
          [--skip-index] [--config <file>] [--out <dir>] [--layers <samename,fieldset,ast_shape>] [--no-types] [--json]
  dv --version
  dv --help",
        env!("CARGO_PKG_VERSION")
    );
}

fn next_arg<'a>(args: &'a [String], i: &mut usize, flag: &str) -> Result<&'a str, String> {
    *i += 1;
    args.get(*i)
        .map(String::as_str)
        .ok_or_else(|| format!("{flag} 缺少参数"))
}

fn parse_scan_args(args: &[String]) -> Result<ParsedScanArgs, String> {
    let mut repo = PathBuf::from(".");
    let mut index = None;
    let mut adapter = None;
    let mut skip_index = false;
    let mut config_path = None;
    let mut out_dir = None;
    let mut layers_override = None;
    let mut types = true;
    let mut as_json = false;

    let mut i = 0usize;
    while i < args.len() {
        match args[i].as_str() {
            "--repo" => repo = PathBuf::from(next_arg(args, &mut i, "--repo")?),
            "--index" => index = Some(PathBuf::from(next_arg(args, &mut i, "--index")?)),
            "--adapter" => adapter = Some(next_arg(args, &mut i, "--adapter")?.to_string()),
            "--skip-index" => skip_index = true,
            "--config" => config_path = Some(PathBuf::from(next_arg(args, &mut i, "--config")?)),
            "--out" => out_dir = Some(PathBuf::from(next_arg(args, &mut i, "--out")?)),
            "--layers" => {
                let raw = next_arg(args, &mut i, "--layers")?;
                let parsed: Vec<String> = raw
                    .split(',')
                    .map(str::trim)
                    .filter(|s| !s.is_empty())
                    .map(str::to_string)
                    .collect();
                if parsed.is_empty() {
                    return Err("--layers 不能为空".to_string());
                }
                layers_override = Some(parsed);
            }
            "--no-types" => types = false,
            "--json" => as_json = true,
            "--quiet" | "-q" => {}
            other => return Err(format!("未知参数：{other}")),
        }
        i += 1;
    }

    Ok(ParsedScanArgs {
        repo,
        index,
        adapter,
        skip_index,
        config_path,
        out_dir,
        layers_override,
        types,
        as_json,
    })
}

fn cmd_scan(args: &[String]) -> ExitCode {
    let usage_exit = ExitCode::from(protocol::spec().exit_codes.usage as u8);
    let missing_exit = ExitCode::from(protocol::spec().exit_codes.missing as u8);
    let parsed = match parse_scan_args(args) {
        Ok(p) => p,
        Err(msg) => {
            eprintln!("dv scan: {msg}");
            return usage_exit;
        }
    };
    let cfg = match Config::load(&parsed.repo, parsed.config_path.as_deref()) {
        Ok(c) => c,
        Err(err) => {
            eprintln!("dv scan: {err}");
            return usage_exit;
        }
    };
    let layers = parsed
        .layers_override
        .unwrap_or_else(|| cfg.layers.iter().map(|l| l.name.clone()).collect());
    let opts = ScanOptions {
        repo: parsed.repo,
        index: parsed.index,
        adapter: parsed.adapter,
        skip_index: parsed.skip_index,
        out_dir: parsed.out_dir,
        layers,
        bundle: BundleParams {
            types: parsed.types,
            ..Default::default()
        },
    };
    match run_scan(&cfg, &opts) {
        Ok(summary) => {
            if parsed.as_json {
                match serde_json::to_string_pretty(&summary) {
                    Ok(s) => println!("{s}"),
                    Err(e) => {
                        eprintln!("dv scan: JSON 序列化失败：{e}");
                        return usage_exit;
                    }
                }
            } else {
                println!(
                    "dv scan: adapter={} docs={} units={} candidates={} bundles={} total={}ms (index={}ms dataset={}ms layers={}ms merge={}ms bundles={}ms)",
                    summary.adapter,
                    summary.docs,
                    summary.units,
                    summary.candidates,
                    summary.bundles,
                    summary.timings.total_ms,
                    summary.timings.index_ms,
                    summary.timings.dataset_ms,
                    summary.timings.layers_ms,
                    summary.timings.merge_ms,
                    summary.timings.bundles_ms,
                );
            }
            ExitCode::SUCCESS
        }
        Err(err) => {
            eprintln!("dv scan: {err}");
            if err.missing_tool {
                missing_exit
            } else {
                usage_exit
            }
        }
    }
}

fn main() -> ExitCode {
    let args: Vec<String> = env::args().skip(1).collect();
    match args.first().map(String::as_str) {
        Some("--version") | Some("-V") => {
            println!("dv {} (rust)", env!("CARGO_PKG_VERSION"));
            ExitCode::SUCCESS
        }
        Some("--help") | Some("-h") | None => {
            usage();
            ExitCode::SUCCESS
        }
        Some("scan") => cmd_scan(&args[1..]),
        Some(other) => {
            eprintln!("dv: 未知命令：{other}（运行 `dv --help` 查看用法）");
            ExitCode::from(protocol::spec().exit_codes.usage as u8)
        }
    }
}
