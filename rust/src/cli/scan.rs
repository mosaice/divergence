use std::path::PathBuf;
use std::process::ExitCode;

use divergence::bundle::BundleParams;
use divergence::config::Config;
use divergence::i18n::Lang;
use divergence::scan::{run_scan, ScanOptions};
use divergence::settings;

use super::{exit_code, next_arg};

struct ParsedScanArgs {
    repo: PathBuf,
    index: Option<PathBuf>,
    adapter: Option<String>,
    skip_index: bool,
    config_path: Option<PathBuf>,
    out_dir: Option<PathBuf>,
    layers_override: Option<Vec<String>>,
    types_cli: Option<bool>,
    bundles_limit_cli: Option<usize>,
    quiet: bool,
    as_json: bool,
}

fn parse_scan_args(args: &[String]) -> Result<ParsedScanArgs, String> {
    let mut repo = PathBuf::from(".");
    let mut index = None;
    let mut adapter = None;
    let mut skip_index = false;
    let mut config_path = None;
    let mut out_dir = None;
    let mut layers_override = None;
    let mut types_cli = None;
    let mut bundles_limit_cli = None;
    let mut quiet = false;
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
            "--bundles" => {
                let raw = next_arg(args, &mut i, "--bundles")?;
                bundles_limit_cli = Some(
                    raw.parse::<usize>()
                        .map_err(|_| format!("--bundles 必须是非负整数：{raw}"))?,
                );
            }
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
            "--no-types" => types_cli = Some(false),
            "--json" => as_json = true,
            "--quiet" | "-q" => quiet = true,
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
        types_cli,
        bundles_limit_cli,
        quiet,
        as_json,
    })
}

