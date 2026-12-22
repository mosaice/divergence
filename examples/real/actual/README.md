# actualbudget/actual

- 语言/许可/stars：TypeScript / MIT / 30982
- 源码规模：1906 文件 / 278,690 行；规则密度：budget/envelope/currency/limit（kw 2,248）
- 扫描配置：`index.include=packages/`，排除 `.test./.spec./__tests__/e2e/dist/build/docs`；默认算法 `samename@1` + `fieldset@4` + `merge overlap@5`。
- 数据：`commits.json`、`labels.jsonl`（独立双标 50 子集 + top-10 双标，共 18 条）、`eval.json`、`synthetic.json`、`metrics.json`。
- **结论（历史评估摘要）**：top-10 独立双标（60 条全量跨 6 仓）中 actual 为 **4/10 inconsistent**（正式 precision@10 21.67% 的一部分）。c075 `getSyncError`（rank 75/1024，见 `real-case-c075.md`）在 top-100 内但未进 top-10；独立双标 50 样本 1/50 inconsistent 即 c075。

## 排序修复后的四个数

| 指标 | 结果 |
|---|---|
| 候选数（分层） | 共 **1024**；`fieldset` 513、`fieldset+samename` 31、`samename` 480；截断 1 |
| 耗时 / 峰值内存 | 总 **12.64s**（索引 8.95s，layers {'fieldset@4': 1.21, 'samename@1': 0.72}）；最大 RSS **1052.6 MB**（pipeline peak 776.1 MB） |
| top-10 独立双标 | **4/10 = 40%**（6 仓合计 13/60 = 21.67%，95% Wilson 上界 33.62%；labels 覆盖 60/60=100%） |
| top-50 score 分布 | **29 个不同取值** 0.7253–0.9285，饱和 1.0 **0**；samename-only **0**；同文件 **0** |

## 标签与评估（legacy 降级 + 独立双标 top-10）

- 旧 120 条分层单 agent 样本已从主分支清理（历史留 git），不再作可信基线。
- 当前 `labels.jsonl`：独立双标 50 样本（含 c075）中 actual 8 条 + top-10 双标 10 条（去重后 18 条）；
  `eval.json` / `metrics.json["eval"]` 已按新 labels 重算（precision@10 = 4/10，覆盖率 10/10）。
- `examples/real/consistency/top10/`：两个独立 agent 会话双标（非 human double-blind）+ 仲裁；
  6 仓一致率 50/60=83.33%、kappa 0.7453。

## 半合成 ground truth（真实重复组注入；8 单元×3 变体=24/仓）

- 注入点：优先 `consistent` 且含 fieldset、size≤3 的真实重复组成员，不足用排序靠前的 fieldset 小组成员；
  克隆保留原函数名，只改一个常量/条件/分支。
- **recall@10/25/50**：0.7917 / 0.9167 / 0.9167
  （planted 24，found 24，median rank 4）
- copy 错误分析@10：命中7 / 排名靠后1 / 未成候选0
- 说明：6 仓聚合（48/变体）实际为 **copy 0.729 / const 0.646 / branch 0.729** recall@10
  （recall@25 0.938，recall@50 0.958；copy 未达 0.80 门槛：1 条 not_candidate + 12 条 ranked_low）。

## 提交级 AI 信号

- 总提交 6027；AI 署名 482（8.0%）；署名是下界；AI 活跃月 15；可切期 True。
- 当前 `labels.jsonl` 含 **5 条 inconsistent** 正样本（top-10 中 4 条 + c075）；样本量小且署名 AI 提交是下界，暂不做 AI 期 vs 人类期统计比较。
- judge 参照校准（106 条含本仓）：top-10 inconsistent 一筛 precision 75.0% / recall 92.3%，但负样本样本过度判 fork（29.6%）→ 仅作一筛/待复核入口，非终审；c075 判 fork/no/high。
- 旧例子说明：`metrics.json` 的 `consistency_50` 是 legacy 单 agent 两遍规则化标注，已由独立双标 top10/50 取代。

## 评估与其他

- 参数候选：base_min2=1024 / min3=825 / min4=691；`min_shared=3/4` 尚无 precision/recall 收益证明，未改默认值。

## 可验证案例

- 注入案例（明确标注 injected）：`injected-case.md` / `injected-case.json`——真实 `isPersistedPath` 同体重复克隆改常量 `'/documents'→'/documents-v2'`，当前排序第 16/1024、score 0.775。
- 历史修复挖掘（真实 commit）：`historical-case.md` / `historical-case.json`——提交 `5359007d` 修 AQL `$`/`:` 转义在 `conditionsToAQL` 与 `evaluateClause` 两处漏改；dv 召回同组（fieldset 证据 `$gt/$gte/$lt/$lte`），排名 218/1024；`makeTagAqlRegex` 未被同组召回。
