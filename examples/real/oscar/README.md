# django-oscar/django-oscar

- 语言：Python；许可：BSD-3-Clause；stars：6637
- 源码规模（试跑统计口径）：339 文件 / 40,546 行（排除 tests/docs）
- 规则密度：ecommerce pricing/offer/tax/shipping（kw 1,560，路径命中 3）
- 扫描配置：`adapter=scip-python`，`index.include=src/oscar/`，排除 `tests/docs/migrations`；默认算法（`samename@1` + `fieldset@3` + `merge overlap@3`）。
- 数据文件：`commits.json`、`labels.jsonl`（120 条分层样本）、`labels_pass2.jsonl`（top-50 第二遍标注）、`eval.json`、`synthetic.json`、`metrics.json`。
- **结论：负结果**——修排序后 top-50 精度仍为 **0/50**，分层 120 条也无确认 `inconsistent` 正样本；不能宣称高精度。

## 排序修复后的四个数

| 指标 | 结果 |
|---|---|
| 候选数（分层） | 共 **449**（修排序前 451）；`fieldset` 168、`samename` 281；截断 0 |
| 耗时 / 峰值内存 | 总 **7.74s**（索引 6.92s，layers {'fieldset@3': 0.23, 'samename@1': 0.15}）；`/usr/bin/time -l` 最大 RSS **1004.1 MB**（pipeline peak 176.8 MB） |
| top-50 精度 | **0/50 = 0.0%**（P@10/P@25/P@50 均 0.0；分层 120 条也 0 正样本） |
| top-50 score 分布 | **42 个不同取值**，范围 0.3243–0.8208，饱和 1.0 数量 **0**；samename-only **0**，同文件 **7** |

排序验收：samename-only 0（通过）；同文件 0–7（通过，oscar 因跨文件 fieldset 候选耗尽后补入 7 组）；score 不同取值 16–46（通过）。

## 分层抽样（120 条/仓，agent 保守 triage）

- 按层 precision：`fieldset-only` 0/75 (0%)；`samename-only` 0/45 (0%)
- 按 score 桶：`0.5-0.8` 0/56；`<0.5` 0/52；`>=0.8` 0/12
- 按同文件/跨文件：`cross_file` 0/88；`same_file` 0/32
- 全部层均 0 正样本；`consistent` 数见 `labels.jsonl`。
- 标注一致性（top-50 第二遍独立规则：同名且归一化 body 相似度 ≥0.85）：一致 **49/50**（98.0%），**Cohen's kappa = 0.6575**。
- 口径与局限：第一遍是 agent 保守 triage（完全相同 body→consistent，其余 not_fork）；第二遍是规则化复核，不是独立人工双盲；**kappa 在 0.17–0.67 之间，pandera/actual 偏低，说明 0 正样本结论不能当作已确认无分叉**，需要按 `docs/eval.md` 的规则做人工双标。

## 半合成 ground truth（真实函数单元 + 注入克隆）

- 从真实函数单元选含数字/分支的样本（8 个/仓 × copy/const_change/branch_change = 24 个植入），注入临时数据集并跑完整层 + merge 排序：
  - **recall@10 = 0.875，recall@25 = 0.875，recall@50 = 0.875**；
  - `found`（进入任意候选位置）= **21/24**，median rank = **4**；变异生效：`{'branch_change': 8, 'const_change': 8, 'copy': 8}`。
- 说明：`found` 与 recall@k 的差距同时暴露「没召回」和「召回了但排序靠后」；样本量小（24/仓），不是统计保证。

## 提交级 AI 信号

- 总提交 9270；AI 署名 **1（0.0%）**；署名是下界。
- 信号：`{'ai_bot_author': 0, 'assisted_by': 0, 'claude_coauthor': 1, 'claude_code': 0, 'copilot': 0}`；AI 活跃月 1；可切人类/AI 期：**False**。
- 规则文件：无；分支前缀：无（未拉远端分支）。
- **AI 期 vs 人类期正样本比例：不报告**——正样本为 0，0/0 无意义；等有正样本后再比较。

## 评估与其他

- 未跑真实模型 judge（按 owner 决定不做真模型端到端）→ 快照全部 `未判断`（`unjudged_ratio=1.0`），`ai_fork=0`，override rate `null`。
- 参数对比（候选数）：`base_min2=449 / min3=337 / min4=312`。`min_shared=3/4` 尚无 precision/recall 数据证明收益，只作为候选建议，未改默认值。