pub fn cmd_scan(args: &[String], lang: Lang) -> ExitCode {
    let parsed = match parse_scan_args(args) {
        Ok(p) => p,
        Err(msg) => {
            eprintln!("dv scan: {msg}");
            return exit_code("usage");
        }
    };
    let cfg = match Config::load(&parsed.repo, parsed.config_path.as_deref()) {
        Ok(c) => c,
        Err(err) => {
            eprintln!("dv scan: {err}");
            return exit_code("usage");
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
        bundle: BundleParams::default(),
        bundle_cli: settings::BundleCliOverrides {
            types: parsed.types_cli,
            limit: parsed.bundles_limit_cli,
        },
    };
    match run_scan(&cfg, &opts) {
        Ok(summary) => {
            if parsed.as_json {
                match serde_json::to_string_pretty(&summary) {
                    Ok(s) => println!("{s}"),
                    Err(e) => {
                        eprintln!("dv scan: JSON 序列化失败：{e}");
                        return exit_code("usage");
                    }
                }
            } else if !parsed.quiet {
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
                for w in &summary.warnings {
                    if lang.is_zh()
                        && w.starts_with("indexed ")
                        && summary.docs > 0
                        && summary.units == 0
                    {
                        eprintln!(
                            "dv scan: 警告：已索引 {} 个文档但保留了 0 个单元（请运行 `dv config show` 检查 index.include / index.exclude）",
                            summary.docs
                        );
                    } else if lang.is_zh() {
                        eprintln!("dv scan: 警告：{w}");
                    } else {
                        eprintln!("dv scan: warning: {w}");
                    }
                }
            }
            exit_code("ok")
        }
        Err(err) => {
            eprintln!("dv scan: {err}");
            if err.missing_tool {
                exit_code("missing")
            } else {
                exit_code("usage")
            }
        }
    }
}

pub fn cmd_config(args: &[String], lang: Lang) -> ExitCode {
    if args.first().map(String::as_str) != Some("show") {
        eprintln!(
            "{}",
            lang.pick(
                "dv config: only `dv config show` is supported",
                "dv config: 仅支持 `dv config show`"
            )
        );
        return exit_code("usage");
    }
    let mut repo = PathBuf::from(".");
    let mut config_path = None;
    let mut as_json = false;
    let mut i = 1usize;
    while i < args.len() {
        match args[i].as_str() {
            "--repo" => match next_arg(args, &mut i, "--repo") {
                Ok(v) => repo = PathBuf::from(v),
                Err(e) => {
                    eprintln!("dv config show: {e}");
                    return exit_code("usage");
                }
            },
            "--config" => match next_arg(args, &mut i, "--config") {
                Ok(v) => config_path = Some(PathBuf::from(v)),
                Err(e) => {
                    eprintln!("dv config show: {e}");
                    return exit_code("usage");
                }
            },
            "--json" => as_json = true,
            other => {
                eprintln!("dv config show: 未知参数：{other}");
                return exit_code("usage");
            }
        }
        i += 1;
    }
    let cfg = match Config::load(&repo, config_path.as_deref()) {
        Ok(c) => c,
        Err(e) => {
            eprintln!("dv config show: {e}");
            return exit_code("usage");
        }
    };
    let bundle = match settings::resolve_bundle_params(&cfg, &BundleParams::default()) {
        Ok(b) => b,
        Err(e) => {
            eprintln!("dv config show: {e}");
            return exit_code("usage");
        }
    };
    let resolved = match settings::resolve_settings(&cfg, None, None, &bundle) {
        Ok(r) => r,
        Err(e) => {
            eprintln!("dv config show: {e}");
            return exit_code("usage");
        }
    };
    if as_json {
        let spec = divergence::protocol::spec();
        let out = serde_json::json!({
            "config_path": cfg.source_path().map(|p| p.display().to_string()),
            "versions": {
                "candidates": spec.versions.candidates,
                "bundle": spec.versions.bundle,
                "judge": spec.versions.judge,
                "snapshot": spec.versions.snapshot,
            },
            "fingerprint": resolved.fingerprint,
            "algorithms": resolved.algorithms,
            "bundle": resolved.bundle,
            "index": resolved.index,
            "adapter": cfg.adapter,
            "judge": cfg.judge,
            "ledger": cfg.ledger,
        });
        match serde_json::to_string_pretty(&out) {
            Ok(s) => println!("{s}"),
            Err(e) => {
                eprintln!("dv config show: JSON 序列化失败：{e}");
                return exit_code("usage");
            }
        }
    } else {
        print_config_text(&cfg, &bundle, &resolved);
    }
    exit_code("ok")
}

fn print_config_text(cfg: &Config, bundle: &BundleParams, resolved: &settings::ResolvedSettings) {
    println!(
        "config: {}",
        cfg.source_path()
            .map_or_else(|| "(default)".to_string(), |p| p.display().to_string())
    );
    println!("fingerprint: {}", resolved.fingerprint);
    println!(
        "layers: {}",
        resolved
            .algorithms
            .layers
            .iter()
            .map(|l| format!("{}@{} ({})", l.name, l.version, l.impl_sha))
            .collect::<Vec<_>>()
            .join(", ")
    );
    let m = &resolved.algorithms.merge;
    println!("merge: {}@{} ({})", m.name, m.version, m.impl_sha);
    println!(
        "adapter.name: {} (node_heap_mb={} toolchain={} path={})",
        cfg.adapter.name,
        cfg.adapter.node_heap_mb,
        if cfg.adapter.toolchain.is_empty() {
            "-"
        } else {
            cfg.adapter.toolchain.as_str()
        },
        if cfg.adapter.path.is_empty() {
            "-"
        } else {
            cfg.adapter.path.as_str()
        }
    );
    println!(
        "index.profile: {}",
        resolved.index.profile.as_deref().unwrap_or("null")
    );
    println!("index.include: {:?}", resolved.index.include);
    println!("index.exclude: {:?}", resolved.index.exclude);
    println!(
        "bundle: context={} member_lines={} max_members={} max_lines={} types={} limit={}",
        bundle.context,
        bundle.member_lines,
        bundle.max_members,
        bundle.max_lines,
        bundle.types,
        bundle.limit
    );
    println!(
        "judge: endpoint={} model={} api_key_env={} parallel={} timeout_sec={} retries={}",
        if cfg.judge.endpoint.is_empty() {
            "-"
        } else {
            cfg.judge.endpoint.as_str()
        },
        if cfg.judge.model.is_empty() {
            "-"
        } else {
            cfg.judge.model.as_str()
        },
        cfg.judge.api_key_env,
        cfg.judge.parallel,
        cfg.judge.timeout_sec,
        cfg.judge.retries
    );
    println!(
        "ledger.feedback_path: {}",
        if cfg.ledger.feedback_path.is_empty() {
            "(default)"
        } else {
            cfg.ledger.feedback_path.as_str()
        }
    );
}

pub fn cmd_layers(args: &[String], lang: Lang) -> ExitCode {
    let mut as_json = false;
    for a in args {
        match a.as_str() {
            "--json" => as_json = true,
            other => {
                eprintln!(
                    "{}",
                    lang.pick(
                        &format!("dv layers: unknown flag: {other}"),
                        &format!("dv layers: 未知参数：{other}")
                    )
                );
                return exit_code("usage");
            }
        }
    }
    let items = settings::describe_layers_lang(lang);
    if as_json {
        match serde_json::to_string_pretty(&items) {
            Ok(s) => println!("{s}"),
            Err(e) => {
                eprintln!("dv layers: JSON 序列化失败：{e}");
                return exit_code("usage");
            }
        }
    } else {
        for row in items {
            println!(
                "[{}] {}@{} ({}) — {}",
                row.kind, row.name, row.version, row.impl_sha, row.title
            );
        }
    }
    exit_code("ok")
}

pub fn cmd_adapters(args: &[String], lang: Lang) -> ExitCode {
    let mut repo = PathBuf::from(".");
    let mut config_path = None;
    let mut as_json = false;
    let mut i = 0usize;
    while i < args.len() {
        match args[i].as_str() {
            "--repo" => match next_arg(args, &mut i, "--repo") {
                Ok(v) => repo = PathBuf::from(v),
                Err(e) => {
                    eprintln!("dv adapters: {e}");
                    return exit_code("usage");
                }
            },
            "--config" => match next_arg(args, &mut i, "--config") {
                Ok(v) => config_path = Some(PathBuf::from(v)),
                Err(e) => {
                    eprintln!("dv adapters: {e}");
                    return exit_code("usage");
                }
            },
            "--json" => as_json = true,
            other => {
                eprintln!("dv adapters: 未知参数：{other}");
                return exit_code("usage");
            }
        }
        i += 1;
    }
    let cfg = match Config::load(&repo, config_path.as_deref()) {
        Ok(c) => c,
        Err(e) => {
            eprintln!("dv adapters: {e}");
            return exit_code("usage");
        }
    };
    let items = settings::describe_adapters_lang(&repo, &cfg, lang);
    if as_json {
        match serde_json::to_string_pretty(&items) {
            Ok(s) => println!("{s}"),
            Err(e) => {
                eprintln!("dv adapters: JSON 序列化失败：{e}");
                return exit_code("usage");
            }
        }
    } else {
        for row in items {
            let status = if row.available { "OK" } else { "MISSING" };
            let detail = if row.available {
                row.version
            } else {
                row.reason
            };
            println!("{:<16} {:<7} {}  — {}", row.name, status, detail, row.help);
        }
    }
    exit_code("ok")
}
