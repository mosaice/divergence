---
name: divergence
description: Find duplicate or drifted business rules across a repository using the `dv` CLI, review `.divergence/work/40-bundles/<key>.md` under `.divergence/work/REVIEW.md`, and report confirmed inconsistencies.
---

# divergence (`dv`) Review Skill

Use this skill when the user asks to find duplicated, copied, or drifted business rules across files (or inside a PR / branch diff) with `divergence` (`dv`).

## Zero-Ceremony Workflow

1. **Scan the repository** (no git commit or config file required for local scans):
   ```sh
   dv scan
   ```
   (If the repo already has a binary SCIP index, pass `dv scan --index path/to/index.scip`. If a `units=0` warning appears, inspect `dv config show`. Add `.divergence/` to `.gitignore` if you want to keep local artifacts untracked.)

2. **List candidates**:
   ```sh
   dv report                         # local full-repo triage (reads work/ directly)
   dv report --changed origin/main   # optional: PR/branch diff (requires Git + origin/main ref)
   ```

3. **Review evidence packs using the generated rubric**:
   - Read `.divergence/work/REVIEW.md` (auto-generated from `spec/judge-prompt.md` with same-input and R-A / R-B / R-C arbitration rules).
   - For the highest-priority candidates (preferring `--changed` hits, `numeric_diff` signals, and top-ranked keys), read `.divergence/work/40-bundles/<key>.md`.
   - Never cite lines outside the bundle window; judge `inconsistent` strictly on the **same input**.

4. **Report back in 3 sections**:
   - **Confirmed Divergence**: input condition, exact `file:line` behavior A vs B, and a concrete fix proposal. Ask before editing unless asked to fix directly.
   - **Consistent Duplicates**: same rule currently producing identical results (maintenance risk only).
   - **Filtered Noise**: parallel APIs or unrelated shapes. Only if the user wants to permanently mute an item in CI, remind them to set `ledger.feedback_path` in `divergence.json`, run `dv verdict <key> --verdict unrelated --note "..."`, and commit that file.
