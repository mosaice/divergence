mod cli;

use std::env;
use std::process::ExitCode;

fn main() -> ExitCode {
    let raw: Vec<String> = env::args().skip(1).collect();
    let (lang, args) = match cli::normalize_args(&raw) {
        Ok(pair) => pair,
        Err(msg) => {
            eprintln!("dv: {msg}");
            return cli::exit_code("usage");
        }
    };
    match args.first().map(String::as_str) {
        Some("--version") | Some("-V") => {
            println!("dv {} (rust)", env!("CARGO_PKG_VERSION"));
            ExitCode::SUCCESS
        }
        Some("--help") | Some("-h") | None => {
            cli::usage(lang);
            ExitCode::SUCCESS
        }
        Some(cmd)
            if args[1..]
                .iter()
                .take_while(|a| a.as_str() != "--")
                .any(|a| a == "--help" || a == "-h") =>
        {
            if let Some(txt) = cli::help::subcommand_help(cmd, lang) {
                println!("{txt}");
                ExitCode::SUCCESS
            } else {
                eprintln!(
                    "{}",
                    lang.pick(
                        &format!("dv: unknown command: {cmd} (run `dv --help` for usage)"),
                        &format!("dv: 未知命令：{cmd}（运行 `dv --help` 查看用法）")
                    )
                );
                cli::exit_code("usage")
            }
        }
        Some("scan") => cli::scan::cmd_scan(&args[1..], lang),
        Some("judge") => cli::judge::cmd_judge(&args[1..], lang),
        Some("config") => cli::scan::cmd_config(&args[1..], lang),
        Some("layers") => cli::scan::cmd_layers(&args[1..], lang),
        Some("adapters") => cli::scan::cmd_adapters(&args[1..], lang),
        Some("verdict") => cli::ledger::cmd_verdict(&args[1..], lang),
        Some("snapshot") => cli::ledger::cmd_snapshot(&args[1..], lang),
        Some("diff") => cli::report::cmd_diff(&args[1..], lang),
        Some("report") => cli::report::cmd_report(&args[1..], lang),
        Some("doctor") => cli::tools::cmd_doctor(&args[1..], lang),
        Some("eval") => cli::tools::cmd_eval(&args[1..], lang),
        Some("bench") => cli::tools::cmd_bench(&args[1..], lang),
        Some(other) => {
            eprintln!(
                "{}",
                lang.pick(
                    &format!("dv: unknown command: {other} (run `dv --help` for usage)"),
                    &format!("dv: 未知命令：{other}（运行 `dv --help` 查看用法）")
                )
            );
            cli::exit_code("usage")
        }
    }
}
