use std::env;

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    match args.first().map(String::as_str) {
        Some("--version") | Some("-V") => {
            println!("dv {} (rust)", env!("CARGO_PKG_VERSION"));
        }
        _ => {
            println!(
                "dv {} (rust) — Phase 1 L0 kernel + streaming SCIP reader",
                env!("CARGO_PKG_VERSION")
            );
            println!("Use `dv --version` or run `cargo test --locked` to verify L0 modules.");
        }
    }
}
