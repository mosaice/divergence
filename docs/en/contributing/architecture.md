# Architecture

`divergence` follows a **Rust-First** delivery architecture. The compiled Rust single binary `dv` is the sole product deliverable; the Python workbench in `workbench/` exists strictly for rapid algorithm prototyping and guardrail verification.

## Repository Layout

```text
rust/                  Primary Rust single binary deliverable (dv)
  src/                 L0 kernel, engine, adapters, stages, CLI
  tests/               Integration & architecture invariant tests
spec/                  Cross-language specs (compiled into Rust via include_str!)
  protocol.json        Protocol versions, enums, five states, exit codes
  languages.json       Lexical & comment rules per language
  ast_ir.json          Canonical cross-language AST IR mappings
  judge-prompt.md      Frozen LLM system prompt
fixtures/              Offline binary .scip test fixtures
examples/              Public demos (shop, edge, self-check)
workbench/             Secondary Python algorithm workbench
  src/divergence/
  tests/
  pyproject.toml
docs/                  Bilingual MkDocs site (docs/en/ and docs/zh/)
scripts/               CI, gate, self-check, and install.sh
```

## Rust Crate Layering (`rust/src/`)

- **L0 Kernel**: `protocol`, `langs`, `scipdesc`, `model`, `pathutil`, `config`, `layout`, `indexfile`, `i18n`
- **Engine & Adapters**: `dataset`, `ast_engine`, `algo/{samename,fieldset,ast_shape,overlap}`, `profiles`, `typedecl`, `bundle`, `adapters/*`, `scan`
- **Stages, Tools & CLI**: `settings`, `judge`, `store`, `diff`, `render`, `doctor`, `eval`, `bench`, `cli/{mod,help,scan,judge,ledger,report,tools}`, `main`

## Enforced Guardrails

### Rust (`rust/Cargo.toml`, `rust/src/lib.rs`, `rust/tests/architecture.rs`)

- `unsafe_code = "forbid"`
- Library-level `#![deny(clippy::unwrap_used, clippy::expect_used, clippy::print_stdout, clippy::print_stderr)]`
- `rustfmt.toml` (`max_width = 100`) and `clippy.toml` (`too-many-lines = 120`, `cognitive-complexity = 30`, `too-many-arguments = 7`)
- `rust/tests/architecture.rs` enforces:
  1. Zero reverse dependency on `workbench/`
  2. Network (`ureq`) calls allowed only in `judge/provider.rs`
  3. `.divergence` literal allowed only in `layout.rs`
  4. Printing and process exit allowed only in `cli/`

### Python Workbench (`workbench/tests/test_architecture.py`)

- Strict L0 → L1 → L2 → L3 layering
- Isolated `algorithms/*` (no filesystem, config, logging, or `params.get(key, default)`)
- Single source of truth for `protocol.py`, `config.DEFAULTS`, and owner `PARAMS`
- Mutation-tested in `workbench/tests/test_guardrails.py`

## Core Invariants (`INV-1` – `INV-10`)

The authoritative invariant list lives in [`AGENTS.md`](https://github.com/mosaice/divergence/blob/main/AGENTS.md) and is verified by `workbench/tests/test_invariants.py`:

- **INV-1**: `state_of(ai, human)`; human verdicts always win.
- **INV-2**: Bundles are named `<key>.md` with no `cid`; judgments live in `50-judge/<key>.json`.
- **INV-3**: Human verdicts key by stable `key`; mismatched `bundle_sha` marks AI judgment `stale`.
- **INV-4**: Snapshots bind to `HEAD` (`--force` to override) and record `versions`/`algorithms`/`fingerprint`.
- **INV-5**: Protocol constants live only in `spec/protocol.json` / `protocol`.
- **INV-6**: Exit codes `0 / 1 / 2 / 3 / 4`.
- **INV-7**: Read-only commands never create `.divergence/` or write files.
- **INV-8**: Algorithm errors/contract violations surface as exit code `2` with algorithm label.
- **INV-9**: Secrets are read only from environment variables.
- **INV-10**: Unrun verifications must be explicitly marked `unverified`.
