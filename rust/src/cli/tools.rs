use std::path::PathBuf;
use std::process::ExitCode;

use divergence::bench;
use divergence::bundle::atomic_write_text;
use divergence::config::Config;
use divergence::demo;
use divergence::doctor;
use divergence::eval;
use divergence::layout::Layout;
use divergence::store;

use super::{exit_code, load_cfg_and_layout, next_arg};

pub fn cmd_doctor(args: &[String]) -> ExitCode {
    let mut repo = PathBuf::from(".");
    let mut config_path = None;
    let mut as_json = false;
    let mut i = 0usize;
    while i < args.len() {
        match args[i].as_str() {
            "--repo" => match next_arg(args, &mut i, "--repo") {
                Ok(v) => repo = PathBuf::from(v),
                Err(e) => {
                    eprintln!("dv doctor: {e}");
                    return exit_code("usage");
                }
            },
            "--config" => match next_arg(args, &mut i, "--config") {
                Ok(v) => config_path = Some(PathBuf::from(v)),
                Err(e) => {
                    eprintln!("dv doctor: {e}");
                    return exit_code("usage");
                }
            },
            "--json" => as_json = true,
            other => {
                eprintln!("dv doctor: 未知参数：{other}");
                return exit_code("usage");
            }
        }
        i += 1;
    }
    let cfg = match Config::load(&repo, config_path.as_deref()) {
        Ok(c) => c,
        Err(e) => {
            eprintln!("dv doctor: {e}");
            return exit_code("usage");
        }
    };
    let rows = doctor::run(&repo, &cfg);
    if as_json {
        match serde_json::to_string_pretty(&rows) {
            Ok(s) => println!("{s}"),
            Err(e) => {
                eprintln!("dv doctor: JSON 序列化失败：{e}");
                return exit_code("usage");
            }
        }
    } else {
        print!("{}", doctor::render_text(&rows));
    }
    if doctor::has_failure(&rows) {
        exit_code("missing")
    } else {
        exit_code("ok")
    }
}

pub fn cmd_eval(args: &[String]) -> ExitCode {
    let mut repo = PathBuf::from(".");
    let mut config_path = None;
    let mut snapshot = None;
    let mut labels_path = None;
    let mut second_path = None;
    let mut as_json = false;
    let mut i = 0usize;
    while i < args.len() {
        match args[i].as_str() {
            "--repo" => match next_arg(args, &mut i, "--repo") {
                Ok(v) => repo = PathBuf::from(v),
                Err(e) => {
                    eprintln!("dv eval: {e}");
                    return exit_code("usage");
                }
            },
            "--config" => match next_arg(args, &mut i, "--config") {
                Ok(v) => config_path = Some(PathBuf::from(v)),
                Err(e) => {
                    eprintln!("dv eval: {e}");
                    return exit_code("usage");
                }
            },
            "--snapshot" => match next_arg(args, &mut i, "--snapshot") {
                Ok(v) => snapshot = Some(v.to_string()),
                Err(e) => {
                    eprintln!("dv eval: {e}");
                    return exit_code("usage");
                }
            },
            "--labels" => match next_arg(args, &mut i, "--labels") {
                Ok(v) => labels_path = Some(PathBuf::from(v)),
                Err(e) => {
                    eprintln!("dv eval: {e}");
                    return exit_code("usage");
                }
            },
            "--second-labels" => match next_arg(args, &mut i, "--second-labels") {
                Ok(v) => second_path = Some(PathBuf::from(v)),
                Err(e) => {
                    eprintln!("dv eval: {e}");
                    return exit_code("usage");
                }
            },
            "--json" => as_json = true,
            other => {
                eprintln!("dv eval: 未知参数：{other}");
                return exit_code("usage");
            }
        }
        i += 1;
    }
    let (_cfg, layout) = match load_cfg_and_layout(&repo, config_path.as_deref(), None) {
        Ok(pair) => pair,
        Err(e) => {
            eprintln!("dv eval: {e}");
            return exit_code("usage");
        }
    };
    let snap_name = match store::resolve_snapshot(&layout, snapshot.as_deref().unwrap_or("")) {
        Ok(n) => n,
        Err(e) => {
            eprintln!("dv eval: {e}");
            return exit_code("usage");
        }
    };
    let (_meta, forks) = match store::load_snapshot(&layout, &snap_name) {
        Ok(pair) => pair,
        Err(e) => {
            eprintln!("dv eval: {e}");
            return exit_code("usage");
        }
    };
    let lpath = labels_path.unwrap_or_else(|| layout.eval_labels_jsonl());
    let labels = match eval::load_labels(&lpath) {
        Ok(m) => m,
        Err(e) => {
            eprintln!("dv eval: {e}");
            return exit_code("usage");
        }
    };
    let second = match second_path {
        Some(ref sp) => match eval::load_labels(sp) {
            Ok(m) => Some(m),
            Err(e) => {
                eprintln!("dv eval: {e}");
                return exit_code("usage");
            }
        },
        None => None,
    };
    let report = eval::evaluate(&snap_name, &forks, &labels, second.as_ref());
    if as_json {
        match serde_json::to_string_pretty(&report) {
            Ok(s) => println!("{s}"),
            Err(e) => {
                eprintln!("dv eval: JSON 序列化失败：{e}");
                return exit_code("usage");
            }
        }
    } else {
        print!("{}", eval::render_text(&report));
    }
    exit_code("ok")
}

