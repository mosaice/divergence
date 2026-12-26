# Quick Start

Go from zero to finding cross-file rule duplicates in under two minutes — **no Git repository, no `divergence.json`, and no API key required for local scans**.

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

## 2. Try the Built-In Offline Sample (`examples/shop`)

No SCIP indexer or `git init` needed. Run directly on the prebuilt `examples/shop/index.scip`:

```sh
git clone https://github.com/mosaice/divergence.git
cd divergence/examples/shop

dv scan --index index.scip
dv report
```

You should see:

```console
dv scan: adapter=prebuilt docs=5 units=4 candidates=1 bundles=1 total=6ms (index=0ms dataset=0ms layers=3ms merge=0ms bundles=0ms)
Snapshot work
Candidates 1: unjudged 1

## unjudged (1)
  - [unjudged] fieldset:fields:Order#region.,Order#subtotal.;literals:num:0.13,str:CN  [numeric_diff(0.08) · ast_skel=1.00]  66e3d6b2744b15fd
      src/rules/cart.ts:3-7:cartTax
      src/rules/checkout.ts:3-7:checkoutTax
      src/rules/invoice.ts:3-7:invoiceTax

Evidence packs: .divergence/work/40-bundles/<key>.md
Review rubric (for humans or Coding Agents): .divergence/work/REVIEW.md
```

Open `.divergence/work/40-bundles/66e3d6b2744b15fd.md` (or hand it to your Coding Agent along with `.divergence/work/REVIEW.md`) — you will immediately spot `cartTax`/`invoiceTax` using `0.08` vs `checkoutTax` using `0.13`.

## 3. Scan Your Own Project

Install only the SCIP indexers for your languages:

```sh
rustup component add rust-analyzer            # Rust
pnpm add -g @sourcegraph/scip-python          # Python
pnpm add -g @sourcegraph/scip-typescript      # TypeScript / JavaScript
```

Check your environment with `dv doctor` (missing `git` or non-git directories are `WARN` only — they only affect `dv snapshot` and `--changed`):

```sh
dv doctor
dv scan
dv report
```

By default, `index.include` is `[]` (all non-excluded source files are scanned) and common test, build, and vendor directories are excluded automatically.

!!! tip "Add `.divergence/` to `.gitignore`"
    `dv scan` creates `.divergence/work/` (including the binary `index.scip`) inside your project directory. Add `.divergence/` to `.gitignore` so local scans never dirty `git status`.

## 4. Choose How to Review

- **Local with a Coding Agent (recommended)**: Point Claude Code, Cursor, Codex, or Antigravity at `.divergence/work/REVIEW.md` and `40-bundles/<key>.md`. See [Using with Coding Agents](guides/coding-agents.md).
- **Unattended CI / API judging** (`/chat/completions` is appended automatically to `--endpoint`):

=== "Local Ollama"

    No `OPENAI_API_KEY` is required for local Ollama:

    ```sh
    dv judge \
      --endpoint http://localhost:11434/v1 \
      --model qwen2.5-coder:7b
    ```

=== "OpenAI / Cloud API"

    ```sh
    export OPENAI_API_KEY="sk-..."
    dv judge \
      --endpoint https://api.openai.com/v1 \
      --model gpt-4o-mini
    ```

- **Optional long-term ledger**: Mute confirmed false positives with `dv verdict <key> --verdict unrelated`, or save commit snapshots with `dv snapshot` + `dv diff`. See [Review Ledger & Snapshots](guides/workflow.md).

## 5. Language Selection

```sh
dv --lang en --help    # English
dv --lang zh --help    # Simplified Chinese
export DV_LANG=en      # Persistent override
```
