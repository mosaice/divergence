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

## 4. 分层抽样与标注一致性

`scripts/eval_sample.py` 按 **layer 类别**（`both` / `fieldset-only` / `samename-only` /
`other`）× **score 桶**（`<0.5` / `0.5-0.8` / `>=0.8`）× **size 桶**（`2-3` / `4-6` / `7+`）
× **同文件/跨文件** 分层轮转抽样（固定 seed；`--include-top N` 强制纳入排序前 N 条），
输出 `labels.jsonl` 骨架。`dv eval` 的 `by_layers` / `by_score` / `by_size` /
`by_same_file` / `strata` 分别给每层 precision（只看已标注）。

**标注口径（先写规则再标）**：
- `inconsistent`（正样本）：确认是同一业务规则且同一输入下行为/结果不同（必须给出差异）；
- `consistent`：确认是同一规则、行为一致（如完全相同的复制/同体重复）；
- `not_fork`：不是同一规则、并行 API/后端/UI 实现、共享形状或证据不足；
- 空/null/`unknown`：未标注（不计入分母）。
- 第一遍（保守）与第二遍独立规则（如「同名 + 归一化 body 相似度阈值」）分开保存；
  `dv eval --second-labels other.jsonl` 输出 `label_agreement`（一致率 + Cohen's kappa）。
  kappa 低时不得把 0 正样本解释为「没有分叉」，必须先修口径并做独立人工双标。

## 5. 半合成 ground truth（`scripts/synthetic_eval.py`）

从真实仓库索引选函数单元（优先含数字字面量 + 比较/布尔运算的单元），克隆成新文件并做：
`copy`（原名复制）、`const_change`（改名 + 改一个数值常量）、`branch_change`（改名 +
翻转一个比较/布尔运算符），注入临时数据集后跑**完整层 + merge 排序**，检查「原成员 + 克隆」
是否出现在候选前 k 名：输出 `recall_at.10/25/50`（按变体）、`found`（进入任意候选名次）、
`median_rank`、`mutated` 计数。`found` 与 recall@k 的差距区分「没召回」与「召回但排序靠后」。
它是确定正样本的排序回归，不是真实仓库的精度替代。
