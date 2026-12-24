# Configuration Reference (`divergence.json`)

`divergence.json` is **completely optional**. You only need to write the specific fields you want to override — everything else inherits built-in defaults.

## Resolution Precedence

From highest to lowest:

1. **CLI flags** (e.g., `--adapter`, `--index`, `--layers`, `--endpoint`, `--feedback`)
2. **Environment variables** (`OPENAI_API_KEY`, `DV_LANG`, `DIVERGENCE_CONFIG`, `DIVERGENCE_TOOLCHAIN` / `DV_TOOLCHAIN`)
3. **Config file** (`--config <file>` → `DIVERGENCE_CONFIG` → `<repo>/divergence.json`)
4. **Built-in defaults**

Run `dv config show` to inspect the active config file path and every effective value. All sections enforce strict validation (`deny_unknown_fields`): unknown keys fail immediately with exit code `2`.

## Minimal Recipes (3–6 Lines)

=== "Limit scan scope"

    By default `index.include` is `[]` (scans all non-excluded files). Add `include` only if you want to restrict a monorepo or exclude extra folders:

    ```json
    {
      "index": {
        "include": ["src/", "packages/core/"],
        "exclude": ["^/examples/", "^/fixtures/"]
      }
    }
    ```

=== "CI LLM Judge"

    ```json
    {
      "judge": {
        "endpoint": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "timeout_sec": 600
      }
    }
    ```

=== "Shared team mute ledger"

    ```json
    {
      "ledger": {
        "feedback_path": ".divergence-feedback.jsonl"
      }
    }
    ```

## `divergence.json` ↔ CLI Flags ↔ Env Vars

| Setting | `divergence.json` | CLI override | Env var | Affects fingerprint? |
|---|---|---|---|---|
| Adapter | `adapter.name` | `--adapter` | — | No |
| Prebuilt index | `adapter.path` | `--index` | — | No |
| Toolchain dir | `adapter.toolchain` | — | `DIVERGENCE_TOOLCHAIN` / `DV_TOOLCHAIN` | No |
| Node heap (MB) | `adapter.node_heap_mb` | — | — | No |
| Source filter | `index.include` / `index.exclude` / `index.profile` | — | — | **Yes** |
| Layer selection | `layers` | `--layers` | — | **Yes** |
| Merge & params | `merge` | — | — | **Yes** |
| Bundle options | `bundle.context` / `member_lines` / `max_members` / `max_lines` / `types` | `--no-types` | — | **Yes** |
| Bundle cap | `bundle.limit` | `--bundles` | — | No |
| Judge API | `judge.endpoint` / `model` / `parallel` / `timeout_sec` / `retries` | `--endpoint` / `--model` / `--parallel` / `--timeout` / `--retries` | — | No |
| Judge API key | `judge.api_key_env` (variable name only) | — | `OPENAI_API_KEY` (default) | No |
| Feedback ledger | `ledger.feedback_path` | `--feedback` | — | No |
| Output language | — | `--lang <en\|zh>` | `DV_LANG` | No |

One-shot run actions (`--changed`, `--files`, `--only`, `--force`, `--dry-run`, `--format`, `--work`, `--snapshot`, `--skip-index`) live strictly on the CLI and do not go in `divergence.json`.

## Default Values

### `index`

- `include`: `[]` (keep all non-excluded files)
- `exclude`:
  `\.test\.`, `\.spec\.`, `/__tests__/`, `/e2e/`, `\.generated\.`, `\.d\.ts$`, `/node_modules/`, `/dist/`, `/target/`, `/build/`, `/__pycache__/`, `/\.venv/`, `/venv/`, `/vendor/`, `/site/`, `^/fixtures/`, `(^|/)test_[^/]+\.py$`, `_test\.(py|go|rs)$`, `\.test-support\.`
- `profile`: `"auto"` (`"auto"`, `"ts"`, `"py"`, `"rs"`)

### `adapter`

- `name`: `"auto"` (`"auto"`, `"scip-rust"`, `"scip-python"`, `"scip-typescript"`, `"prebuilt"`)
- `toolchain`: `""`
- `path`: `""`
- `node_heap_mb`: `8192`

### `bundle`

Owner defaults: `context=15`, `member_lines=120`, `max_members=16`, `max_lines=900`, `types=true`, `limit=0`.

### `judge`

- `endpoint`: `""`
- `model`: `""`
- `api_key_env`: `"OPENAI_API_KEY"` (never store secret values in JSON)
- `parallel`: `4`
- `timeout_sec`: `120` (use `600` for very large bundles)
- `retries`: `1`

### `ledger`

- `feedback_path`: `""` (must be repo-relative when set; rejects absolute paths, `~`, and symlink escapes)
