# Changelog

All notable changes to `divergence` (`dv`) are documented in this file.

## [v0.4.3] — 2026-12-26

`v8` algorithm optimization (`fieldset@8`, `overlap@8`, `ast_engine`), Rust/Python parity ratchet (`INV-12`), multi-repo blind benchmarks, and adapter/CI hardening.

### Added

- **Rust & Python `v7` parity baseline & `INV-12` ratchet (`#52`)**: aligned Rust (`rust/`) and Python workbench (`workbench/`) algorithms, added shared L1 golden vectors (`fixtures/ast_cases.json`), L2 offline differential parity harness (`scripts/parity_check.py`), and `INV-12` + `DV_REQUIRE_AST=1` CI enforcement.
- **Capability-to-test gate, property tests & mutation workflow (`#51`)**: enforced the `INV-11` capability-to-test gate in CI, refreshed `AGENTS.md`, and added property tests and a mutation-testing workflow.
- **Real-world & multi-repo benchmark documentation (`#48`, `#49`, `#53`)**: added the `oven-sh/bun` million-line Rust case study and large-workspace recipe (`#48`, `#49`), upgraded in `#53` with 3-family isolated blind multi-repo benchmark docs (`oven-sh/bun` Rust, `honojs/hono` TS, `facebook/react` `babel-plugin-react-compiler` TS; `N=172`, `12/12` anchor calibration, `κ_lin=0.8142`), plus synced `examples/self-check/{baseline.json,feedback.jsonl}`.

### Changed

- **`v8` algorithm optimization (`#53`)**:
  - **`fieldset@8` (`fieldset@8:rev1`)**: added Pass-2 `.scip` direct call-edge extraction (`h1a_strict`: strict XOR unidirectional `direct_call` `-0.14` penalty and `effective_num_diff` suppression), soft single-literal-only penalty (`h2a_soft2`: `-0.14` and `effective_num_diff` suppression unless multi-layer or strong AST consensus), destructuring field-name `read_keys` (`h1b` for Rust `struct_pattern` and TS/JS `object_pattern`), and decision-scoped Rust byte strings and `match_arm` guard/pattern literals (`h1c_guard`).
  - **`overlap@8` (`overlap@8:rev1`)**: switched member overlap clustering to inverted-index postings (`h3_perf`), cutting `oven-sh/bun` full-repo merge time **5.6×** (`118 ms → 21 ms`).
  - **`ast_shape@1` (`ast_shape@1:rev3`)**: synced AST engine updates across Rust and Python workbench.

### Fixed

- **Quality gates & runtime hardening (`#50`)**: hardened adapter process pipes, OpenAI provider redirects, store and `dv doctor` invariants, and CI/E2E gates.

## [v0.4.2] — 2026-12-25

Core contract hardening, behavioral test matrix, Rust-First CI streamlining, plain-language docs, and self-dogfood review ledger.

### Fixed

- **PR audit muting (`render.rs`, `divergence-pr.yml`, `pr-audit` guides)**: exclude confirmed `not-fork` (`非分叉`) groups from active output so partial muting preserves `scan-only` mode (with a muted count note); emit a concise all-muted message when every matched group is muted; add `continue-on-error: true` to optional `dv judge` and delete stale sticky comments when `matched == 0`.
- **Corrupt ledger/bundle protection & mutually exclusive flags (`cli/report.rs`, `cli/ledger.rs`)**: reject `--work` combined with `--snapshot` (exit `2`); propagate corrupt `feedback.jsonl` and `bundles.json` errors before mutating ledger or derived state files.
- **Judge scoping & human-verdict skipping (`judge/run.rs`)**: match `--only` hex keys case-insensitively, skip human-resolved `fork` verdicts (`yes`/`no`) in addition to `shared-shape`/`unrelated`, and scope exit code `1` by `selected_keys` so cached `action` findings keep returning `1`.
- **Verdict freshness consistency (`store.rs`, `judge/run.rs`, `bench.rs`)**: unify `(key, bundle_sha, prompt_sha, versions.judge)` validation into `store::is_verdict_fresh` so old-version verdict JSONs are treated as stale everywhere (caught by dogfooding `dv` on itself).
- **Duplicate `round4` normalization (`bench.rs`)**: remove duplicate `bench::round4` and reuse `crate::algo::round4` so `-0.0` normalizes consistently to `+0.0`.
- **Adapters & config validation (`prebuilt.rs`, `scip_rust.rs`, `adapters/mod.rs`, `doctor.rs`, `settings.rs`)**: resolve relative `adapter.path` against `--repo`, distinguish root `[workspace]` from standalone crates so nested standalone crates are discovered, replace brittle message matching in `doctor` with typed `AdapterError::no_supported_files`, and reject empty `layers: []`.

### Added

