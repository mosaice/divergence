# 真实标注评估（`dv eval`）与数据集骨架

`dv bench` 测的是**合成召回**（程序植入克隆，回答「能不能抓到」）；
`dv eval` 测的是**真实精度**（人对快照候选抽样标注，回答「抓到的对不对」）。
两者不能互相替代，报告里分开写。

## 1. 标签文件 `labels.jsonl`

每行一个 JSON 对象（骨架由 `scripts/dataset_build.py` 生成）：

```json
{"key": "<候选稳定 key>", "cid": "c001", "layers": ["fieldset"],
 "score": 0.91, "members": ["src/a.ts:3-7:calcTax", "src/b.ts:4-8:calcTax2"],
 "origin": "ai", "member_commits": [{"path": "src/a.ts", "sha": "…", "origin": "ai"}],
 "label": "inconsistent", "note": "同一输入下 8% vs 13%"}
```

- **`label` 是「是否同规则不一致」**，不是「AI 写的」：
  - `inconsistent`：同一条规则多处实现且结果/行为不一致（要处理，正样本）；
  - `consistent`：同规则多处实现但结果一致；
  - `not_fork`：不是同一条规则 / 误报；
  - 空、`null`、`"unknown"`：未标注（不计入 precision 分母）。
- **`origin` 只是分组变量**：`ai` / `human` / `unknown`，来自**提交级**归因
  （候选成员文件最后一次提交是否带 AI 署名 trailer / bot 作者），不做行级 blame。
- **偏差**：有署名 AI 提交只是下界；未署名的 AI 辅助、squash 丢 trailer 都会漏计。

## 2. 指标（`dv eval [--snapshot NAME] [--labels PATH] [--json]`）

- `precision@10/25/50`：快照候选按排序取前 k，`positive / labeled`（只算已标注）；
  同时给 `precision_strict = positive / len(top-k)`（未标注按非正样本处理，保守下界）。
- `ai_fork overridden`：AI 判 `fork` 的候选里，有人工结论且人工改判（verdict 或
  consistent 与 AI 不同）的比例；按层组合（`layers`）与 `score` 分桶
  （`<0.5` / `0.5-0.8` / `>=0.8`）分别统计；`unreviewed_ai_fork` 是还没人复核的堆积。
- `pending_backlog`：`要处理 + 待复核` 数量；`unjudged_ratio`、`stale` 单独列出。
- `by_origin`：按 labels 的 `origin` 分组的已标注正样本比例（AI 期 vs 人类期对照，
  注意归因口径与署名下界偏差）。

`dv eval` 是只读命令：不创建 `.divergence/`、不写任何文件；没有快照或 labels 缺失退出码 2。

## 3. 数据集骨架 `scripts/dataset_build.py`

```bash
python3 scripts/dataset_build.py --repo /path/to/clone --out examples/real/<repo>
```

产物：
- `commits.json`：提交总数、AI 署名提交数/占比、按 trailer 类型的信号计数
  （Copilot / Claude Code / Claude Co-Authored-By / Assisted-by / AI bot 作者）、
  仓库内 AI 规则文件（`AGENTS.md`、`CLAUDE.md`、`.cursor/rules`、
  `.github/copilot-instructions.md`）、分支前缀信号、按年/月分布、
  `ai_active_months` / `ai_span_months` / `can_split_human_ai`。
- `labels.jsonl`：最新快照候选的标注骨架，`label: null`、`note: ""`，`origin` 已按
  成员文件最后提交做提交级归因（`--no-attribution` 可跳过）。

提交级归因的已知局限：只按最后提交分类，无法区分同一提交里 AI 与人类各自改了什么；
不做行级 blame；AI 署名是下界。
