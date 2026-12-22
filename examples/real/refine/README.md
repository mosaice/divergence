# refinedev/refine

- 语言：TypeScript；许可：MIT；stars：36160
- 源码规模（试跑统计口径）：1997 文件 / 213,647 行（排除 tests/docs）
- 规则密度：CRUD/auth/filter/access（kw 933，路径命中 18）
- 扫描配置：`adapter=scip-typescript`，`index.include=packages/`，排除 `.test./.spec./__tests__/e2e/dist/build/docs`；默认算法（`samename@1` + `fieldset@2` + `merge overlap@3`）。
- 数据文件：`commits.json`（提交级 AI/人类分布）、`labels.jsonl`（top-50 抽样标注）、`metrics.json`（机器可读汇总）。

## 四个数

| 指标 | 结果 |
|---|---|
| 候选数（分层） | 共 **407**；`fieldset` 125、`fieldset+samename` 27、`samename` 255；截断候选 0 |
| 耗时 / 峰值内存 | 总 **79.76s**（索引 77.3s，layers {'fieldset@2': 0.86, 'samename@1': 0.56}）；`/usr/bin/time -l` 最大 RSS **1457.2 MB**（pipeline 内 peak 455.8 MB） |
| top-50 抽样精度 | **0/50 = 0.0%**（P@10/P@25/P@50 均 0.0；conservative agent triage，见下） |
| AI 期 vs 人类期正样本比例 | 候选提交级归因：ai 5 / human 402；top-50 已标注：`ai` 0/1 = 0.0%；`human` 0/49 = 0.0% |

## 提交级 AI 信号

- 总提交 7607；AI 署名 **2（0.0%）**；署名下界。
- 信号计数：`{'ai_bot_author': 0, 'assisted_by': 0, 'claude_coauthor': 2, 'claude_code': 1, 'copilot': 0}`；AI 活跃月份 2；可切人类期/AI 期：**False**。
- 仓库内 AI 规则文件：无；分支前缀信号：无（克隆未拉远端分支）。
- 首次/最近 AI 提交：2025-08-26T16:43:23+03:00 / 2026-06-05T10:48:27+05:30。

## 评估与噪声

- top-50 标注口径（保守）：**只有能从材料包/源码确认「同规则且行为不一致」才记 `inconsistent`**；成员源码归一化后完全相同记 `consistent`；共享形状、并行 API、跨包 UI/后端实现或无法确认的记 `not_fork`。本文件是 **agent 辅助抽样复核，不是独立人工双盲标注**。
- 结果：top-50 没有确认到 `inconsistent` 正样本（`consistent` 数量见 labels）；候选以同名类/函数（如 ORM model vs GraphQL type）、跨后端/跨 UI 包的并行实现、同文件共享形状为主。
- 按试跑淘汰规则（top-50「要处理」<5 条即 <10% 淘汰），本仓库**未通过精度门槛**，只作为真实噪声/压力数据，不能当作高精度样板。
- AI 改判率 / 待复核堆积：未运行真实模型 judge（没有配置模型端点，且本轮不做真模型端到端），快照候选全部 `未判断`（`unjudged_ratio=1.0`），`ai_fork=0`，override rate 不适用（`null`）；这是未验证项。
- 参数对比（候选数）：`base_min2=407 / min3=359 / min4=336`。`min_shared=3` 可减少约 25–40% 噪声候选，但尚未在标注集上证明提升 precision；建议作为大仓库起步配置并人工复核。
