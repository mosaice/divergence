# Design & Concepts

> Background essays (Chinese):
> - [From Source Constraints to Divergence Tracking](https://mosaice.github.io/Blog/posts/89/)
> - [Humans Wish, Machines Fulfill: Software Shape & Harness in the AI Era](https://mosaice.github.io/Blog/posts/90/)

## Why Existing Tools Miss Rule Divergence

- **Linters & single-file analyzers**: Each copy looks fine on its own; nothing in one file reveals another copy exists.
- **Type checkers**: Verify shapes and signatures, not whether two functions implement the same business rule.
- **Unit tests**: Verify each copy against the expectations someone remembered to write — rarely against each other.
- **PR reviews**: Reviewers focus on the diff, and conclusions end up as one-off comments detached from commits or code excerpts.

The gap comes down to three things: **no visibility** across files, **no memory** across commits, and **no comparability** over time.

## Seven Core Trade-Offs

The overall idea is straightforward: let **predictable local code** scan the repo, assemble clean review pages, and track verdicts and history; let **humans or AI** focus only on the judgment call — reading one page of side-by-side code to decide whether two copies are the same rule and whether they agree. That way you can swap models anytime without breaking the workflow.

| Choice | What happens without it |
|---|---|
| **Code finds candidates, humans or AI judge** | Letting an LLM wander the whole repo is slow, costly, and inconsistent. Pure rules alone miss renamed copies. |
| **One closed review page per candidate** | Whole repos drown context in noise; diffs alone hide the other copy. A single page keeps reviews reproducible and immediately rejects line citations outside the shown code. |
| **States follow fixed rules** | Only five states exist (`action`, `pending`, `consistent`, `not_fork`, `unjudged`). The same verdict always maps to the same state. |
| **Stable `key` + content hashes** | Display numbers shift across scans. Tying AI verdicts to `bundle_sha` and `prompt_sha` catches stale results automatically when code changes. |
| **Commit-bound snapshots with comparability checks** | Before comparing two snapshots, `dv diff` checks that versions, algorithm implementations, and scan settings match — no apples-to-oranges trends. |
| **Human overrides with both records kept** | Humans own the final call. `dv verdict` always overrides AI while keeping the original AI record for calibration. |
| **Local scan, capped pages, cached judgments** | Scanning runs locally without calling an LLM. Unchanged candidates reuse cached verdicts, so cost scales only with what changed. |

## Team Adoption Stages

| Stage | Trigger | Output | Blocking? |
|---|---|---|---|
| **Local baseline** | Before refactors / onboarding | Candidate list | No |
| **PR hints (advisory)** | Pull requests | Compact `pr-md` comment | No (observe first) |
| **Periodic debt report** | Weekly / sprint | `dv snapshot` + `dv diff` trend | No |
| **Targeted gate (optional)** | Pull requests | Exit code 1 on `action` items | Only for chosen paths |
