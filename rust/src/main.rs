use std::env;
use std::path::PathBuf;
use std::process::ExitCode;

use divergence::bundle::BundleParams;
use divergence::config::Config;
use divergence::protocol;
use divergence::scan::{run_scan, ScanOptions};

fn usage() {
    println!(
        "dv {} (rust) — 核心扫描引擎（内置静态 Tree-sitter + 流式原生 SCIP）

用法：
  dv scan --index <path.scip|path.json|dir> [--repo <dir>] [--config <file>]
          [--out <dir>] [--layers <samename,fieldset,ast_shape>] [--no-types] [--json]
  dv --version
  dv --help",
        env!("CARGO_PKG_VERSION")
    );
}

fn cmd_scan(args: &[String]) -> ExitCode {
    let usage_exit = ExitCode::from(protocol::spec().exit_codes.usage as u8);
    let mut repo = PathBuf::from(".");
    let mut index: Option<PathBuf> = None;
    let mut config_path: Option<PathBuf> = None;
    let mut out_dir: Option<PathBuf> = None;
    let mut layers_override: Option<Vec<String>> = None;
    let mut types = true;
    let mut as_json = false;

    let mut i = 0usize;
    while i < args.len() {
        match args[i].as_str() {
            "--repo" => {
                i += 1;
                let Some(v) = args.get(i) else {
                    eprintln!("dv scan: --repo 缺少参数");
                    return usage_exit;
                };
                repo = PathBuf::from(v);
            }
            "--index" => {
                i += 1;
                let Some(v) = args.get(i) else {
                    eprintln!("dv scan: --index 缺少参数");
                    return usage_exit;
                };
                index = Some(PathBuf::from(v));
            }
            "--config" => {
                i += 1;
                let Some(v) = args.get(i) else {
                    eprintln!("dv scan: --config 缺少参数");
                    return usage_exit;
                };
                config_path = Some(PathBuf::from(v));
            }
            "--out" => {
                i += 1;
                let Some(v) = args.get(i) else {
                    eprintln!("dv scan: --out 缺少参数");
                    return usage_exit;
                };
                out_dir = Some(PathBuf::from(v));
            }
            "--layers" => {
                i += 1;
                let Some(v) = args.get(i) else {
                    eprintln!("dv scan: --layers 缺少参数");
                    return usage_exit;
                };
                let parsed: Vec<String> = v
                    .split(',')
                    .map(str::trim)
                    .filter(|s| !s.is_empty())
                    .map(str::to_string)
                    .collect();
                if parsed.is_empty() {
                    eprintln!("dv scan: --layers 不能为空");
                    return usage_exit;
                }
                layers_override = Some(parsed);
            }
            "--no-types" => {
                types = false;
            }
            "--json" => {
                as_json = true;
            }
            "--quiet" | "-q" => {}
            other => {
                eprintln!("dv scan: 未知参数：{other}");
                return usage_exit;
            }
        }
        i += 1;
    }

    let Some(index_path) = index else {
        eprintln!("dv scan: Phase 2 需要显式传入 --index <index.scip|scip.json|dir>");
        return usage_exit;
    };

    let cfg = match Config::load(&repo, config_path.as_deref()) {
        Ok(c) => c,
        Err(err) => {
            eprintln!("dv scan: {err}");
            return usage_exit;
        }
    };

    let layers =
        layers_override.unwrap_or_else(|| cfg.layers.iter().map(|l| l.name.clone()).collect());
    let opts = ScanOptions {
        repo,
        index: index_path,
        out_dir,
        layers,
        bundle: BundleParams {
            types,
            ..Default::default()
        },
    };

    match run_scan(&cfg, &opts) {
        Ok(summary) => {
            if as_json {
                match serde_json::to_string_pretty(&summary) {
                    Ok(s) => println!("{s}"),
                    Err(e) => {
                        eprintln!("dv scan: JSON 序列化失败：{e}");
                        return usage_exit;
                    }
                }
            } else {
                println!(
                    "dv scan: docs={} units={} candidates={} bundles={} total={}ms (dataset={}ms layers={}ms merge={}ms bundles={}ms)",
                    summary.docs,
                    summary.units,
                    summary.candidates,
                    summary.bundles,
                    summary.timings.total_ms,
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
            ExitCode::from(protocol::spec().exit_codes.usage as u8)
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
