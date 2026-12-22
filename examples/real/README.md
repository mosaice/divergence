# 真实仓库验证（负结果 + 排序修复 + 评估升级）

> **结论（重要）**：新评分（`fieldset@4` 符号/字面量分离 + `overlap@4` 证据强度排序）在 6 个真实仓库
> 重跑，**top-50 标注精度仍为 0/300（0%）**；每仓 120 条分层抽样也未确认原生 `inconsistent`。
> **不能宣称高精度**。半合成注入（真实重复组）聚合 recall@10 为 copy 0.729 / const 0.646 /
> branch 0.729（const/branch 达 ≥0.60 目标；copy 0.729 未达 0.80 目标，错误分析：copy 1 条
> not_candidate、12 条 ranked_low；recall@25 0.938、recall@50 0.958）；真实历史修复案例
> `actual` 提交 `5359007d` 被召回但排名 217/1024（见 `actual/historical-case.md`）。
> 本目录是负结果/噪声报告与可复现评估数据；`examples/edge` 只证明能力边界。v1 已按 owner
> 要求删除，无回退。

## 排序修复前后（6 仓汇总）

- before（PR #5 8fa9795）：top-50 0/300；score 饱和 1.0 约 41–50/50；samename-only top-50
  30–80%；saleor 同文件 11 组；半合成（随机 eligible、改名 const/branch）聚合 copy 0.542 /
  const 0.250 / branch 0.313。
- after（本分支）：top-50 samename-only 全 **0**、同文件全 **0**、score 不同取值 **16–42**
  （0 个饱和 1.0）；半合成（真实重复组注入、保留函数名、同函数只改常量/分支）聚合
  **copy 0.729 / const 0.646 / branch 0.729** recall@10，recall@25 0.938/0.938/0.938，recall@50 0.958/0.958/0.958；
  copy 未命中 13 条 = 1 not_candidate + 12 ranked_low（未达 0.80 验收目标，诚实记录）。

| 仓库 | 候选数 | 耗时 / 最大 RSS | top-50 samename-only / 同文件 / score 取值数 | top-50 精度 | 半合成 recall@10/25/50 |
|---|---|---|---|---|---|
| saleor | 854 | 49.89s / 4289.6MB | 0 / 0 / 23 | 0/50 | 0.5 / 0.875 / 0.875 |
| oscar | 605 | 7.76s / 1004.1MB | 0 / 0 / 21 | 0/50 | 0.9167 / 0.9583 / 0.9583 |
| pandera | 489 | 13.05s / 1424.1MB | 0 / 0 / 16 | 0/50 | 0.625 / 0.875 / 1.0 |
| actual | 1024 | 12.64s / 1052.6MB | 0 / 0 / 29 | 0/50 | 0.7917 / 0.9167 / 0.9167 |
| keystone | 236 | 65.81s / 908.5MB | 0 / 0 / 34 | 0/50 | 1.0 / 1.0 / 1.0 |
| refine | 500 | 79.39s / 1457.2MB | 0 / 0 / 42 | 0/50 | 0.375 / 1.0 / 1.0 |

## 分层抽样与标注一致性

- 每仓 120 条（含 top-50 强制纳入），按 layer×score×size×same_file 分层；各层 precision 全 0；
  详细分桶见各仓 `metrics.json` / `eval.json`。
- 50 条跨仓双标（规则化两遍 + 分歧仲裁，见 `consistency/report.json`）：一致
  **44/50**（88.0%），
  kappa **0.359**（阳性率低导致 kappa 偏低；一致率 ≥0.6，分歧
  6 条按规则仲裁）；这是规则化两遍，不是独立人工双标；
  0 正样本仍不能当作仓库没有分叉的证明。
- AI 期 vs 人类期：正样本 0，不比较；署名 AI 提交是下界；未跑真实模型 judge（override null）。

## 可验证示例

- 注入（明确标注 injected）：`actual/injected-case.md`——真实 `isPersistedPath` 同体重复克隆
  改常量 `'/documents'→'/documents-v2'`，排序第 16/1024、score 0.775。
- 历史修复（真实 commit）：`actual/historical-case.md`——提交 `5359007d`（2026-12-08）修 AQL
  `$`/`:` 转义在 `conditionsToAQL`、`evaluateClause` 等多处相似实现的漏改；dv 召回
  `evaluateClause` + `conditionsToAQL` 同组（fieldset 证据 `$gt/$gte/$lt/$lte`），排名 217/1024；
  第三处 `makeTagAqlRegex` 未同组召回（漏召回）。
- demo：`examples/shop` 仍是已确认分叉完整链路（scan → 材料包 → canned judge → 报告文件:行+差异）；
  `examples/edge` 仅能力边界。

## 选样与淘汰（未变）
- 试跑 6 个：saleor、actual、pandera、oscar、keystone、refine；均满足许可/规模/活跃门槛。
- 淘汰/未选：medusa 混合许可且 >500k 行；n8n 非 MIT/Apache/BSD 且 >1M 行；immich/documenso AGPL；
  directus BUSL；vendure GPLv3+商业；payload/vercel-ai/trigger/novu 超规模；beancount/pydantic/
  jsonschema/DRF 规模不足；great-expectations 克隆失败；firefly-iii/maybe 语言不支持。
- 方法局限：规则化两遍不是独立人工双标；署名 AI 提交是下界；历史/注入案例不能替代原生
  inconsistent；参数 `min_shared=2→3/4` 仅给候选数变化（如 saleor 854→601/410），无
  precision/recall 收益证明，未改默认值。
