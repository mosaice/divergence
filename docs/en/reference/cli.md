# CLI Reference

Every command supports `--help` / `-h` and accepts `--flag=value` syntax.

## Global Options

| Flag | Env var | Description |
|---|---|---|
| `--lang <en\|zh>` | `DV_LANG` | Override output language (auto-detected from `LC_ALL` / `LC_MESSAGES` / `LANG` when unset) |
| `--version` | — | Print version and exit |
| `--help` | — | Print command help and exit |

## Exit Codes

| Code | Name | Meaning |
|---|---|---|
| `0` | `OK` | Success, no `action` items requiring attention |
| `1` | `FINDINGS` | Success, at least one candidate is in `action` state (`report`, `diff`, and `judge` only — `scan` does not exit `1`) |
| `2` | `USAGE` | Invalid flags, config error, unknown field, or algorithm contract violation |
| `3` | `MISSING` | Missing required external tool (e.g., SCIP indexer) |
| `4` | `JUDGE_FAIL` | LLM endpoint failure or invalid reply after retries |

## Read-Only Guarantees

The following commands never create `.divergence/` or modify repository files (except `dv bench --out`):
`report`, `diff`, `eval`, `config show`, `layers`, `adapters`, `doctor`.

## Core Commands

### `dv scan`

Build or load binary `.scip` indexes, run candidate layers and merge, generate self-contained evidence packs (`40-bundles/<key>.md`), and emit `.divergence/work/REVIEW.md`.

```sh
dv scan [--repo <dir>] [--index <path.scip|dir>]
        [--adapter <auto|scip-rust|scip-python|scip-typescript|prebuilt>]
        [--skip-index] [--config <file>] [--out <dir>]
        [--layers <samename,fieldset,ast_shape>] [--bundles <N>]
        [--no-types] [--quiet] [--json]
```

If indexed documents yield `0` kept units, `dv scan` emits a diagnostic warning pointing to `dv config show` / `divergence.json`.

### `dv report`

Render a five-state report. Reads the latest scan (`work/`) automatically when present; pass `--snapshot <name>` to inspect an archived snapshot. In `work/` mode with unjudged items, `text` and `md` outputs append a 2-line signpost to `40-bundles/<key>.md` and `REVIEW.md` (never appended to `json` or `pr-md`).

```sh
dv report [--repo <dir>] [--config <file>] [--feedback <path>]
          [--snapshot <name> | --work] [--changed <ref>] [--files <a,b>]
          [--baseline <ref>] [--format <text|md|json|pr-md>]
```

### `dv judge`

Evaluate candidates strictly from their evidence packs using an OpenAI-compatible `/chat/completions` API (always uses the compiled-in frozen prompt, never disk `REVIEW.md`).

```sh
dv judge [--repo <dir>] [--config <file>] [--feedback <path>]
         [--endpoint <url>] [--model <name>] [--only <c001,key>]
         [--changed <ref>] [--files <a,b>] [--parallel <N>]
         [--timeout <sec>] [--retries <N>] [--force] [--dry-run]
         [--quiet] [--json]
```

### `dv doctor`

Verify config, built-in `tree-sitter`, repository state, `git` (WARN only when absent — only needed for `snapshot` and `--changed`), and SCIP indexers (printing install commands for anything missing).

## Optional Ledger & Snapshots

### `dv verdict`

Record or clear a human verdict in the append-only `feedback.jsonl` ledger.

```sh
dv verdict <cid|key> [--repo <dir>] [--config <file>] [--feedback <path>]
           [--verdict <fork|shared-shape|unrelated|unsure>]
           [--consistent <yes|no|unknown>] [--severity <high|medium|low>]
           [--note <text>] [--author <name>] [--clear] [--json]
```

### `dv snapshot`

Freeze the current working state into `.divergence/snapshots/<YYYYMMDD>-<sha10>/`. Fails if scanned commit != `HEAD` unless `--force` is passed.

```sh
dv snapshot [--repo <dir>] [--config <file>] [--feedback <path>] [--force] [--json]
```

### `dv diff`

Compare any two archived snapshots by snapshot name or commit prefix. Verifies comparability before pairing candidates.

```sh
dv diff <A> <B> [--repo <dir>] [--config <file>] [--feedback <path>]
        [--match-overlap-min <f>] [--format <text|md|json>]
```

Flags may appear before or after the two positional arguments.

## Diagnostics & Maintenance

### `dv config show`

Print the active config file path, fingerprint, algorithms, `index.include`/`exclude`, `bundle`, `adapter`, `judge`, and `ledger` settings.

```console
$ dv config show
config: (default)
fingerprint: 1ab2ef1543e1
layers: samename@1 (1d07ec402b1f), fieldset@8 (18eb602d3073)
merge: overlap@8 (13f69faeb26c)
adapter.name: auto (node_heap_mb=8192 toolchain=- path=-)
index.profile: auto
index.include: []
index.exclude: ["\\.test\\.", "\\.spec\\.", "/__tests__/", "/e2e/", "\\.generated\\.", "\\.d\\.ts$", "/node_modules/", "/dist/", "/target/", "/build/", "/__pycache__/", "/\\.venv/", "/venv/", "/vendor/", "/site/", "^/fixtures/", "(^|/)test_[^/]+\\.py$", "_test\\.(py|go|rs)$", "\\.test-support\\."]
bundle: context=15 member_lines=120 max_members=16 max_lines=900 types=true limit=0
judge: endpoint=- model=- api_key_env=OPENAI_API_KEY parallel=4 timeout_sec=120 retries=1
ledger.feedback_path: (default)
```

### `dv layers`

List registered layer and merge algorithms with their versions and implementation revisions.

```console
$ dv --lang en layers
[layer] samename@1 (1d07ec402b1f) — Same top-level definition name across files
[layer] fieldset@8 (18eb602d3073) — Shared fields + literals + AST rule gate + SCIP inheritance/call signals
[layer] ast_shape@1 (bb754b11edff) — Normalized AST 2-gram skeleton (opt-in, rename-resistant)
[merge] overlap@8 (13f69faeb26c) — Cluster-level complete-link cross-layer merge (Jaccard)
```

### `dv adapters`

Show available SCIP index adapters and their detected tool versions.

```console
$ dv --lang en adapters
scip-typescript  OK      scip-typescript=0.6.2  — TS/JS indexer (outputs binary index.scip)
scip-python      OK      scip-python=0.6.8  — Python indexer (outputs binary index.scip)
scip-rust        OK      rust-analyzer=rust-analyzer 1.100.1 (20ddd0171 2026-11-25)  — Rust indexer (rust-analyzer scip)
prebuilt         MISSING not found: ./index.scip  — Reuse an existing binary index.scip
```

### `dv eval`

Evaluate a snapshot's precision against a `labels.jsonl` file (and optional `--second-labels` for inter-annotator agreement / Cohen's kappa).

```sh
dv eval [--repo <dir>] [--config <file>] [--snapshot <name>]
        [--labels <path>] [--second-labels <path>] [--json]
```

### `dv bench`

Run the offline synthetic-clone recall regression benchmark against a binary `.scip` index.

```sh
dv bench [--repo <dir>] [--config <file>] [--index <path.scip>]
         [--layers <l1,l2>] [--clones <N>] [--seed <N>]
         [--out <file>] [--json]
```
