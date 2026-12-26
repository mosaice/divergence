# PR Incremental Audit (CI)

In pull requests, reviewing only changed files misses duplicate rules elsewhere in the repository. `divergence` solves this by **scanning the full repo**, while filtering the comment to only show candidates touching the lines changed in your PR.

`dv report --format pr-md` adapts automatically based on what is available:

- **No AI configured (recommended starting point)**: prints a compact table highlighting key clues (such as differing numeric constants, shared base implementations, and structural similarity) and folds obvious write-then-read pairs automatically.
- **With optional `dv judge` (advisory mode)**: automatically upgrades the same `pr-md` comment to include AI verdicts and impact notes. Keep it non-blocking until you know how noisy it is on your codebase.

## GitHub Actions Workflow Template

Save the workflow below as `.github/workflows/divergence-pr.yml` in your repository. Keep only the indexer install steps your repository uses.

=== "Scan + Report (No AI, recommended)"

    Zero API cost, no secrets, and skips posting a comment when 0 candidates match:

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

          - name: Render PR Markdown report
            id: report
            run: |
              rc=0
              dv report --repo . \
                --changed "origin/${{ github.base_ref }}" \
                --format pr-md > /tmp/dv-pr.md || rc=$?
              [ "$rc" -eq 0 ] || [ "$rc" -eq 1 ] || exit "$rc"
              matched=$(dv report --repo . --changed "origin/${{ github.base_ref }}" --format json | jq '[.forks[] | select(.state != "非分叉")] | length')
              echo "matched=${matched}" >> "$GITHUB_OUTPUT"

          - name: Post or update sticky PR comment
            uses: marocchino/sticky-pull-request-comment@v2
            with:
              header: divergence-pr-audit
              path: /tmp/dv-pr.md
              delete: ${{ steps.report.outputs.matched == '0' }}
    ```

=== "With Optional AI Judge"

    Insert one `dv judge` step between `dv scan` and `dv report`, configured via repository variables (`DV_JUDGE_ENDPOINT`, `DV_JUDGE_MODEL`) and secret (`OPENAI_API_KEY`). `dv report --format pr-md` upgrades automatically:

    ```yaml
          - name: Scan full repository
            run: dv scan --repo .

          - name: Judge PR-scoped candidates (optional)
            if: ${{ vars.DV_JUDGE_ENDPOINT != '' && vars.DV_JUDGE_MODEL != '' }}
            continue-on-error: true
            env:
              OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}
            run: |
              rc=0
              dv judge --repo . \
                --changed "origin/${{ github.base_ref }}" \
                --endpoint "${{ vars.DV_JUDGE_ENDPOINT }}" \
                --model "${{ vars.DV_JUDGE_MODEL }}" || rc=$?
              [ "$rc" -eq 0 ] || [ "$rc" -eq 1 ] || exit "$rc"

          - name: Render PR Markdown report
            id: report
            run: |
              rc=0
              dv report --repo . \
                --changed "origin/${{ github.base_ref }}" \
                --format pr-md > /tmp/dv-pr.md || rc=$?
              [ "$rc" -eq 0 ] || [ "$rc" -eq 1 ] || exit "$rc"
              matched=$(dv report --repo . --changed "origin/${{ github.base_ref }}" --format json | jq '[.forks[] | select(.state != "非分叉")] | length')
              echo "matched=${matched}" >> "$GITHUB_OUTPUT"

          - name: Post or update sticky PR comment
            uses: marocchino/sticky-pull-request-comment@v2
            with:
              header: divergence-pr-audit
              path: /tmp/dv-pr.md
              delete: ${{ steps.report.outputs.matched == '0' }}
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
