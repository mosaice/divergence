# Changelog

All notable changes to `divergence` (`dv`) are documented in this file.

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