- **Contract & fault-injection matrix (`rust/tests/contract_matrix.rs`)**: 5 test groups covering `render_pr_md_lang` state×lang matrix, local mock OpenAI `dv judge` cache/scope/human-skip behavior, cross-CWD `--repo` isolation, corrupt input/flag fault injection, and Cargo root discovery.
- **Expanded L2 E2E acceptance (`scripts/e2e_acceptance.py`)**: upgraded S7 with partial/all mute `pr-md` chaining and corrupt `feedback.jsonl` exit-`2` verification; added S9 bare-environment `dv doctor` (empty repo exit `0` WARN, Rust repo without indexer exit `3` FAIL).
- **Capability → test mapping & dogfood ledger**: added the 7-row capability-to-test matrix and `INV-11` to `AGENTS.md` (mirrored in `.github/pull_request_template.md`), wired `ledger.feedback_path` in `examples/self-check/polyglot.json`, and checked in 84 reviewed verdicts in `examples/self-check/feedback.jsonl`.

### Changed

- **Rust-First CI & tooling**: slimmed `ci.yml` to Rust-first checks with on-demand `workbench`, rewrote `scripts/self_check.py` to stdlib-only invoking Rust `dv` against `examples/self-check/polyglot.json`, and aligned `gate.py`, `.githooks/pre-commit`, and rules docs.
- **User-friendly bilingual docs**: rewrote `docs/{en,zh}/benchmarks.md` and `docs/{en,zh}/contributing/algorithms.md` to lead with plain-language expectations, examples, and opt-in `ast_shape` guidance while folding statistical methodology, ranking formulas, and default parameter tables into `<details markdown="1">`; linked `R-A / R-B / R-C` from `guides/coding-agents.md`.

## [v0.4.1] — 2026-12-24

Adapter hardening, non-git reliability, and 3-layer real-indexer E2E acceptance gates.

### Added

- **3-layer anti-fake-pass acceptance standard**:
  - **L1 (`cargo test`)**: fake-executable `run_tool` root-cause extraction & broken `--version` health-check tests, full-stream `.scip` truncation test, nested `tsconfig.json`/missing-config tests, anchored `^/fixtures/` test, non-git boundary test, and `judge` localhost no-key + HTTP 429 retry test.
  - **L2 (`scripts/e2e_acceptance.py`)**: 8-scenario real 3-indexer E2E suite (no `--index` bypass) covering standalone non-git Rust/Python/TS-nested, polyglot 3-language non-git, real failure paths, zero-config repo-root scan, full Git CLI workflow (`doctor` → `scan` → `report` → `verdict` → `snapshot` → `diff` → `eval` → `bench`), and local HTTP `install.sh` + tampered `SHA256SUMS` rejection.
  - **L3 (CI & release hard gates)**: added `e2e-real-indexers` job to `ci.yml` (triggered on Rust/adapter PRs too), switched `release.yml` native smoke tests to extracted archive binaries, and added `e2e-release-artifact` as a required gate before `publish`.

### Fixed

- **`scip-python` non-git crash**: always pass `--project-version=0.0.0` (synced across Rust and Python workbench) so non-git directories no longer fail with `TypeError`.
- **`scip-typescript` nested discovery & explicit skip diagnostics**: discover nested `tsconfig.json`/`jsconfig.json` roots, pass `--no-progress-bar` + `[projects...]`, fail loudly on bare TS/JS repos without project config, and emit explicit `ScanSummary.warnings` in mixed repos (same for stray `.rs` without `Cargo.toml`).
- **`run_tool` root-cause extraction**: preserve `Error:`/`Caused by:` lines before `Stack backtrace:`, fall back to stdout tail, and include `cwd` (no more swallowed `8: __pthread_exit`).
- **`dv doctor` / `dv adapters` real `--version` health check**: mark crashing or empty-output binaries as `available: false` instead of `[OK] ...=?`.
- **Full-stream `check_scip` validation**: exhaust the entire Protobuf document stream so truncation after document #1 is rejected.
- **Anchored root `^/fixtures/` default exclude**: synced across Rust and Python workbench so root fixtures do not break zero-config `dv scan` while nested user `src/**/fixtures/*` remain kept.
- **`scripts/install.sh` & non-git errors**: removed `|| true` on post-install `--version` check; replaced raw git `--format=%H` dumps on non-git repos with clear actionable guidance.

## [v0.4.0] — 2026-12-24

Repository architecture, CLI polish, and bilingual product documentation release.

### Added

- **Bilingual CLI (`--lang en|zh`, `DV_LANG`, locale auto-detect)**: English and Simplified Chinese output across `--help`, all 12 subcommands' outputs, `dv doctor`, and `dv report`.
- **Bilingual product documentation site**: rebuilt with `mkdocs-material` + `mkdocs-static-i18n` (`/` in English, `/zh/` in Simplified Chinese) featuring real terminal outputs, complete CLI & `divergence.json` references, copy-paste GitHub Actions PR Audit guide, Troubleshooting, and honest Benchmarks & Limitations.
- **Strict config validation**: `#[serde(deny_unknown_fields)]` across all `divergence.json` structs fails fast on typos (exit code `2`).
- **Rust architecture guardrails**: added `rust/tests/architecture.rs` enforcing zero reverse dependency on `workbench/`, network isolation, `.divergence` path isolation, and CLI-only stdout/exit; upgraded crate lints to `#![deny(clippy::unwrap_used, clippy::expect_used, clippy::print_stdout, clippy::print_stderr)]`.
- **Agent-ready review rubric**: `dv scan` now emits `.divergence/work/REVIEW.md` derived from the compiled-in `spec/judge-prompt.md` (`dv judge` keeps reading the frozen compiled-in prompt), `dv report` appends a 2-line signpost in `text`/`md` work mode when unjudged candidates exist (never in `json`), while `pr-md` scan-only mode appends a collapsible human/Coding Agent review handoff pointing to artifact `REVIEW.md` and `40-bundles/<key>.md`, and added reusable `skills/divergence/SKILL.md` + bilingual Coding Agent guides.

