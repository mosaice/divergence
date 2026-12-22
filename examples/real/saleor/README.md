# saleor/saleor

- 语言：Python；许可：BSD-3-Clause；stars：23674
- 源码规模（试跑统计口径）：1147 文件 / 204,644 行（排除 tests/migrations/docs）
- 规则密度：tax/pricing/checkout/order/currency 规则密度高（kw 14,752，路径命中 144）
- 扫描配置：`adapter=scip-python`，`index.include=saleor/`，排除 `tests/migrations/docs/__pycache__`；默认算法（`samename@1` + `fieldset@2` + `merge overlap@3`）。
- 数据文件：`commits.json`（提交级 AI/人类分布）、`labels.jsonl`（top-50 抽样标注）、`metrics.json`（机器可读汇总）。

## 四个数

| 指标 | 结果 |
|---|---|
| 候选数（分层） | 共 **665**；`fieldset` 467、`fieldset+samename` 1、`samename` 197；截断候选 2 |
| 耗时 / 峰值内存 | 总 **49.89s**（索引 43.47s，layers {'fieldset@2': 1.77, 'samename@1': 1.55}）；`/usr/bin/time -l` 最大 RSS **4289.6 MB**（pipeline 内 peak 1930.4 MB） |
| top-50 抽样精度 | **0/50 = 0.0%**（P@10/P@25/P@50 均 0.0；conservative agent triage，见下） |
| AI 期 vs 人类期正样本比例 | 候选提交级归因：ai 278 / human 387；top-50 已标注：`ai` 0/27 = 0.0%；`human` 0/23 = 0.0% |

## 提交级 AI 信号

- 总提交 22746；AI 署名 **79（0.4%）**；署名下界。
- 信号计数：`{'ai_bot_author': 0, 'assisted_by': 0, 'claude_coauthor': 78, 'claude_code': 0, 'copilot': 1}`；AI 活跃月份 11；可切人类期/AI 期：**True**。
- 仓库内 AI 规则文件：['AGENTS.md', 'CLAUDE.md']；分支前缀信号：无（克隆未拉远端分支）。
- 首次/最近 AI 提交：2025-07-31T08:17:20+02:00 / 2026-12-11T15:23:53+01:00。

## 评估与噪声

- top-50 标注口径（保守）：**只有能从材料包/源码确认「同规则且行为不一致」才记 `inconsistent`**；成员源码归一化后完全相同记 `consistent`；共享形状、并行 API、跨包 UI/后端实现或无法确认的记 `not_fork`。本文件是 **agent 辅助抽样复核，不是独立人工双盲标注**。
- 结果：top-50 没有确认到 `inconsistent` 正样本（`consistent` 数量见 labels）；候选以同名类/函数（如 ORM model vs GraphQL type）、跨后端/跨 UI 包的并行实现、同文件共享形状为主。
- 按试跑淘汰规则（top-50「要处理」<5 条即 <10% 淘汰），本仓库**未通过精度门槛**，只作为真实噪声/压力数据，不能当作高精度样板。
- AI 改判率 / 待复核堆积：未运行真实模型 judge（没有配置模型端点，且本轮不做真模型端到端），快照候选全部 `未判断`（`unjudged_ratio=1.0`），`ai_fork=0`，override rate 不适用（`null`）；这是未验证项。
- 参数对比（候选数）：`base_min2=665 / min3=426 / min4=340`。`min_shared=3` 可减少约 25–40% 噪声候选，但尚未在标注集上证明提升 precision；建议作为大仓库起步配置并人工复核。