pub fn cmd_demo(args: &[String]) -> ExitCode {
    let mut examples = None;
    let mut keep = None;
    let mut i = 0usize;
    while i < args.len() {
        match args[i].as_str() {
            "--examples" => match next_arg(args, &mut i, "--examples") {
                Ok(v) => examples = Some(PathBuf::from(v)),
                Err(e) => {
                    eprintln!("dv demo: {e}");
                    return exit_code("usage");
                }
            },
            "--keep" => match next_arg(args, &mut i, "--keep") {
                Ok(v) => keep = Some(PathBuf::from(v)),
                Err(e) => {
                    eprintln!("dv demo: {e}");
                    return exit_code("usage");
                }
            },
            other => {
                eprintln!("dv demo: 未知参数：{other}");
                return exit_code("usage");
            }
        }
        i += 1;
    }
    match demo::run(examples.as_deref(), keep.as_deref()) {
        Ok(txt) => {
            print!("{txt}");
            exit_code("ok")
        }
        Err(e) => {
            eprintln!("dv demo: {e}");
            exit_code("usage")
        }
    }
}

struct ParsedBenchArgs {
    repo: PathBuf,
    index: Option<PathBuf>,
    config_path: Option<PathBuf>,
    layers: Option<Vec<String>>,
    clones: usize,
    seed: u64,
    out: Option<PathBuf>,
    as_json: bool,
}

fn parse_bench_args(args: &[String]) -> Result<ParsedBenchArgs, String> {
    let mut out = ParsedBenchArgs {
        repo: PathBuf::from("."),
        index: None,
        config_path: None,
        layers: None,
        clones: 24,
        seed: 0,
        out: None,
        as_json: false,
    };
    let mut i = 0usize;
    while i < args.len() {
        match args[i].as_str() {
            "--repo" => out.repo = PathBuf::from(next_arg(args, &mut i, "--repo")?),
            "--index" => out.index = Some(PathBuf::from(next_arg(args, &mut i, "--index")?)),
            "--config" => {
                out.config_path = Some(PathBuf::from(next_arg(args, &mut i, "--config")?));
            }
            "--layers" => {
                let raw = next_arg(args, &mut i, "--layers")?;
                let list: Vec<String> = raw
                    .split(',')
                    .map(str::trim)
                    .filter(|s| !s.is_empty())
                    .map(str::to_string)
                    .collect();
                if list.is_empty() {
                    return Err("--layers 不能为空".into());
                }
                out.layers = Some(list);
            }
            "--clones" => {
                let raw = next_arg(args, &mut i, "--clones")?;
                out.clones = raw
                    .parse::<usize>()
                    .map_err(|_| format!("--clones 必须是非负整数：{raw}"))?;
            }
            "--seed" => {
                let raw = next_arg(args, &mut i, "--seed")?;
                out.seed = raw
                    .parse::<u64>()
                    .map_err(|_| format!("--seed 必须是非负整数：{raw}"))?;
            }
            "--out" => out.out = Some(PathBuf::from(next_arg(args, &mut i, "--out")?)),
            "--json" => out.as_json = true,
            other => return Err(format!("未知参数：{other}")),
        }
        i += 1;
    }
    Ok(out)
}

pub fn cmd_bench(args: &[String]) -> ExitCode {
    let parsed = match parse_bench_args(args) {
        Ok(p) => p,
        Err(e) => {
            eprintln!("dv bench: {e}");
            return exit_code("usage");
        }
    };
    let cfg = match Config::load(&parsed.repo, parsed.config_path.as_deref()) {
        Ok(c) => c,
        Err(e) => {
            eprintln!("dv bench: {e}");
            return exit_code("usage");
        }
    };
    let index_path = parsed.index.unwrap_or_else(|| {
        let layout = Layout::new(&parsed.repo, None);
        let work_scip = layout.scip_bin();
        if work_scip.is_file() {
            work_scip
        } else {
            parsed.repo.join("index.scip")
        }
    });
    let layers = parsed
        .layers
        .unwrap_or_else(|| cfg.layers.iter().map(|l| l.name.clone()).collect());
    let report = match bench::run(
        &parsed.repo,
        &index_path,
        &cfg,
        &layers,
        parsed.clones,
        parsed.seed,
    ) {
        Ok(r) => r,
        Err(e) => {
            eprintln!("dv bench: {e}");
            return exit_code("usage");
        }
    };
    let json_txt = match serde_json::to_string_pretty(&report) {
        Ok(s) => s + "\n",
        Err(e) => {
            eprintln!("dv bench: JSON 序列化失败：{e}");
            return exit_code("usage");
        }
    };
    if let Some(ref out_path) = parsed.out {
        if let Err(e) = atomic_write_text(out_path, &json_txt) {
            eprintln!("dv bench: 写 --out 失败：{e}");
            return exit_code("usage");
        }
    }
    if parsed.as_json {
        print!("{json_txt}");
    } else {
        print!("{}", bench::render_text(&report));
    }
    exit_code("ok")
}