### Changed

- **Unified report ranking & signal badges**: `dv report` (`text`, `md`, and `pr-md`) now shares the same risk-priority ordering (`numeric_diff` first, `producer_consumer` demoted) and displays deterministic signal badges (`[numeric_diff(...) · ast_skel=...]`).
- **Zero-config scan defaults**: changed default `index.include` to `[]` (synced across Rust & Python workbench) and expanded default `index.exclude` (`/build/`, `/__pycache__/`, `/.venv/`, `/venv/`, `/vendor/`, `/site/`, `test_*.py`, `*_test.(py|go|rs)`); `dv scan` now emits a warning when indexed docs yield `0` kept units.
- **Zero-ceremony CLI UX**: bare `dv report` now defaults to the latest `work/` scan even after a snapshot exists (use `--snapshot <name>` for archives); `dv --help` is grouped into 3 tiers (Core / Optional Ledger / Diagnostics & Maintenance); `dv config show` displays the loaded config path, `index.exclude`, and full effective settings.
- **Rust-First repository layout**: promoted `spec/` and `fixtures/` to repo root, isolated the Python algorithm workbench under `workbench/`, and pruned ~17k lines of legacy experiment dumps and obsolete workflows.
- **Semantic implementation revisions**: replaced raw `.rs` byte hashing with explicit `*_IMPL_REV` constants in `rust/src/settings.rs` so formatting edits no longer break snapshot comparability.
- **Release & CI decoupling**: `rust/Cargo.toml` is now the sole authoritative version source; `ci.yml` runs Rust unconditionally and Python workbench jobs only when relevant paths change.

### Fixed

- `dv doctor` now downgrades missing or failing `git` to `WARN` instead of exit `3` (git is only needed for `snapshot` and `--changed`).

- Windows `PATHEXT` executable probing and case-insensitive `PATH` deduplication.
- `--flag=value` parsing across subcommands, `dv diff` flag ordering (flags before or after positionals), `dv layers` unknown flag rejection, `--quiet`/`-q` wiring in `scan`/`judge`, exit code `4` for `dv judge` failures, and uppercase hex key normalization in `dv verdict`.

## [v0.3.0] — 2026-12-24

First Rust-First single-binary release.

### Added

- **Rust single binary (`dv`)**: statically compiled `tree-sitter` grammars (Python / JS / TS / TSX / Rust), native streaming binary `.scip` Protobuf decoder (no `scip.json` or external Go `scip` CLI), and built-in `auto` polyglot index adapters (`rust-analyzer scip`, `scip-python`, `scip-typescript`, `prebuilt`).
- **Complete Rust CLI**: `scan`, `judge` (`ureq` + `rustls` OpenAI-compatible client), `verdict`, `snapshot`, `diff`, `report` (including `pr-md`), `config show`, `layers`, `adapters`, `doctor` (with indexer install hints), `eval`, and `bench`. Every subcommand supports `--help`.
- **Multi-platform distribution**: automated GitHub Releases across 5 platforms (macOS ARM64/x86_64, Linux x86_64/ARM64, Windows x86_64) with `SHA256SUMS` and POSIX `scripts/install.sh`.
- **Online docs site**: deployed via GitHub Pages at <https://mosaice.github.io/divergence/>.
- **CI dogfood**: PR incremental audit (`.github/workflows/divergence-pr.yml`) upgraded to the compiled Rust `dv` binary scanning both Python and Rust code.

## [v0.1.0–v0.2.x] — Python Prototype Archive

Early iterations were implemented in Python (now preserved in `workbench/` for algorithm experiments). Full history remains available in git log:

- **Algorithms & protocols**: evolved through `fieldset@1` → `fieldset@7` (literal extraction, Rust lexing, SCIP `is_implementation`, candidate-level AST gate), `overlap@1` → `overlap@7` (complete-link cross-layer merge, producer-consumer demotion), opt-in `ast_shape@1` & `name_sim@2`, `bundle@3` (self-contained evidence packs), `judge@2` (`prompt_sha` + R-A/R-B/R-C arbitration rules), and `snapshot@3`.
- **Empirical evaluation**: 6-repo top-10 independent double-annotation established `precision@10 = 13/60` (21.67%, κ = 0.7453), framing `divergence` honestly as a candidate queue + human review ledger.
- **Guardrails & CI**: established layering fitness tests, mutation guardrail self-tests, invariant traceability (`INV-1`–`INV-10`), and risk-tiered `scripts/gate.py`.
