# PR 增量审计（CI）

在 Pull Request 中，只看 diff 文件往往会漏掉仓库其他位置的规则副本。`divergence` 的做法是：**保留全仓索引视野**，同时只过滤输出成员区间与本次 PR 改动行相交的候选。

`dv report --format pr-md` 会自动根据是否有判断结果切换输出形态：

- **无模型模式（推荐起步）**：输出命中候选的紧凑表格、确定性信号（`numeric_diff`、`same_base_impl`、`ast_skel_sim`），并自动折叠生产者-消费者（写→读）配对。
- **叠加 `dv judge`（建议 `shadow` 观察模式）**：同一条 `pr-md` 评论自动升级为带模型裁决与影响说明的报告。建议在你的代码库完成精度校准前始终保持只提示、不拦截。

## GitHub Actions 工作流模板

将以下内容保存为你仓库的 `.github/workflows/divergence-pr.yml`（按需保留对应的索引器安装步骤）：

=== "Scan + Report（无模型，推荐）"

    零 API 成本、无需任何 secret，且 0 命中时跳过发评不打扰 PR：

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

          # 仅保留你仓库实际用到的语言索引器：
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

=== "叠加可选 LLM Judge"

    只需在 `dv scan` 和 `dv report` 之间插入一步 `dv judge`，从仓库变量（`DV_JUDGE_ENDPOINT`、`DV_JUDGE_MODEL`）和密钥（`OPENAI_API_KEY`）读取配置，`dv report --format pr-md` 会自动升级报告：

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

## 静音已确认的非分叉

在 `divergence.json` 中将 `ledger.feedback_path` 指向仓库内受 git 跟踪的文件：

```json
{
  "ledger": {
    "feedback_path": ".divergence-feedback.jsonl"
  }
}
```

当 reviewer 确认某组候选并非同一条规则后：

```sh
dv verdict <16-hex-key> --verdict unrelated --note "不同的 provider 实现"
git add .divergence-feedback.jsonl
```

后续 PR 会在 `dv judge` 与 `pr-md` 中自动跳过并静音该候选。
