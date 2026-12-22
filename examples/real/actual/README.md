# actualbudget/actual

- 语言：TypeScript；许可：MIT；stars：30982
- 源码规模（试跑统计口径）：1906 文件 / 278,690 行（排除 tests/docs）
- 规则密度：budget/envelope/currency/limit（kw 2,248，路径命中 13）
- 扫描配置：`adapter=scip-typescript`，`index.include=packages/`，排除 `.test./.spec./__tests__/e2e/dist/build/docs`；默认算法（`samename@1` + `fieldset@3` + `merge overlap@3`）。
- 数据文件：`commits.json`、`labels.jsonl`（120 条分层样本）、`labels_pass2.jsonl`（top-50 第二遍标注）、`eval.json`、`synthetic.json`、`metrics.json`。
- **结论：负结果**——修排序后 top-50 精度仍为 **0/50**，分层 120 条也无确认 `inconsistent` 正样本；不能宣称高精度。

## 排序修复后的四个数

| 指标 | 结果 |
|---|---|
| 候选数（分层） | 共 **836**（修排序前 839）；`fieldset` 325、`fieldset+samename` 27、`samename` 484；截断 1 |
| 耗时 / 峰值内存 | 总 **12.76s**（索引 8.95s，layers {'fieldset@3': 1.26, 'samename@1': 0.77}）；`/usr/bin/time -l` 最大 RSS **1052.6 MB**（pipeline peak 775.2 MB） |
| top-50 精度 | **0/50 = 0.0%**（P@10/P@25/P@50 均 0.0；分层 120 条也 0 正样本） |
| top-50 score 分布 | **33 个不同取值**，范围 0.3751–0.9357，饱和 1.0 数量 **0**；samename-only **0**，同文件 **0** |

排序验收：samename-only 0（通过）；同文件 0–7（通过，oscar 因跨文件 fieldset 候选耗尽后补入 7 组）；score 不同取值 16–46（通过）。

## 分层抽样（120 条/仓，agent 保守 triage）

- 按层 precision：`both` 0/27 (0%)；`fieldset-only` 0/68 (0%)；`samename-only` 0/25 (0%)
- 按 score 桶：`0.5-0.8` 0/58；`<0.5` 0/30；`>=0.8` 0/32
- 按同文件/跨文件：`cross_file` 0/98；`same_file` 0/22
- 全部层均 0 正样本；`consistent` 数见 `labels.jsonl`。
- 标注一致性（top-50 第二遍独立规则：同名且归一化 body 相似度 ≥0.85）：一致 **40/50**（80.0%），**Cohen's kappa = 0.3075**。
- 口径与局限：第一遍是 agent 保守 triage（完全相同 body→consistent，其余 not_fork）；第二遍是规则化复核，不是独立人工双盲；**kappa 在 0.17–0.67 之间，pandera/actual 偏低，说明 0 正样本结论不能当作已确认无分叉**，需要按 `docs/eval.md` 的规则做人工双标。

## 半合成 ground truth（真实函数单元 + 注入克隆）

- 从真实函数单元选含数字/分支的样本（8 个/仓 × copy/const_change/branch_change = 24 个植入），注入临时数据集并跑完整层 + merge 排序：
  - **recall@10 = 0.1667，recall@25 = 0.1667，recall@50 = 0.4167**；
  - `found`（进入任意候选位置）= **16/24**，median rank = **37**；变异生效：`{'branch_change': 8, 'const_change': 8, 'copy': 8}`。
- 说明：`found` 与 recall@k 的差距同时暴露「没召回」和「召回了但排序靠后」；样本量小（24/仓），不是统计保证。

## 提交级 AI 信号

