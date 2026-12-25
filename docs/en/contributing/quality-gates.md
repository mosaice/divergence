# Quality Gates & CI

`divergence` enforces **Rust-First** checks locally and in GitHub Actions.

## GitHub Actions Workflows

| Workflow | Trigger | Purpose |
|---|---|---|
| `ci.yml` | PRs & pushes to `main` (no duplicate branch pushes) | Runs `rust` (`fmt`/`clippy`/`test`) unconditionally; runs `e2e-real-indexers` (L2 8-scenario real 3-indexer suite + Rust `self_check.py`) on `rust/`, `spec/`, `fixtures/`, `scripts/install.sh`, `scripts/e2e_acceptance.py`, `scripts/self_check.py`, `examples/self-check/`, or `ci.yml`; runs `parity` (L2 10/10 cross-language differential parity with `DV_REQUIRE_AST=1`) on `rust/`, `workbench/src/divergence/`, `workbench/pyproject.toml`, `spec/`, `fixtures/`, `examples/shop/`, `examples/edge/`, `scripts/parity_check.py`, or `ci.yml`; runs a single lightweight Python 3.12 `workbench` job (installs `[ast]` deps from `workbench/pyproject.toml`, sets `DV_REQUIRE_AST=1`, runs unit tests + `ruff` + `basedpyright`) only when `workbench/`, `spec/`, `fixtures/`, `scripts/`, `examples/self-check/`, `.githooks/`, `ci.yml`, `AGENTS.md`, `README*`, or `docs/` change |
| `divergence-pr.yml` | PRs | Dogfoods the compiled Rust `dv` binary against this repository (`examples/self-check/polyglot.json`) |
| `release.yml` | Push to `main` (and manual `workflow_dispatch`) | Scheme A automated 5-platform release (`macOS ARM64/x86_64`, `Linux x86_64/ARM64`, `Windows x86_64`) + `SHA256SUMS`; smoke-tests extracted archive binaries and gates `publish` behind `e2e-release-artifact` (full L2 suite against the packaged release tarball) |
| `docs.yml` | Changes to `docs/**` or `mkdocs.yml` | Strict bilingual `mkdocs build --strict` and deploy to GitHub Pages |
| `mutation.yml` | Manual `workflow_dispatch` | On-demand `cargo-mutants` mutation testing against the diff or high-risk modules to catch weak tests |

> The `changes` job in `ci.yml` strictly enforces `scripts/gate.py --check-capability-tests` (`INV-11`) on every PR: modifying public capability code (including `rust/src/algo/`, `rust/src/ast_engine.rs`, `rust/src/langs.rs`, `rust/src/dataset.rs`, `workbench/src/divergence/algorithms/`, `workbench/src/divergence/langs.py`, `spec/ast_ir.json`, and `spec/languages.json`) without also updating test files fails CI with no bypass flag.
>
> `INV-12` enforces `DV_REQUIRE_AST=1` in CI: `workbench` and `parity` must never silently skip AST tests due to missing `tree-sitter` backends.

## 3-Layer Acceptance Standard

1. **L1 — Offline Contract & Failure-Path Tests (`cargo test`)**: covers core invariants, fake-executable `run_tool` root-cause extraction & broken `--version` health checks, full-stream `check_scip` truncation detection, nested `tsconfig.json` discovery, non-git boundaries, and `judge` retries/redaction.
2. **L2 — Real 3-Indexer E2E Suite (`scripts/e2e_acceptance.py`)**: invokes real `rust-analyzer`, `scip-python`, and `scip-typescript` (no `--index` bypass) across 8 scenarios: standalone non-git Rust/Python/TS-nested, polyglot 3-language non-git, real failure paths (missing `tsconfig.json`, broken `Cargo.toml`, non-git `snapshot`/`--changed`), zero-config repo-root scan, full Git workflow (`doctor` → `scan` → `report` → `verdict` → `snapshot` → `diff` → `eval` → `bench`), and `scripts/install.sh` HTTP + tampered `SHA256SUMS` rejection.
3. **L3 — CI & Release Hard Gates**: `ci.yml` runs `e2e-real-indexers` + Rust `self_check.py` on Rust/adapter PRs; `release.yml` requires `e2e-release-artifact` against the **packaged tarball binary** before `publish` can run.

## Local Hooks

Enable repository hooks once:

```sh
git config core.hooksPath .githooks
```

- `pre-commit`: Rust-First — when `rust/` or `spec/` are staged, runs `cargo fmt --check`, `cargo clippy --all-targets --locked -- -D warnings`, and `cargo test --test architecture --locked` first. Runs `py_compile` on staged `.py` files, and runs Python `workbench` guardrail tests only when `workbench/`, `spec/`, `scripts/`, `docs/`, `AGENTS.md`, `README*`, `.githooks/`, or `.github/` are staged.
- `pre-push`: blocks direct pushes to `main` (tags `v*` are allowed).

## Risk-Tiered Gate (`scripts/gate.py`)

```sh
sh scripts/ci.sh                      # Auto-tiered (fast / full / deep), Rust-First
python3 scripts/gate.py --force deep  # Run everything manually
```

| Tier | Trigger | Checks |
|---|---|---|
| `fast` | Docs-only changes | Probes all 4 `tree-sitter` backends (emits explicit `unverified (missing tree-sitter)` warning when unset; fails when `DV_REQUIRE_AST=1`) + Rust `fmt`/`clippy` (when cargo enabled) + Python `compileall`, `test_architecture`, `test_guardrails`, `test_invariants` |
| `full` | Other non-high-risk changes | `fast` + `cargo test` + full `workbench/tests` + CLI smoke |
| `deep` | `rust/`, `spec/`, `fixtures/`, `workbench/src/divergence/`, `scripts/parity_check.py`, rules/workflows | Hard-requires all 4 `tree-sitter` backends + `full` (`DV_REQUIRE_AST=1`) + `scripts/parity_check.py` (when cargo enabled) + Rust `scripts/self_check.py` + `bench` smoke |

## Repository Self-Check (`scripts/self_check.py`)

`scripts/self_check.py` is stdlib-only and invokes the compiled Rust `dv` binary against `examples/self-check/polyglot.json` (`rust/src/` + `scripts/`), comparing against `examples/self-check/baseline.json` using an isolated `--out` temp directory.

- Existing candidates or overlapping shifts (`≥ 0.5`): pass.
- New candidates outside the baseline: exit `1` so you review whether it is a real divergence or update the baseline with `--update-baseline`.
- Missing `dv` binary or indexer: exit `3` (or skip with exit `0` when `--allow-missing` is passed).
