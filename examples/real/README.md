# 真实仓库验证（负结果报告 + 排序修复 + 评估升级）
> **结论（重要）**：排序修复后的默认算法（`fieldset@3` + `overlap@3`）在 6 个真实仓库上
> 重跑，**top-50 标注精度仍为 0/300（0%）**；分层抽样 120 条/仓也未确认到原生
> `inconsistent` 正样本。**不能宣称高精度**。本目录是负结果/噪声报告与可复现评估数据；
> `examples/edge` 只证明算法能力边界（同文件/字面量/complete-link/截断/name_sim），
> 不代表真实精度。v1 已按 owner 要求删除，无回退。
## 1. 选样与淘汰
选样硬门槛：TS/JS 优先、Python 次之；源码 100–3000 文件 / 3 万–50 万行；
MIT / Apache-2.0 / BSD；近 6 月活跃、stars ≥1k；领域规则密度优先；
排除 awesome/教程/生成代码/纯 UI/纯 SDK 包装/> 200 万行 monorepo。

| 仓库 | 语言/许可 | 源码规模 | 提交级 AI 署名 |
|---|---|---|---|
| saleor/saleor | Python / BSD-3 | 1147 文件 / 204.6k 行 | 79 / 22746（0.4%，11 月，可切期） |
| actualbudget/actual | TS / MIT | 1906 / 278.7k | 482 / 6027（8.0%，15 月，可切期） |
| pandera-dev/pandera | Python / MIT | 293 / 66.9k | 78 / 1357（5.8%，13 月，可切期） |
| django-oscar/django-oscar | Python / BSD-3 | 339 / 40.5k | 1 / 9270（0.0%） |
| keystonejs/keystone | TS / MIT | 286 / 43.7k | 2 / 8450（0.0%） |
| refinedev/refine | TS / MIT | 1997 / 213.6k | 2 / 7607（0.0%） |

淘汰/未入选原因：`medusajs/medusa` MIT+Enterprise 混合许可且 >500k 行；
`n8n-io/n8n` Sustainable Use/fair-code 且 >1M 行；`immich`/`documenso` AGPL；
`directus` BUSL；`vendure` GPLv3+商业双许可；`payload` 4834 文件/490k 行超文件数；
`vercel/ai` 3295 文件/511k 行双超；`trigger.dev` 4338/930k 行；`novu` 9065/1.05M 行且混合许可；
`beancount` 22k 行、`pydantic` 核心包 55 文件/29.9k 行、`jsonschema`、`DRF` 规模不足；
`great-expectations` 克隆网络失败；`firefly-iii`(PHP)/`maybe`(Ruby) 不支持。
## 2. 修排序：before / after 验收
改动（`fieldset@3` + `overlap@3`）：
- fieldset score 改为非饱和：`0.45*weighted_jaccard + 0.45*(shared/(shared+2)) + 0.1*(有共享字面量)`；
  group extra 带 `shared/idf/has_literals`。
- merge 排序：evidence tier（`fieldset∩samename` > `fieldset` > 其它；仅 samename 降后）→
  跨文件优先（同文件组降权）→ 证据分 → 是否含字面量 → 来源内归一化 → `size` 升序（小组优先）
  → 成员串；候选 `extra` 标 `same_file/has_literals/strength`；候选 `score` = 证据强度。
- 验收目标：top-50 中 samename-only ≈ 0、同文件组降到可解释范围、score 出现 >5 个不同取值。

修排序前（评审实测）：6 仓 top-50 精度 **0/300**；score 饱和 1.0 分别 50/50、50/50、50/50、
47/50、41/50（pandera 未列）；samename-only：saleor 21、oscar 41、keystone 36、refine 14；
saleor 同文件 11 组。

修排序后（6 仓重跑，全量指标见下表）：

| 仓库 | 候选数（分层） | 耗时 / 最大 RSS | top-50 samename-only / 同文件 / score 不同取值（饱和 1.0） | top-50 精度 | 分层 120 条精度 | 半合成 recall@10/25/50（found） | 标注一致率 / kappa |
|---|---|---|---|---|---|---|---|
| saleor | 656（fieldset 458 / fieldset+samename 1 / samename 197） | 50.45s / 4289.6 MB | 0 / 0 / 30（饱和 0） | 0/50 | 0/120 | 0.2917 / 0.5833 / 0.7083（found 17/24） | 92% / κ=0.6721 |
| oscar | 449（fieldset 168 / samename 281） | 7.74s / 1004.1 MB | 0 / 7 / 42（饱和 0） | 0/50 | 0/120 | 0.875 / 0.875 / 0.875（found 21/24） | 98% / κ=0.6575 |
| pandera | 380（fieldset 182 / fieldset+samename 19 / samename 179） | 13.07s / 1424.1 MB | 0 / 0 / 16（饱和 0） | 0/50 | 0/120 | 0.0 / 0.1667 / 0.25（found 16/24） | 60% / κ=0.1722 |
| actual | 836（fieldset 325 / fieldset+samename 27 / samename 484） | 12.76s / 1052.6 MB | 0 / 0 / 33（饱和 0） | 0/50 | 0/120 | 0.1667 / 0.1667 / 0.4167（found 16/24） | 80% / κ=0.3075 |
| keystone | 180（fieldset 68 / fieldset+samename 2 / samename 110） | 65.86s / 908.5 MB | 0 / 0 / 46（饱和 0） | 0/50 | 0/120 | 0.6667 / 0.75 / 0.75（found 20/24） | 94% / κ=0.5455 |
| refine | 405（fieldset 123 / fieldset+samename 27 / samename 255） | 79.64s / 1457.2 MB | 0 / 0 / 37（饱和 0） | 0/50 | 0/120 | 0.2083 / 0.2083 / 0.5833（found 18/24） | 82% / κ=0.514 |

