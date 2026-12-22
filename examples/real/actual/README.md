# actualbudget/actual

- 语言：TypeScript；许可：MIT；stars：30982
- 源码规模（试跑统计口径）：1906 文件 / 278,690 行（排除 tests/docs）
- 规则密度：budget/envelope/currency/limit（kw 2,248，路径命中 13）
- 扫描配置：`adapter=scip-typescript`，`index.include=packages/`，排除 `.test./.spec./__tests__/e2e/dist/build/docs`；默认算法（`samename@1` + `fieldset@2` + `merge overlap@3`）。
- 数据文件：`commits.json`（提交级 AI/人类分布）、`labels.jsonl`（top-50 抽样标注）、`metrics.json`（机器可读汇总）。

## 四个数

| 指标 | 结果 |
|---|---|
| 候选数（分层） | 共 **839**；`fieldset` 328、`fieldset+samename` 25、`samename` 486；截断候选 1 |
| 耗时 / 峰值内存 | 总 **12.42s**（索引 8.95s，layers {'fieldset@2': 1.07, 'samename@1': 0.71}）；`/usr/bin/time -l` 最大 RSS **1052.6 MB**（pipeline 内 peak 775.0 MB） |
| top-50 抽样精度 | **0/50 = 0.0%**（P@10/P@25/P@50 均 0.0；conservative agent triage，见下） |
| AI 期 vs 人类期正样本比例 | 候选提交级归因：ai 440 / human 399；top-50 已标注：`ai` 0/20 = 0.0%；`human` 0/30 = 0.0% |

## 提交级 AI 信号

- 总提交 6027；AI 署名 **482（8.0%）**；署名下界。
- 信号计数：`{'ai_bot_author': 0, 'assisted_by': 15, 'claude_coauthor': 435, 'claude_code': 2, 'copilot': 47}`；AI 活跃月份 15；可切人类期/AI 期：**True**。
- 仓库内 AI 规则文件：['.cursor/rules', 'AGENTS.md', 'CLAUDE.md']；分支前缀信号：['origin/claude/adoring-newton-vd5s6m', 'origin/claude/affectionate-cannon-y0kc82', 'origin/claude/animation-removal-alternative-2etfh1', 'origin/claude/api-consumer-verification-kfz1K', 'origin/claude/auto-close-prs-no-profile-pic-mjqpsy', 'origin/claude/bold-faraday-xncprq', 'origin/claude/budget-version-migration-compat-151jlr', 'origin/claude/dependabot-findings-m9pgmb', 'origin/claude/determined-feynman-st1y9z', 'origin/claude/fervent-keller-s6f2fq', 'origin/claude/fix-docker-build-error-WMfed', 'origin/claude/fix-issue-7410-LLLQ4', 'origin/claude/fix-issue-7667-DPXi3', 'origin/claude/fix-typescript-build-error-JPtZ5', 'origin/claude/github-issue-7988-5A5ly', 'origin/claude/great-mayer-KRvOk', 'origin/claude/intelligent-heisenberg-BSHJq', 'origin/claude/issue-8401-regression-test-9nw9l3', 'origin/claude/jolly-brown-c4ds2r', 'origin/claude/kind-euler-LVG3K', 'origin/claude/kind-mendel-btnsug', 'origin/claude/laughing-shannon-nw3jdz', 'origin/claude/llm-compatible-release-notes-t20Nr', 'origin/claude/lucid-franklin-eduy1k', 'origin/claude/lucid-ritchie-sfykot', 'origin/claude/mac-app-ios-publish-zjs1lz', 'origin/claude/mobile-performance-ideas-G9PAO', 'origin/claude/modernize-transactions-tanstack-orgrze', 'origin/claude/netlify-preview-comments-consolidate-9XPYa', 'origin/claude/pensive-dijkstra-7DYui', 'origin/claude/plan-ci-secure-context-OtEe1', 'origin/claude/pr-8027-review-feedback-mELuO', 'origin/claude/pr-8519-regression-testing-fhvrrh', 'origin/claude/project-thread-d5gpsw', 'origin/claude/quirky-cerf-v5qck7', 'origin/claude/react-native-ios-compilation-fcJh5', 'origin/claude/react-table-library-research-afx83z', 'origin/claude/relaxed-shannon-jusywa', 'origin/claude/serene-goldberg-58xv0', 'origin/claude/server-app-version-mismatch-HTCGv', 'origin/claude/sweet-albattani-7nseio', 'origin/claude/translation-download-refactor-jFRsO', 'origin/claude/verify-migration-guardrails-i82c8m', 'origin/claude/vigilant-tesla-aiiyos', 'origin/claude/wizardly-einstein-vi2wce', 'origin/claude/worker-error-serialization-9iqtl7', 'origin/claude/zealous-wozniak-e5pO0', 'origin/copilot/add-repository-configs-to-packages', 'origin/copilot/fix-failing-github-actions-job', 'origin/copilot/fix-failing-github-actions-job-compare', 'origin/copilot/sub-pr-6140', 'origin/cursor/resolve-pr-7449-ee11', 'origin/cursor/transaction-table-rewrite-f077']。
- 首次/最近 AI 提交：2025-05-12T09:18:29+01:00 / 2026-12-21T22:41:16Z。

## 评估与噪声

- top-50 标注口径（保守）：**只有能从材料包/源码确认「同规则且行为不一致」才记 `inconsistent`**；成员源码归一化后完全相同记 `consistent`；共享形状、并行 API、跨包 UI/后端实现或无法确认的记 `not_fork`。本文件是 **agent 辅助抽样复核，不是独立人工双盲标注**。
- 结果：top-50 没有确认到 `inconsistent` 正样本（`consistent` 数量见 labels）；候选以同名类/函数（如 ORM model vs GraphQL type）、跨后端/跨 UI 包的并行实现、同文件共享形状为主。
- 按试跑淘汰规则（top-50「要处理」<5 条即 <10% 淘汰），本仓库**未通过精度门槛**，只作为真实噪声/压力数据，不能当作高精度样板。
- AI 改判率 / 待复核堆积：未运行真实模型 judge（没有配置模型端点，且本轮不做真模型端到端），快照候选全部 `未判断`（`unjudged_ratio=1.0`），`ai_fork=0`，override rate 不适用（`null`）；这是未验证项。
- 参数对比（候选数）：`base_min2=839 / min3=706 / min4=620`。`min_shared=3` 可减少约 25–40% 噪声候选，但尚未在标注集上证明提升 precision；建议作为大仓库起步配置并人工复核。
