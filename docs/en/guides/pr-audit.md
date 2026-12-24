# PR Incremental Audit (CI)

In pull requests, reviewing only changed files misses duplicate rules elsewhere in the repository. `divergence` solves this by running a **full-repository index** while filtering output to only candidates whose member ranges intersect your PR diff.

## Two Modes

- **No-LLM mode (zero API cost)**: `dv scan` + `dv report --changed origin/<base> --format pr-md`. Outputs compact tables of touched candidates, deterministic signals (`numeric_diff`, `same_base_impl`, `ast_skel_sim`), and automatically folds producer-consumer (`write → read`) pairs so reviewers can triage quickly.
- **LLM Judge mode (advisory `shadow` mode)**: Adds `dv judge --changed origin/<base>` before rendering `pr-md`. Only PR-intersecting candidates are sent to the model. Keep it advisory until you calibrate precision on your codebase.

## GitHub Actions Workflow

Save the following as `.github/workflows/divergence-pr.yml` in your repository. Remove the indexer install steps you don't need.

```yaml
name: divergence PR audit

on:
  pull_request:
    types: [opened, synchronize, reopened]

permissions:
  contents: read
  pull-requests: write

jobs:
  audit:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0

      - name: Install dv
        run: |
          curl -fsSL https://raw.githubusercontent.com/mosaice/divergence/main/scripts/install.sh | sh
          echo "$HOME/.local/bin" >> "$GITHUB_PATH"

      # Keep only the indexers for your repo's languages:
      - name: Install SCIP indexers
        run: |
          rustup component add rust-analyzer
          # npm install -g @sourcegraph/scip-python @sourcegraph/scip-typescript

      - name: Scan full repository
        run: dv scan --repo .

      - name: Judge PR-scoped candidates (optional)
        env:
          OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}
        run: |
          if [ -n "${OPENAI_API_KEY:-}" ]; then
            rc=0
            dv judge --repo . \
              --changed "origin/${{ github.base_ref }}" \
              --endpoint https://api.openai.com/v1 \
              --model gpt-4o-mini || rc=$?
            [ "$rc" -eq 0 ] || [ "$rc" -eq 1 ] || exit "$rc"
          fi

      - name: Render PR Markdown report
        run: |
          rc=0
          dv report --repo . \
            --changed "origin/${{ github.base_ref }}" \
            --format pr-md > /tmp/dv-pr.md || rc=$?
          [ "$rc" -eq 0 ] || [ "$rc" -eq 1 ] || exit "$rc"

      - name: Post sticky PR comment
        uses: marocchino/sticky-pull-request-comment@v2
        with:
          header: divergence-pr-audit
          path: /tmp/dv-pr.md
```

## Muting Confirmed Non-Forks

Commit a team review ledger in git by setting `ledger.feedback_path` in `divergence.json`:

```json
{
  "ledger": {
    "feedback_path": ".divergence-feedback.jsonl"
  }
}
```

When a reviewer confirms a candidate is not a fork:

```sh
dv verdict <16-hex-key> --verdict unrelated --note "Separate provider implementations"
git add .divergence-feedback.jsonl
```

Future PRs automatically skip and mute that candidate in both `dv judge` and `pr-md`.
