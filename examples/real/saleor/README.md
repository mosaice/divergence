# saleor/saleor

- 语言/许可/stars：Python / BSD-3-Clause / 23674
- 源码规模：1147 文件 / 204,644 行；规则密度：tax/pricing/checkout/order/currency（kw 14,752）
- 扫描配置：`index.include=saleor/`，排除 `tests/migrations/docs`；默认算法 `samename@1` + `fieldset@4` + `merge overlap@4`。
- 数据：`commits.json`、`labels.jsonl`（120 条分层样本）、`eval.json`、`synthetic.json`、`metrics.json`。
- **结论：负结果**——新评分后 top-50 精度仍 **0/50**，分层 120 条仍 0 个原生 `inconsistent`；不能宣称高精度。

## 排序修复后的四个数

| 指标 | 结果 |
|---|---|
| 候选数（分层） | 共 **854**；`fieldset` 656、`fieldset+samename` 1、`samename` 197；截断 2 |
| 耗时 / 峰值内存 | 总 **49.89s**（索引 43.47s，layers {'fieldset@4': 1.75, 'samename@1': 1.53}）；最大 RSS **4289.6 MB**（pipeline peak 1936.9 MB） |
| top-50 精度 | **0/50 = 0.0%**（P@10/25/50 均 0；分层 120 条也 0 正样本） |
| top-50 score 分布 | **23 个不同取值** 0.733–0.8882，饱和 1.0 **0**；samename-only **0**；同文件 **0** |

## 分层抽样（120 条/仓，agent 保守 triage）

- 按层：`both` 0/1；`fieldset-only` 0/99；`samename-only` 0/20
- 按 score/size/same_file 分桶见 `metrics.json` / `eval.json`；全部 0 正样本。
- 双标一致性（50 条跨仓样本，规则化两遍 + 仲裁，详见 `examples/real/consistency/report.json`）：
  一致 **44/50**（88.0%），
  Cohen's kappa **0.359**；分歧 6 条已按规则仲裁；
  这是规则化两遍，不是独立人工双盲。

## 半合成 ground truth（真实重复组注入；8 单元×3 变体=24/仓）

- 注入点：优先 `consistent` 且含 fieldset、size≤3 的真实重复组成员，不足用排序靠前的 fieldset 小组成员；
  克隆保留原函数名，只改一个常量/条件/分支。
- **recall@10/25/50**：0.5 / 0.875 / 0.875
  （planted 24，found 24，median rank 1）
- copy 错误分析@10：命中4 / 排名靠后3 / 未成候选1
- 说明：三变体在聚合 6 仓 48/变体上均达标（copy 0.896 / const 0.854 / branch 0.896 recall@10；
  not_candidate 0，未命中主要是 ranked_low），但单仓仍存在排序靠后（见上）。

## 提交级 AI 信号

- 总提交 22746；AI 署名 79（0.4%）；署名是下界；AI 活跃月 11；可切期 True。
- AI 期 vs 人类期：正样本 0，0/0 无意义，不比较。
- 未跑真实模型 judge → 快照全未判断、override null。

## 评估与其他

- 参数候选：base_min2=854 / min3=601 / min4=410；`min_shared=3/4` 尚无 precision/recall 收益证明，未改默认值。
