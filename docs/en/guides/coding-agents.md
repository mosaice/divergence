# Using with Coding Agents

If you already work with **Claude Code, Cursor, Codex, or Antigravity**, you do not need an API key, Ollama, `dv judge`, or `dv snapshot` for local reviews.

`dv` acts as the **cross-file radar and evidence packager**; your Coding Agent reads the packed evidence and explains or fixes the bug directly.

## The 2-Command Local Loop

Ask your agent:

> "Use `dv` to scan this repository (or my current branch diff) and find any duplicated business rules that have drifted apart."

1. **Scan** (zero LLM tokens, works in non-git directories too):

    ```sh
    dv scan
    ```

    *(Tip: add `.divergence/` to `.gitignore` so scan artifacts stay untracked.)*

    `dv scan` writes two things your agent needs into `.divergence/work/`:
    - `40-bundles/<key>.md` — one self-contained Markdown evidence pack per candidate (source slices ±15 lines, type definitions, deterministic signals like `numeric_diff` and `ast_skel`).
    - `REVIEW.md` — the exact arbitration rubric ([R-A / R-B / R-C criteria](../reference/protocols.md)) derived from the compiled-in `spec/judge-prompt.md` (`prompt_sha` included).

2. **List & triage** (read-only):

    ```sh
    dv report                         # reads work/ directly
    dv report --changed origin/main   # optional: filter to branch diff (requires Git + origin/main)
    ```

    When unjudged candidates exist in `work/`, `dv report` prints a 2-line signpost at the bottom pointing directly to `40-bundles/<key>.md` and `REVIEW.md` so even a cold-start agent knows what to read.

3. **Agent reads and reports back in 3 sections**:
    - **Confirmed Divergence**: exact input condition, `file:line` A vs B behavior, and fix proposal.
    - **Consistent Duplicates**: same rule currently behaving identically.
    - **Filtered Noise**: parallel APIs or unrelated shapes (to mute in CI, set `ledger.feedback_path` in `divergence.json`, run `dv verdict <key> --verdict unrelated --note "..."`, and commit that file).

## Reusable Skill

Copy or reference [`skills/divergence/SKILL.md`](https://github.com/mosaice/divergence/blob/main/skills/divergence/SKILL.md) in your agent's skills directory so it follows this workflow automatically.

## When to Use `dv judge` Instead

Use `dv judge --endpoint ... --model ...` only for **unattended CI** (or batch HTTP evaluation) where no interactive Coding Agent is present. `dv judge` always reads the compiled-in frozen prompt directly — never the generated `REVIEW.md` on disk.
