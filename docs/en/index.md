# divergence

<p class="dv-hero-tagline">Find the same business rule written in several places — before the copies drift apart.</p>

`divergence` (`dv`) is a ready-to-run single-file CLI tool: it finds suspected duplicate business rules across files, packs each group into a one-page review doc, and tracks human or AI decisions across commits.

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

Single executable with no runtime dependencies and built-in syntax support for Python, JavaScript, TypeScript, TSX, and Rust.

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

Running `dv` against the built-in `examples/shop` sample:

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

## Real-World Open-Source Results

Tested directly on real open-source repositories (static code comparisons; whether any difference is intentional is for each project's maintainers to decide):

- **[oven-sh/bun](https://github.com/oven-sh/bun/tree/f4d77acea0cafb126149762d7b155707ac7d99ec) `@ f4d77acea` (Rust, 100k+ functions)**: Scans the full repo in ~4 s; 7 of the top 10 are true duplicates, 3 have already drifted (such as a missing `__proto__` guard and mismatched HTML tag lists), with 0 pure false positives.
- **[honojs/hono](https://github.com/honojs/hono/tree/v5.0.5) `@ v5.0.5` (TypeScript Web framework)**: Scans in 0.1 s; 7 of the top 10 are true duplicates, 2 have drifted (SSR vs browser `<title>`/`<script>` handling), with 0 pure false positives.
- **[facebook/react](https://github.com/facebook/react/tree/v19.3.1/compiler/packages/babel-plugin-react-compiler) `@ v19.3.1` (React Compiler, TypeScript)**: Scans in 0.2 s; top 10 surfaces 2 inconsistencies, including two passes disagreeing on how to recognize imported/aliased `useMemo`/`useCallback`.

See [Benchmarks & Limitations](benchmarks.md#bun-case-study) for the full table, concrete examples, and how to run on large Rust workspaces.

## How It Works

```mermaid
flowchart LR
    A["SCIP Index<br/>(Rust / Python / TS / JS / Custom)"] --> B["dv scan<br/>(Local scan)"]
    B --> C["One-Page Review Doc<br/>(.divergence/work/40-bundles/)"]
    C --> D["dv judge<br/>(Optional AI triage)"]
    C --> E["dv verdict<br/>(Human review ledger)"]
    D --> F["Summary Report / PR Comment"]
    E --> F
    F --> G["dv snapshot & dv diff"]
```

<div class="grid cards" markdown>

-   :material-rocket-launch:{ .lg .middle } **Quick Start**

    ---

    Install `dv`, run `dv doctor`, try the built-in `examples/shop` sample with no git setup, and pick your workflow.

    [:octicons-arrow-right-24: Get started](getting-started.md)

-   :material-robot-outline:{ .lg .middle } **Using with Coding Agents**

    ---

    2-command local loop (`dv scan` → `dv report`) with Claude Code, Cursor, Codex, or Antigravity — no API key needed.

    [:octicons-arrow-right-24: Agent guide & SKILL.md](guides/coding-agents.md)

-   :material-source-pull:{ .lg .middle } **PR Incremental Audit (CI)**

    ---

    Scan the full repo for cross-file duplicates, but only comment on code touched by the PR — with or without an AI judge.

    [:octicons-arrow-right-24: Set up GitHub Actions](guides/pr-audit.md)

-   :material-console:{ .lg .middle } **CLI Reference**

    ---

    All 12 subcommands, global `--lang en|zh`, `--flag=value` syntax, exit codes, and read-only guarantees.

    [:octicons-arrow-right-24: View CLI reference](reference/cli.md)

-   :material-chart-bar:{ .lg .middle } **Benchmarks & Limitations**

    ---

    Measured results on Bun, Hono, React Compiler, and what `dv` can and cannot catch.

    [:octicons-arrow-right-24: Read benchmarks](benchmarks.md)

</div>

!!! note "Positioning"
    `divergence` is a **candidate queue and human review ledger**, not a fully automated bug finder.
    Local scanning finds suspected cross-file duplicates; a human or AI reviews a single page of code excerpts; human verdicts (`dv verdict`) always take precedence.