验收结果：6 仓 top-50 的 samename-only 全部 **0**；同文件组 0–7（oscar 跨文件 fieldset 候选
耗尽后补入 7 组，可解释）；score 不同取值 16–46，**不再饱和**（0 个 1.0）。**但精度仍是 0**：
排序变好了，却没有把原生 `inconsistent` 排到 top；说明当前证据层（共享字段/字面量/同名）
不足以证明「同规则行为不一致」。
## 3. 评估升级
- **分层抽样**：`scripts/eval_sample.py` 按 layer（both / fieldset-only / samename-only /
  other）× score 桶 × size 桶 × same_file 分层，每仓抽 120 条（含 top-50 强制纳入），
  逐层报 precision（全部 0 正样本；各仓分层分布见 `metrics.json` / 各仓 README）。
- **半合成 ground truth**：`scripts/synthetic_eval.py` 从真实函数单元选含数字/分支的样本，
  克隆后分别只改常量或分支（`copy` / `const_change` / `branch_change`，8 单元×3 变体=24/仓），
  跑完整层 + merge 排序，量 recall@10/25/50 与 median rank：
  saleor 0.292/0.583/0.708（found 17/24）、oscar 0.875/0.875/0.875（21/24）、
  pandera 0.0/0.167/0.25（16/24）、actual 0.167/0.167/0.417（16/24）、
  keystone 0.667/0.75/0.75（20/24）、refine 0.208/0.208/0.583（18/24）。
  这同时暴露「没召回」（found < 24）与「召回但排序靠后」（found > top-k 命中）。
- **标注一致性**：抽 top-50 做第二遍独立规则标注（同名且归一化 body 相似度 ≥0.85 →
  consistent，否则 not_fork），300 条一致 253 条（**84.3%**），**Cohen's kappa = 0.4189**
  （分仓 0.17–0.67；pandera 0.17、actual 0.31 偏低）。**结论：0 正样本不能当作
  「仓库没有分叉」的证明**；标注口径已写成 `docs/eval.md` 的规则，仍需独立人工双标。
- **AI 期 vs 人类期**：正样本为 0，0/0 无意义，本报告不比较；AI 署名提交是下界，归因只到提交级。
## 4. 可验证示例
- **原生 `inconsistent`**：6 个仓库扩大分层抽样后仍未确认到（诚实说明，不伪造）。
- **真实代码上的注入案例**：`actual` 的 `isPersistedPath` 同体重复（fs.legacy.ts:58-64 与
  fs.web.ts:35-41）注入一份只改常量 `'/documents' → '/documents-v2'` 的克隆：
  排序第 9/836、score 0.775、`fieldset+samename`、证据 `fields:customPersistedRoot;
  literals:str:/documents`；输入 `/documents/x` 原实现 true、克隆 false。详见
  `actual/injected-case.md` 与 `actual/injected-case.json`（可人工核对文件:行与行为差异）。
- **demo 的已确认分叉完整链路**：`dv demo`（`examples/shop`）离线跑 scan → 材料包 →
  canned judge → 快照 → 报告，报告给出 `src/rules/cart.ts:6`（0.08）vs
  `src/rules/checkout.ts:6`（0.13）的差异；`examples/edge` 单独证明 v2 能力边界，
  与 `examples/real` 的负样本分开。
## 5. 真实缺陷修复（PR #5）
- `overlap@2` 真实阻断：`member_key` 只按「文件:名字」不看行号，真实仓库同文件多个同名定义
  （`__post_init__`/`__init__`/`__get__`）产生重复候选 key / 去重后 size=1 非法候选；
  `overlap@3` 排序后按 key 去重（`duplicate_keys_dropped`）+ 丢弃不足 2 成员组（`dropped_small`）。
- `fieldset@3`：非饱和证据分（修复排序失效）；排序验收见上。
- 此前评审 6 条字面量/归一化缺陷已在 main `2fd025c` 修复并带测试。

## 6. 方法局限与未验证
1. 分层 120 条/仓与 top-50 标注都是 **agent 保守 triage / 规则化复核**，不是独立人工双盲；
   kappa 偏低说明 0 正样本结论不稳，需真人按 `docs/eval.md` 规则双标。
2. 半合成样本量小（24/仓，固定 seed=0），`const_change`/`branch_change` 只选可变异单元；
   不等同真实 fork 分布。
3. 未跑真实模型 judge（按 owner 不做真模型端到端）→ 快照全部未判断，AI fork 改判率/堆积
   无数据（`ai_fork=0`，override `null`）。
4. 调参：`min_shared=2→3` 候选约降 25–40%，`→4` 降 35–50%；尚无 precision/recall 提升数据，
   未改默认值，只留作候选建议。
5. 分支前缀信号因浅克隆未拉远端为空；`great-expectations` 未评估；署名 AI 提交是下界。
