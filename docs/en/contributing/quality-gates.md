# Quality Gates & CI

Every change passes through the same tiered checks locally and in GitHub Actions.

## GitHub Actions Workflows

| Workflow | Trigger | Purpose |
|---|---|---|
| `ci.yml` | PRs & pushes to `main` | Runs Rust fmt/clippy/test unconditionally; runs `e2e-real-indexers` (L2 real 3-indexer suite via `scripts/e2e_acceptance.py`) whenever `rust/`, `spec/`, `fixtures/`, `scripts/install.sh`, `scripts/e2e_acceptance.py`, or `ci.yml` change; runs Python workbench jobs when workbench/docs/scripts change |
| `divergence-pr.yml` | PRs | Dogfoods the compiled Rust `dv` binary against this repository (`examples/self-check/polyglot.json`) |
| `release.yml` | Push to `main` (and manual `workflow_dispatch`) | Scheme A automated 5-platform release (`macOS ARM64/x86_64`, `Linux x86_64/ARM64`, `Windows x86_64`) + `SHA256SUMS`; smoke-tests extracted archive binaries and gates `publish` behind `e2e-release-artifact` (full L2 suite against the packaged release tarball) |
| `docs.yml` | Changes to `docs/**` or `mkdocs.yml` | Strict bilingual `mkdocs build --strict` and deploy to GitHub Pages |

## 3-Layer Acceptance Standard

1. **L1 — Offline Contract & Failure-Path Tests (`cargo test`)**: covers core invariants, fake-executable `run_tool` root-cause extraction & broken `--version` health checks, full-stream `check_scip` truncation detection, nested `tsconfig.json` discovery, non-git boundaries, and `judge` retries/redaction.
2. **L2 — Real 3-Indexer E2E Suite (`scripts/e2e_acceptance.py`)**: invokes real `rust-analyzer`, `scip-python`, and `scip-typescript` (no `--index` bypass) across 8 scenarios: standalone non-git Rust/Python/TS-nested, polyglot 3-language non-git, real failure paths (missing `tsconfig.json`, broken `Cargo.toml`, non-git `snapshot`/`--changed`), zero-config repo-root scan, full Git workflow (`doctor` → `scan` → `report` → `verdict` → `snapshot` → `diff` → `eval` → `bench`), and `scripts/install.sh` HTTP + tampered `SHA256SUMS` rejection.
3. **L3 — CI & Release Hard Gates**: `ci.yml` runs `e2e-real-indexers` on Rust/adapter PRs; `release.yml` requires `e2e-release-artifact` against the **packaged tarball binary** before `publish` can run.

## Local Hooks

Enable repository hooks once:

```sh
git config core.hooksPath .githooks
```

- `pre-commit`: runs architecture fitness, guardrail mutation self-tests, invariant traceability, and Rust `fmt`/`clippy` when `rust/` or `spec/` files are staged.
- `pre-push`: blocks direct pushes to `main` (tags `v*` are allowed).

## Risk-Tiered Gate (`scripts/gate.py`)

```sh
sh scripts/ci.sh                      # Auto-tiered (fast / full / deep)
python3 scripts/gate.py --force deep  # Run everything manually
```

| Tier | Trigger | Checks |
|---|---|---|
| `fast` | Docs-only changes | Python `compileall`, `test_architecture`, `test_guardrails`, `test_invariants` |
| `full` | Other non-high-risk changes | `fast` + full `workbench/tests` + CLI smoke |
| `deep` | `rust/`, `spec/`, `fixtures/`, `workbench/src/divergence/`, rules/workflows | `full` + `dv bench` smoke + `scripts/self_check.py` + `cargo fmt`/`clippy`/`test` |

## Self-Check (`scripts/self_check.py`)

Scans this repository against `examples/self-check/baseline.json`. New candidates outside the baseline must either be fixed or explicitly justified and updated with `--update-baseline`.

## Rust Checks

```sh
cargo fmt --manifest-path rust/Cargo.toml --check
cargo clippy --manifest-path rust/Cargo.toml --all-targets --locked -- -D warnings
cargo test --manifest-path rust/Cargo.toml --locked
```
