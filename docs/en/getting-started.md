# Quick Start

Go from zero to a working scan, verdict, and snapshot in five minutes.

## 1. Install `dv`

=== "macOS / Linux"

    ```sh
    curl -fsSL https://raw.githubusercontent.com/mosaice/divergence/main/scripts/install.sh | sh
    dv --version
    ```

    `install.sh` verifies SHA-256 checksums against `SHA256SUMS` from [GitHub Releases](https://github.com/mosaice/divergence/releases/latest) and installs into `~/.local/bin` by default (override with `DV_INSTALL_DIR`).

=== "Windows"

    Download the `x86_64-pc-windows-msvc` `.zip` archive from
    [GitHub Releases](https://github.com/mosaice/divergence/releases/latest), verify it against
    `SHA256SUMS`, extract `dv.exe`, and add it to your `PATH`.

=== "From Source"

    ```sh
    cargo build --release --manifest-path rust/Cargo.toml --locked
    ./rust/target/release/dv --version
    ```

!!! tip "macOS Gatekeeper"
    Prebuilt macOS binaries are currently unsigned. If a browser download is blocked by Gatekeeper, clear the quarantine attribute:
    ```sh
    xattr -d com.apple.quarantine /path/to/dv
    ```

## 2. Install SCIP Indexers (Only for Your Languages)

SCIP indexers are decoupled from `dv`. Install only the ones for the languages in your repository:

```sh
rustup component add rust-analyzer            # Rust
pnpm add -g @sourcegraph/scip-python          # Python
pnpm add -g @sourcegraph/scip-typescript      # TypeScript / JavaScript
```

Check your environment with `dv doctor`:

```console
$ dv --lang en doctor
[OK  ] config                   fingerprint=b73c78736a38
[OK  ] git                      git version 2.54.0 (Apple Git-157)
[OK  ] tree-sitter              statically compiled (py/js/ts/tsx/rs)
[OK  ] repo                     .
[OK  ] repo.git                 HEAD=17bcfd1 (main)
[OK  ] adapter.scip-typescript  scip-typescript=0.6.2
[OK  ] adapter.scip-python      scip-python=0.6.8
[OK  ] adapter.scip-rust        rust-analyzer=rust-analyzer 1.100.1 (20ddd0171 2026-11-25)
```

If an indexer is missing, `dv doctor` prints the exact install command for that tool.

## 3. Try the Offline Walkthrough (`examples/shop`)

You can test the full workflow without installing any SCIP indexer by cloning this repository and using the prebuilt `examples/shop/index.scip` fixture:

```sh
git clone https://github.com/mosaice/divergence.git
cd divergence/examples/shop
git init && git add . && git commit -m "init"

dv scan --index index.scip
dv report --work
```

You should see:

```console
dv scan: adapter=prebuilt docs=5 units=4 candidates=1 bundles=1 total=6ms (index=0ms dataset=0ms layers=3ms merge=0ms bundles=0ms)
Snapshot work
Commit 6bd349f36d
Candidates 1: unjudged 1

## unjudged (1)
  - [unjudged] fieldset:fields:Order#region.,Order#subtotal.;literals:num:0.13,str:CN  66e3d6b2744b15fd
      src/rules/cart.ts:3-7:cartTax
      src/rules/checkout.ts:3-7:checkoutTax
      src/rules/invoice.ts:3-7:invoiceTax
```

Record a human verdict using the candidate's stable 16-hex `key` (or `c001`), then freeze a snapshot:

```sh
dv verdict 66e3d6b2744b15fd --verdict fork --consistent no --note "US tax rate 0.08 vs 0.13"
dv report --work
dv snapshot
```

`dv report --work` now reports `action 1` and exits with code `1`.

## 4. Scan Your Own Repository

In any Git repository containing Rust, Python, TypeScript, or JavaScript:

```sh
dv scan
dv report --work
```

`adapter.name = "auto"` and `index.profile = "auto"` detect the languages present under your `index.include` / `index.exclude` rules and merge multiple sub-indexes automatically for polyglot repos.

## 5. Run Optional AI Judgement (`dv judge`)

`dv judge` sends only the closed evidence pack (never the whole repo) to any OpenAI-compatible `/chat/completions` endpoint.

=== "Local Ollama"

    ```sh
    dv judge \
      --endpoint http://localhost:11434/v1 \
      --model qwen2.5-coder:7b
    ```

=== "OpenAI / Cloud API"

    Export your API key via the environment variable referenced by `judge.api_key_env` (defaults to `OPENAI_API_KEY` — keys are never written to config files):

    ```sh
    export OPENAI_API_KEY="sk-..."
    dv judge \
      --endpoint https://api.openai.com/v1 \
      --model gpt-4o-mini
    ```

For large repositories or very large evidence packs, consider setting `judge.timeout_sec` to `600` in `divergence.json`.

## 6. Language Selection

`dv` supports English and Simplified Chinese CLI output:

```sh
dv --lang en --help    # English
dv --lang zh --help    # Simplified Chinese
export DV_LANG=en      # Persistent override
```

When neither `--lang` nor `DV_LANG` is set, `dv` auto-detects from `LC_ALL`, `LC_MESSAGES`, and `LANG`.
