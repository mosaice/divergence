# Review Ledger & Snapshots

`divergence` turns one-off review comments into a persistent, commit-bound ledger your team can track over time.

## The Five States

Candidate states are computed by fixed rules — the AI model never assigns a state directly:

| Condition | State | Meaning |
|---|---|---|
| `verdict=fork`, `consistent=no` | `action` | Same rule with differing behavior — needs a fix or decision |
| `verdict=fork`, `consistent=yes` | `consistent` | Duplicate rule currently behaving identically |
| `verdict=fork`, `consistent=unknown` / missing | `pending` | Confirmed or suspected fork awaiting consistency check |
| `verdict=shared-shape` or `unrelated` | `not_fork` | Not the same rule (false positive / separate API) |
| No verdict, or only `unsure` | `unjudged` | Not yet reviewed |

**Human always wins**: once a human writes a `verdict`, both the verdict and consistency follow the human record (if the human sets `fork` without `consistent`, state becomes `pending` — it never falls back to the AI's `consistent`).

## Stable `key` vs Positional `cid`

- **`cid`** (`c001`, `c002`, …) is a display index for the current scan. It can shift when files or rankings change.
- **`key`** (16-hex SHA-1 prefix of the sorted member `file:name` set) is the candidate's permanent identity.

All verdicts, review docs (`40-bundles/<key>.md`), and AI judgments (`50-judge/<key>.json`) are keyed by `key`.

## Recording Human Verdicts

`feedback.jsonl` is append-only; the last record for a given `key` wins.

```sh
dv verdict 66e3d6b2744b15fd \
  --verdict fork \
  --consistent no \
  --severity high \
  --note "US tax rate 0.08 vs 0.13"

# Undo a verdict
dv verdict 66e3d6b2744b15fd --clear
```

## Stale Invalidation

Every AI judgment records `key`, `bundle_sha`, and `prompt_sha`. If the code or review prompt changes and any hash no longer matches:

- The judgment is marked `stale: true` and ignored.
- The candidate state falls back to the human verdict (or `unjudged`).
- Running `dv judge` again re-evaluates only stale or missing candidates.

Human verdicts are keyed by `key` and survive re-scans and prompt updates.

## Snapshots & Comparing Two Commits

Freeze the current working state into `.divergence/snapshots/<YYYYMMDD>-<sha10>/`:

```console
$ dv snapshot
Saved snapshot 20261224-a1b2c3d4e5 (candidates 1, stale 0, forced=false)
```

`dv snapshot` refuses to run if the scanned commit does not match `HEAD` (pass `--force` only when intentionally overriding).

Compare any two archived snapshots by snapshot name or commit prefix:

```sh
dv diff 20261224-a1b2c3d4e5 20261224-0f9e8d7c6b --format md
```

Before pairing candidates across two snapshots, `dv diff` checks that the two runs are comparable:

- Data format versions (`candidates`, `bundle`, `judge`, `snapshot`)
- Algorithm names, versions, and implementation revisions
- Scan settings (`index.*`, `layers`, `merge`, `bundle.*`)

When two snapshots are not comparable, `dv diff` reports the exact mismatch instead of producing misleading trends. If only `prompt_sha` or the model changed, it prints a soft warning for AI judgments while still comparing the candidate sets.
