# divergence

<p class="dv-hero-tagline">Find the same business rule written in several places — before the copies drift apart.</p>

`divergence` (`dv`) is a statically compiled **Rust single binary** that combines native binary [SCIP](https://github.com/sourcegraph/scip) indexing with built-in `tree-sitter` grammars to surface cross-file rule duplicates, package each candidate into a self-contained evidence pack, and track human or AI verdicts across commits.

## The Problem

Business rules rarely stay in one place for long. They get copied, renamed, and partially rewritten — often with AI assistance. Every copy passes linting, type checking, and single-file review because nothing inside one file tells you another copy exists.

In [`examples/shop`](https://github.com/mosaice/divergence/tree/main/examples/shop), the same tax calculation lives in three files:

```ts
// src/rules/cart.ts                           // src/rules/checkout.ts
return Math.round(base * (region === "CN"     return Math.round(base * (region === "CN"
  ? 0.13 : 0.08));                              ? 0.13 : 0.13));   // ← US rate drifted
```

For `subtotal=100, region=US`, `cartTax` and `invoiceTax` return **8**, while `checkoutTax` returns **13**.

## Install

Zero runtime dependencies. Built-in `tree-sitter` grammars for Python, JavaScript, TypeScript, TSX, and Rust.

=== "macOS / Linux"

    ```sh
    curl -fsSL https://raw.githubusercontent.com/mosaice/divergence/main/scripts/install.sh | sh
    dv --version
    ```

=== "Windows"

    Download the `x86_64-pc-windows-msvc` `.zip` archive and `SHA256SUMS` from
    [GitHub Releases](https://github.com/mosaice/divergence/releases/latest), extract `dv.exe`,
    and add its directory to your `PATH`.

=== "From Source"

    Requires Rust 1.80+ and a C compiler for bundled `tree-sitter` grammars:

    ```sh
    cargo build --release --manifest-path rust/Cargo.toml --locked
    ./rust/target/release/dv --version
    ```

## Real Output Preview

Running `dv` against the offline `examples/shop` fixture:

```console
$ dv --lang en scan --index index.scip
dv scan: adapter=prebuilt docs=5 units=4 candidates=1 bundles=1 total=6ms (index=0ms dataset=0ms layers=3ms merge=0ms bundles=0ms)

$ dv --lang en report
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

After recording a human verdict with `dv verdict 66e3d6b2744b15fd --verdict fork --consistent no`:

```console
$ dv --lang en report
Snapshot work
Candidates 1: action 1

## action (1)
  - [action] fieldset:fields:Order#region.,Order#subtotal.;literals:num:0.13,str:CN  [numeric_diff(0.08) · ast_skel=1.00]  66e3d6b2744b15fd
      src/rules/cart.ts:3-7:cartTax
      src/rules/checkout.ts:3-7:checkoutTax
      src/rules/invoice.ts:3-7:invoiceTax
```

## Multi-Repo `v8` Blind Benchmarks

Evaluated `v8` with a 3-family isolated blind panel across **3 real open-source repositories** (static differences observed, not vulnerability claims):

- **`oven-sh/bun @ f4d77acea` (Rust, 412 MB `.scip` / 109,223 units)**: Full `src/` scan in **3.97 s** (**570.1 MB** peak RSS, **5.6× faster merge** at `21 ms`); Top-10 **7/10 real duplicates**, **3/10 consensus divergences**, **0 pure FP** (`nDCG@10` **`0.4914 → 0.5573`**).
- **`honojs/hono @ v5.0.5` (TypeScript, 591 units)**: **0.11 s**; Top-10 **7/10 real duplicates** (**2/10** divergences, **0** pure FP), `nDCG@25` **`0.5545 → 0.6465` (+0.0920)**.
- **`facebook/react @ v19.3.1` (`babel-plugin-react-compiler`, 1,049 units)**: **0.22 s**; Top-10 **2/10 consensus divergences**, surfacing `isManualMemoization` vs `DropManualMemoization` on imported/aliased hooks.

See [Benchmarks & Limitations](benchmarks.md#bun-case-study) for full tables, source-verified cases, and the large-workspace recipe.

## How It Works

```mermaid
flowchart LR
    A["SCIP Index<br/>(Rust / Python / TS / JS / Custom)"] --> B["dv scan<br/>(Deterministic layers + AST)"]
    B --> C["Evidence Packs<br/>(.divergence/work/40-bundles/)"]
    C --> D["dv judge<br/>(Optional LLM slot)"]
    C --> E["dv verdict<br/>(Human review ledger)"]
    D --> F["5-State Report / pr-md"]
    E --> F
    F --> G["dv snapshot & dv diff"]
```

<div class="grid cards" markdown>

-   :material-rocket-launch:{ .lg .middle } **Quick Start**

    ---

    Install `dv`, run `dv doctor`, try the offline `examples/shop` fixture with no git setup, and pick your workflow.

    [:octicons-arrow-right-24: Get started](getting-started.md)

-   :material-robot-outline:{ .lg .middle } **Using with Coding Agents**

    ---

    2-command local loop (`dv scan` → `dv report`) with Claude Code, Cursor, Codex, or Antigravity — zero API key required.

    [:octicons-arrow-right-24: Agent guide & SKILL.md](guides/coding-agents.md)

-   :material-source-pull:{ .lg .middle } **PR Incremental Audit (CI)**

    ---

    Keep full-repo visibility while posting compact PR comments — with or without an LLM judge.

    [:octicons-arrow-right-24: Set up GitHub Actions](guides/pr-audit.md)

-   :material-console:{ .lg .middle } **CLI Reference**

    ---

    All 12 subcommands, global `--lang en|zh`, `--flag=value` syntax, exit codes, and read-only guarantees.

    [:octicons-arrow-right-24: View CLI reference](reference/cli.md)

-   :material-chart-bar:{ .lg .middle } **Benchmarks & Limitations**

    ---

    Multi-repo `v8` blind benchmarks (`bun` / `hono` / `react-compiler`) plus the 6-repo precision baseline.

    [:octicons-arrow-right-24: Read benchmarks](benchmarks.md)

</div>

!!! note "Positioning"
    `divergence` is a **candidate queue and human review ledger**, not a fully automated bug finder.
    Deterministic algorithms find plausible cross-file duplicates; a model or human reviews a single closed evidence pack; human verdicts (`dv verdict`) always take precedence.
