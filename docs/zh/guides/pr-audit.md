# PR 增量审计（CI）

在 Pull Request 中，只看 diff 文件往往会漏掉仓库其他位置的规则副本。`divergence` 的做法是：**保留全仓索引视野**，同时只过滤输出成员区间与本次 PR 改动行相交的候选。

## 两种运行模式

- **无模型模式（零 API 成本）**：`dv scan` + `dv report --changed origin/<base> --format pr-md`。输出命中候选的紧凑表格、确定性信号（`numeric_diff`、`same_base_impl`、`ast_skel_sim`），并自动折叠生产者-消费者（写→读）配对，方便人工快速初筛。
- **LLM Judge 模式（建议 `shadow` 观察模式）**：在渲染 `pr-md` 前加上 `dv judge --changed origin/<base>`，仅把 PR 命中的候选发送给模型。建议在你的代码库上完成精度校准前始终保持只提示、不拦截。

## GitHub Actions 工作流模板

将以下内容保存为你仓库的 `.github/workflows/divergence-pr.yml`（按需保留对应的索引器安装步骤）：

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
