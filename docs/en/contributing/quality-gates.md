# Quality Gates & CI

Every change passes through the same tiered checks locally and in GitHub Actions.

## GitHub Actions Workflows

| Workflow | Trigger | Purpose |
|---|---|---|
| `ci.yml` | PRs & pushes to `main` | Runs Rust fmt/clippy/test/release build unconditionally; runs Python workbench jobs when `workbench/`, `spec/`, `fixtures/`, `scripts/`, docs, or CI files change |
| `divergence-pr.yml` | PRs | Dogfoods the compiled Rust `dv` binary against this repository (`examples/self-check/polyglot.json`) |
| `release.yml` | Push to `main` (and manual `workflow_dispatch`) | Scheme A automated 5-platform release (`macOS ARM64/x86_64`, `Linux x86_64/ARM64`, `Windows x86_64`) + `SHA256SUMS` whenever `rust/Cargo.toml` matches `CHANGELOG.md` and tag `vX.Y.Z` does not exist yet |
| `docs.yml` | Changes to `docs/**` or `mkdocs.yml` | Strict bilingual `mkdocs build --strict` and deploy to GitHub Pages |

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
