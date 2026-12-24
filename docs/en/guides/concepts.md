# Design & Concepts

> Background essays (Chinese):
> - [From Source Constraints to Divergence Tracking](https://mosaice.github.io/Blog/posts/89/)
> - [Humans Wish, Machines Fulfill: Software Shape & Harness in the AI Era](https://mosaice.github.io/Blog/posts/90/)

## Why Existing Tools Miss Rule Divergence

- **Linters & single-file analyzers**: Each copy is individually valid; nothing in one file reveals another copy exists.
- **Type checkers**: Verify shapes and signatures, not whether two functions compute the same business rule.
- **Unit tests**: Verify each copy against the expectations someone remembered to write — rarely against each other.
- **PR reviews**: Reviewers focus on the diff, and conclusions are ephemeral prose unbound to commits or evidence.

The gap comes down to three things: **no visibility** across files, **no memory** across commits, and **no comparability** over time.

## Seven Design Trade-Offs

Together, these form a **Deterministic Harness + Constrained AI Slot**: deterministic code shrinks the repository into standardized, closed evidence packs and enforces contracts, fingerprints, and history. AI operates only inside the inner semantic judgement slot — making the model completely replaceable.

| Choice | What happens without it |
|---|---|
| **Deterministic search, LLM judgment** | Letting an LLM roam the repo is slow, expensive, and non-reproducible. Pure heuristics miss renamed or restructured rules. |
| **One closed evidence pack per candidate** | Whole repos drown the model in noise; diffs alone hide the other copy. Closed packs make judgments reproducible and reject out-of-window line citations. |
| **States computed by scripts** | Only five states exist (`action`, `pending`, `consistent`, `not_fork`, `unjudged`). Same judgment always produces the same state. |
| **Stable `key` + content/prompt fingerprints** | Positional IDs drift across scans. Binding judgments to `bundle_sha` and `prompt_sha` prevents stale verdicts from silently surviving edits. |
| **Commit-bound snapshots with comparability checks** | `dv diff` verifies protocol versions, algorithm versions, revisions, and fingerprints before comparing two snapshots. |
| **Human overrides with dual audit trail** | Humans own the final call. `dv verdict` always overrides AI while preserving the original AI judgment for calibration. |
| **Local search, capped packs, cached judgments** | Candidate discovery spends zero tokens. Unchanged candidates reuse cached judgments, so cost scales only with what changed. |

## Team Adoption Stages

| Stage | Trigger | Output | Blocking? |
|---|---|---|---|
| **Local baseline** | Before refactors / onboarding | Candidate list | No |
| **PR shadow hints** | Pull requests | Compact `pr-md` comment | No (observe first) |
| **Periodic debt report** | Weekly / sprint | `dv snapshot` + `dv diff` trend | No |
| **Targeted gate (optional)** | Pull requests | Exit code 1 on `action` items | Only for chosen paths |
