# Data & Judge Protocols

All protocol versions and constants are defined once in [`spec/protocol.json`](https://github.com/mosaice/divergence/blob/main/spec/protocol.json) and compiled directly into the Rust binary.

| Protocol | Current Version | Purpose |
|---|---|---|
| `candidates` | `2` | Candidate schema (`30-candidates/candidates.jsonl`) |
| `bundle` | `3` | Self-contained evidence pack (`40-bundles/<key>.md`) |
| `judge` | `2` | AI judgment record (`50-judge/<key>.json`) with `prompt_sha` |
| `snapshot` | `3` | Commit-bound snapshot metadata and comparability rules |

## Workspace Layout (`.divergence/`)

```text
.divergence/
├── index.json                       # Snapshot archive index (written by dv snapshot)
├── eval/
│   └── labels.jsonl                 # Optional evaluation labels
├── snapshots/
│   └── <YYYYMMDD>-<sha10>/          # Immutable archived snapshots
└── work/
    ├── meta.json                    # Scan commit, versions, fingerprint, AST backends
    ├── REVIEW.md                    # Generated read-only rubric (from spec/judge-prompt.md)
    ├── 10-index/
    │   ├── index.scip               # Native binary SCIP protobuf index
    │   └── meta.json
    ├── 20-layers/
    │   └── <name>@<version>/        # Per-layer groups & diagnostics
    ├── 30-candidates/
    │   ├── candidates.jsonl         # Merged & ranked candidates (no CID drift in key)
    │   └── candidates.tsv
    ├── 40-bundles/
    │   ├── bundles.json             # key -> bundle_sha map
    │   └── <key>.md                 # Self-contained evidence pack (no cid)
    └── 50-judge/
        ├── <key>.json               # AI verdict bound to key, bundle_sha, prompt_sha
        ├── feedback.jsonl           # Append-only human verdicts (keyed by key)
        ├── judged.jsonl
        ├── review.jsonl
        └── states.json
```

## Bundle Protocol (v3)

Each evidence pack `<key>.md` is strictly self-contained and omits positional `cid`:

- Lists member locations (`file:start-end:name`) and code slices within `±bundle.context` lines.
- Includes optional type declarations (`bundle.types`).
- Includes a `- signals:` header line surfacing deterministic signals such as `numeric_diff`, `same_base_impl`, `ast_skel_sim`, and `producer_consumer`.
- Truncates member lists beyond `bundle.max_members` while listing omitted members explicitly.
- Hashed to produce `bundle_sha`.

## Judge Protocol (v2)

`dv judge` sends `spec/judge-prompt.md` as the system prompt (compiled into `dv` and hashed as `prompt_sha`) along with the candidate's evidence pack. `dv judge` never reads the generated `.divergence/work/REVIEW.md` from disk.

### Arbitration Rules (Embedded in `spec/judge-prompt.md`)

- **R-A (Group boundary)**: If ≥2 members implement the same business rule, evaluate that subset as `fork` even if extra unrelated members exist.
- **R-B (`inconsistent` boundary)**: Same input yielding different results, branches, conditions, or error codes = `inconsistent`. Differences only in log/error wording = `consistent`.
- **R-C (Same rule vs parallel implementation)**: Per-type/per-provider implementations enforcing the same rule = same rule; inherently distinct rules per type = `not_fork`.

### Validation Rules

Every model reply must be a JSON object passing strict checks (violations trigger retry, then exit code `4`):

- `verdict` ∈ `fork | shared-shape | unrelated | unsure`
- `consistent` ∈ `yes | no | unknown`
- `confidence` ∈ `high | medium | low`
- `extra_reads` must be `0`
- `evidence` must have ≥ `2` non-empty entries
- `title` ≤ `25` characters when `verdict=fork`
- When `verdict=fork` and `consistent=no`, `diff_points` must be non-empty with `{when, a: {ref, result}, b: {ref, result}}`
- Any `file:line` citation pointing into a member file must fall inside that member's bundle window (body ± `bundle.context`)

## Five-State Truth Table

| Effective Verdict | Effective Consistency | State |
|---|---|---|
| `fork` | `no` | `action` |
| `fork` | `yes` | `consistent` |
| `fork` | `unknown` / missing | `pending` |
| `shared-shape` / `unrelated` | any | `not_fork` |
| none / `unsure` | any | `unjudged` |

Human verdicts (`feedback.jsonl`) always override AI verdicts and consistency.

## Snapshot Protocol (v3)

Each snapshot records `versions`, `algorithms` (name, version, revision/hash), `fingerprint`, `commit`, and `meta.judge` (`prompt_sha`, models, judged count). `dv diff` refuses to mix incompatible snapshots when protocol versions, algorithm versions/revisions, or fingerprints differ, and warns when `prompt_sha` or model differs.