- 总提交 6027；AI 署名 **482（8.0%）**；署名是下界。
- 信号：`{'ai_bot_author': 0, 'assisted_by': 15, 'claude_coauthor': 435, 'claude_code': 2, 'copilot': 47}`；AI 活跃月 15；可切人类/AI 期：**True**。
- 规则文件：['.cursor/rules', 'AGENTS.md', 'CLAUDE.md']；分支前缀：['origin/claude/adoring-newton-vd5s6m', 'origin/claude/affectionate-cannon-y0kc82', 'origin/claude/animation-removal-alternative-2etfh1', 'origin/claude/api-consumer-verification-kfz1K', 'origin/claude/auto-close-prs-no-profile-pic-mjqpsy', 'origin/claude/bold-faraday-xncprq', 'origin/claude/budget-version-migration-compat-151jlr', 'origin/claude/dependabot-findings-m9pgmb', 'origin/claude/determined-feynman-st1y9z', 'origin/claude/fervent-keller-s6f2fq', 'origin/claude/fix-docker-build-error-WMfed', 'origin/claude/fix-issue-7410-LLLQ4', 'origin/claude/fix-issue-7667-DPXi3', 'origin/claude/fix-typescript-build-error-JPtZ5', 'origin/claude/github-issue-7988-5A5ly', 'origin/claude/great-mayer-KRvOk', 'origin/claude/intelligent-heisenberg-BSHJq', 'origin/claude/issue-8401-regression-test-9nw9l3', 'origin/claude/jolly-brown-c4ds2r', 'origin/claude/kind-euler-LVG3K', 'origin/claude/kind-mendel-btnsug', 'origin/claude/laughing-shannon-nw3jdz', 'origin/claude/llm-compatible-release-notes-t20Nr', 'origin/claude/lucid-franklin-eduy1k', 'origin/claude/lucid-ritchie-sfykot', 'origin/claude/mac-app-ios-publish-zjs1lz', 'origin/claude/mobile-performance-ideas-G9PAO', 'origin/claude/modernize-transactions-tanstack-orgrze', 'origin/claude/netlify-preview-comments-consolidate-9XPYa', 'origin/claude/pensive-dijkstra-7DYui', 'origin/claude/plan-ci-secure-context-OtEe1', 'origin/claude/pr-8027-review-feedback-mELuO', 'origin/claude/pr-8519-regression-testing-fhvrrh', 'origin/claude/project-thread-d5gpsw', 'origin/claude/quirky-cerf-v5qck7', 'origin/claude/react-native-ios-compilation-fcJh5', 'origin/claude/react-table-library-research-afx83z', 'origin/claude/relaxed-shannon-jusywa', 'origin/claude/serene-goldberg-58xv0', 'origin/claude/server-app-version-mismatch-HTCGv', 'origin/claude/sweet-albattani-7nseio', 'origin/claude/translation-download-refactor-jFRsO', 'origin/claude/verify-migration-guardrails-i82c8m', 'origin/claude/vigilant-tesla-aiiyos', 'origin/claude/wizardly-einstein-vi2wce', 'origin/claude/worker-error-serialization-9iqtl7', 'origin/claude/zealous-wozniak-e5pO0', 'origin/copilot/add-repository-configs-to-packages', 'origin/copilot/fix-failing-github-actions-job', 'origin/copilot/fix-failing-github-actions-job-compare', 'origin/copilot/sub-pr-6140', 'origin/cursor/resolve-pr-7449-ee11', 'origin/cursor/transaction-table-rewrite-f077']。
- **AI 期 vs 人类期正样本比例：不报告**——正样本为 0，0/0 无意义；等有正样本后再比较。

## 评估与其他

- 未跑真实模型 judge（按 owner 决定不做真模型端到端）→ 快照全部 `未判断`（`unjudged_ratio=1.0`），`ai_fork=0`，override rate `null`。
- 参数对比（候选数）：`base_min2=836 / min3=705 / min4=620`。`min_shared=3/4` 尚无 precision/recall 数据证明收益，只作为候选建议，未改默认值。

## 可验证注入示例（真实代码）

见 [`injected-case.md`](injected-case.md)：在真实 `actual` 仓库的 `isPersistedPath` 同体重复对上注入一份改了常量的克隆（`'/documents'` → `'/documents-v2'`），merge 排序第 **9** 名（共 836 候选，recall@10 命中），`fieldset+samename`，score 0.775，证据 `fields:customPersistedRoot; literals:str:/documents`；输入 `/documents/x` 原实现 true、注入克隆 false。可人工独立核对。
