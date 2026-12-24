# Configuration Reference (`divergence.json`)

## Resolution Order

1. Explicit `--config <file>` CLI flag
2. `DIVERGENCE_CONFIG` environment variable
3. `<repo>/divergence.json`
4. Built-in defaults

All sections enforce strict schema validation (`deny_unknown_fields`): unknown keys fail immediately with exit code `2`.

## Full Example

```json
{
  "adapter": {
    "name": "auto",
    "toolchain": "",
    "path": "",
    "node_heap_mb": 8192
  },
  "index": {
    "include": ["src/", "scripts/"],
    "exclude": [
      "\\.test\\.",
      "\\.spec\\.",
      "/__tests__/",
      "/e2e/",
      "\\.generated\\.",
      "\\.d\\.ts$",
      "/node_modules/",
      "/dist/",
      "/target/",
      "\\.test-support\\."
    ],
    "profile": "auto"
  },
  "layers": [
    { "name": "samename" },
    { "name": "fieldset", "params": { "top": 2000 } }
  ],
  "merge": {
    "name": "overlap",
    "params": { "cross_layer_overlap_min": 0.5 }
  },
  "bundle": {
    "context": 15,
    "max_members": 16
  },
  "judge": {
    "endpoint": "https://api.openai.com/v1",
    "model": "gpt-4o-mini",
    "api_key_env": "OPENAI_API_KEY",
    "parallel": 4,
    "timeout_sec": 120,
    "retries": 1
  },
  "ledger": {
    "feedback_path": ""
  }
}
```

## Sections

### `adapter` (operational — does NOT affect fingerprint)

| Field | Default | Description |
|---|---|---|
| `name` | `"auto"` | `"auto"`, `"scip-rust"`, `"scip-python"`, `"scip-typescript"`, or `"prebuilt"` |
| `toolchain` | `""` | Extra toolchain directory prepended to `PATH` (also `DIVERGENCE_TOOLCHAIN` / `DV_TOOLCHAIN`) |
| `path` | `""` | Explicit path to a prebuilt `index.scip` |
| `node_heap_mb` | `8192` | Node heap limit (MB) for JS/TS/Python SCIP indexers |

### `index` (affects fingerprint)

| Field | Default | Description |
|---|---|---|
| `include` | `["src/", "scripts/"]` | Path substrings defining handwritten source code (empty = keep all) |
| `exclude` | see example | Regex patterns matched against `/<normalized-path>` |
| `profile` | `"auto"` | Language profile (`"auto"`, `"ts"`, `"py"`, `"rs"`) |

### `layers` & `merge` (affects fingerprint)

Each entry takes `name`, optional `version` (defaults to current), and optional `params` overrides. See [Algorithms & Parameters](../contributing/algorithms.md) for all valid keys.

### `bundle` (affects fingerprint except `limit`)

Overrides owner defaults in `bundle.rs` (`context=15`, `member_lines=120`, `max_members=16`, `max_lines=900`, `types=true`, `limit=0`).

### `judge` (operational — does NOT affect fingerprint)

| Field | Default | Description |
|---|---|---|
| `endpoint` | `""` | OpenAI-compatible base URL (e.g. `http://localhost:11434/v1`) |
| `model` | `""` | Model identifier sent to `/chat/completions` |
| `api_key_env` | `"OPENAI_API_KEY"` | **Name** of the env var holding the API key (never put secrets in JSON) |
| `parallel` | `4` | Concurrent judge requests |
| `timeout_sec` | `120` | Request timeout in seconds (use `600` for very large bundles) |
| `retries` | `1` | Retry count on HTTP failure or schema validation error |

### `ledger`

| Field | Default | Description |
|---|---|---|
| `feedback_path` | `""` | Repo-relative path to a git-tracked `feedback.jsonl` (rejects absolute paths, `~`, or symlink escapes) |

## Environment Variables

| Variable | Purpose |
|---|---|
| `OPENAI_API_KEY` | Default secret variable read by `dv judge` (configurable via `judge.api_key_env`) |
| `DV_LANG` | Output language override (`en` or `zh`) |
| `DIVERGENCE_CONFIG` | Alternate path to `divergence.json` |
| `DIVERGENCE_TOOLCHAIN` / `DV_TOOLCHAIN` | Extra toolchain directory for locating SCIP indexers |
