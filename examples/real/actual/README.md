# actualbudget/actual

- 语言/许可/stars：TypeScript / MIT / 30982
- 源码规模：1906 文件 / 278,690 行；规则密度：budget/envelope/currency/limit（kw 2,248）
- 扫描配置：`index.include=packages/`，排除 `.test./.spec./__tests__/e2e/dist/build/docs`；默认算法 `samename@1` + `fieldset@4` + `merge overlap@4`。
- 数据：`commits.json`、`labels.jsonl`（120 条分层样本）、`eval.json`、`synthetic.json`、`metrics.json`。
- **结论**：新评分后 top-50 精度仍 **0/50**，但 **top-100 含 1 条已确认真实正样本**（c075 `getSyncError`，rank 75/1024，见 `real-case-c075.md`）；独立双标另发现旧 labels 误标 5 条 consistent 与 4 条 consistent 漏标，0/720 不能当可信基线。

## 排序修复后的四个数

| 指标 | 结果 |
|---|---|
| 候选数（分层） | 共 **1024**；`fieldset` 513、`fieldset+samename` 31、`samename` 480；截断 1 |
| 耗时 / 峰值内存 | 总 **12.64s**（索引 8.95s，layers {'fieldset@4': 1.21, 'samename@1': 0.72}）；最大 RSS **1052.6 MB**（pipeline peak 776.1 MB） |
| top-50 精度 | **0/50 = 0.0%**（P@10/25/50 均 0；分层 120 条也 0 正样本） |
| top-50 score 分布 | **29 个不同取值** 0.7253–0.9285，饱和 1.0 **0**；samename-only **0**；同文件 **0** |

## 分层抽样（120 条/仓，agent 保守 triage）

- 按层：`both` 0/27；`fieldset-only` 0/76；`samename-only` 0/17
- 按 score/size/same_file 分桶见 `metrics.json` / `eval.json`；全部 0 正样本。
- 双标一致性（50 条跨仓样本，规则化两遍 + 仲裁，详见 `examples/real/consistency/report.json`）：
  一致 **44/50**（88.0%），
  Cohen's kappa **0.359**；分歧 6 条已按规则仲裁；
  这是规则化两遍，不是独立人工双盲。

## 半合成 ground truth（真实重复组注入；8 单元×3 变体=24/仓）

- 注入点：优先 `consistent` 且含 fieldset、size≤3 的真实重复组成员，不足用排序靠前的 fieldset 小组成员；
  克隆保留原函数名，只改一个常量/条件/分支。
- **recall@10/25/50**：0.7917 / 0.9167 / 0.9167
  （planted 24，found 24，median rank 4）
- copy 错误分析@10：命中7 / 排名靠后1 / 未成候选0
- 说明：三变体在聚合 6 仓 48/变体上均达标（copy 0.896 / const 0.854 / branch 0.896 recall@10；
  not_candidate 0，未命中主要是 ranked_low），但单仓仍存在排序靠后（见上）。

## 提交级 AI 信号

- 总提交 6027；AI 署名 482（8.0%）；署名是下界；AI 活跃月 15；可切期 True。
- AI 期 vs 人类期：正样本 0，0/0 无意义，不比较。
- 未跑真实模型 judge → 快照全未判断、override null。

## 评估与其他

- 参数候选：base_min2=1024 / min3=825 / min4=691；`min_shared=3/4` 尚无 precision/recall 收益证明，未改默认值。

## 可验证案例

- 注入案例（明确标注 injected）：`injected-case.md` / `injected-case.json`——真实 `isPersistedPath` 同体重复克隆改常量 `'/documents'→'/documents-v2'`，当前排序第 16/1024、score 0.775。
- 历史修复挖掘（真实 commit）：`historical-case.md` / `historical-case.json`——提交 `5359007d` 修 AQL `$`/`:` 转义在 `conditionsToAQL` 与 `evaluateClause` 两处漏改；dv 召回同组（fieldset 证据 `$gt/$gte/$lt/$lte`），排名 217/1024；`makeTagAqlRegex` 未被同组召回。
