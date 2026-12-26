# Using with Coding Agents

If you already work with **Claude Code, Cursor, Codex, or Antigravity**, you do not need an API key, Ollama, `dv judge`, or `dv snapshot` for local reviews.

The split of work is simple: **`dv` finds suspected duplicates across files and prepares a one-page review doc for each group; your Coding Agent reads it, makes the call, and fixes the code.**

## The 2-Command Local Loop

Ask your agent:

> "Use `dv` to scan this repository (or my current branch diff) and find any duplicated business rules that have drifted apart."

1. **Scan locally** (runs without calling an LLM; works in non-git directories too):

    ```sh
    dv scan
    ```

    *(Tip: add `.divergence/` to `.gitignore` so local scan files stay untracked.)*

    `dv scan` writes two things your agent needs into `.divergence/work/`:
    - `40-bundles/<key>.md` — a one-page review doc per candidate with source excerpts (±15 lines), relevant type definitions, and key clues like differing numbers (`numeric_diff`) and structural similarity (`ast_skel`).
    - `REVIEW.md` — the review checklist ([R-A / R-B / R-C criteria](../reference/protocols.md)) generated from the built-in review prompt (`prompt_sha` included).

2. **List & triage** (read-only):

    ```sh
    dv report                         # reads work/ directly
    dv report --changed origin/main   # optional: filter to branch diff (requires Git + origin/main)
    ```

    Whenever unjudged candidates exist in `work/`, `dv report` prints 2 lines at the bottom pointing straight to `40-bundles/<key>.md` and `REVIEW.md` so even a cold-start agent knows what to open.

3. **Have the agent report back in 3 sections**:
    - **Confirmed Divergence**: exact input condition, `file:line` A vs B behavior, and fix proposal.
    - **Consistent Duplicates**: same rule currently behaving identically (maintenance risk note).
    - **Filtered Noise**: unrelated APIs that happen to look alike (to mute in CI, set `ledger.feedback_path` in `divergence.json`, run `dv verdict <key> --verdict unrelated --note "..."`, and commit that file).

## Reusable Skill

Copy or reference [`skills/divergence/SKILL.md`](https://github.com/mosaice/divergence/blob/main/skills/divergence/SKILL.md) in your agent's skills directory so it follows this workflow automatically.

## When to Use `dv judge` Instead

Use `dv judge --endpoint ... --model ...` only for **unattended CI** (or batch HTTP evaluation) where no interactive Coding Agent is present. `dv judge` always uses the built-in review prompt directly — never the generated `REVIEW.md` on disk.
