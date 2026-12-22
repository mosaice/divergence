# 6 仓 top-10 独立双标（60 条）

- 流程：两个互不通气、未读旧 labels 的独立 pi 会话（Orca workers `ctx_3f41ae90df82` = A、
  `ctx_18bf1a33e47b` = B）按 `RULES.md`（含 R-A/R-B/R-C）各自读全部成员源码标注 60 条 top-10，
  本会话再按 rules 仲裁分歧（10 条）。
- A：inconsistent 12 / consistent 23 / not_fork 25；B：16 / 24 / 20；一致 50/60 = **83.33%**，
  Cohen's kappa = **0.7453**；仲裁后：**inconsistent 13 / consistent 21 / not_fork 26 / unsure 0**。
- 覆盖：6 仓 top-10 共 60 条全部有独立双标标签（覆盖率 60/60 = 100%）。
- 正式 top-10 precision = **13/60 = 21.67%**（每仓：saleor 2/10、oscar 1/10、pandera 4/10、
  actual 4/10、keystone 1/10、refine 1/10）；95% Wilson 区间约 13.2%–33.6%（上界 33.6%）。
- 重标冲突 1 条：pandera c005 `add_missing_columns`（旧 independent50 判 not_fork；本轮 A/B 均判
  inconsistent，具体为 pandas 立即首错 SchemaError vs narwhals 汇总 SchemaErrors / default 判定差异），
  以本轮双标为准并覆盖 labels.jsonl。
- 与独立 50 条合并后，各仓 `labels.jsonl` 为当前快照的独立双标标签；`labels.jsonl` 中其余候选仍未标注。
- **非 human double-blind**：标注者是独立 agent 会话，需人类复核。
- `adjudicated.jsonl` 每行含 `repo/rank/cid/key/label/a/b/src/note`，`src=agreed|arbitrated`。
