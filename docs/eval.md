# 真实标注评估（`dv eval`）与数据集骨架

`dv bench` 测的是**合成召回**（程序植入克隆，回答「能不能抓到」）；
`dv eval` 测的是**真实精度**（人对快照候选抽样标注，回答「抓到的对不对」）。
两者不能互相替代，报告里分开写。

## 1. 标签文件 `labels.jsonl`

每行一个 JSON 对象（骨架由 `scripts/dataset_build.py` 生成）：

```json
{"key": "<候选稳定 key>", "cid": "c001", "layers": ["fieldset"],
 "score": 0.91, "members": ["src/a.ts:3-7:calcTax", "src/b.ts:4-8:calcTax2"],
 "origin": "ai", "member_commits": [{"path": "src/a.ts", "sha": "…", "origin": "ai"}],
 "label": "inconsistent", "note": "同一输入下 8% vs 13%"}
```

- **`label` 是「是否同规则不一致」**，不是「AI 写的」：
  - `inconsistent`：同一条规则多处实现且结果/行为不一致（要处理，正样本）；
  - `consistent`：同规则多处实现但结果一致；
  - `not_fork`：不是同一条规则 / 误报；
  - 空、`null`、`"unknown"`：未标注（不计入 precision 分母）。
- **`origin` 只是分组变量**：`ai` / `human` / `unknown`，来自**提交级**归因
  （候选成员文件最后一次提交是否带 AI 署名 trailer / bot 作者），不做行级 blame。
- **偏差**：有署名 AI 提交只是下界；未署名的 AI 辅助、squash 丢 trailer 都会漏计。

## 2. 指标（`dv eval [--snapshot NAME] [--labels PATH] [--json]`）

- `precision@10/25/50`：快照候选按排序取前 k，`positive / labeled`（只算已标注）；
  同时给 `precision_strict = positive / len(top-k)`（未标注按非正样本处理，保守下界）。
- `ai_fork overridden`：AI 判 `fork` 的候选里，有人工结论且人工改判（verdict 或
  consistent 与 AI 不同）的比例；按层组合（`layers`）与 `score` 分桶
  （`<0.5` / `0.5-0.8` / `>=0.8`）分别统计；`unreviewed_ai_fork` 是还没人复核的堆积。
- `pending_backlog`：`要处理 + 待复核` 数量；`unjudged_ratio`、`stale` 单独列出。
- `by_origin`：按 labels 的 `origin` 分组的已标注正样本比例（AI 期 vs 人类期对照，
  注意归因口径与署名下界偏差）。

`dv eval` 是只读命令：不创建 `.divergence/`、不写任何文件；没有快照或 labels 缺失退出码 2。

## 3. 数据集骨架 `scripts/dataset_build.py`

```bash
python3 scripts/dataset_build.py --repo /path/to/clone --out examples/real/<repo>
```

产物：
- `commits.json`：提交总数、AI 署名提交数/占比、按 trailer 类型的信号计数
  （Copilot / Claude Code / Claude Co-Authored-By / Assisted-by / AI bot 作者）、
  仓库内 AI 规则文件（`AGENTS.md`、`CLAUDE.md`、`.cursor/rules`、
  `.github/copilot-instructions.md`）、分支前缀信号、按年/月分布、
  `ai_active_months` / `ai_span_months` / `can_split_human_ai`。
- `labels.jsonl`：最新快照候选的标注骨架，`label: null`、`note: ""`，`origin` 已按
  成员文件最后提交做提交级归因（`--no-attribution` 可跳过）。

提交级归因的已知局限：只按最后提交分类，无法区分同一提交里 AI 与人类各自改了什么；
不做行级 blame；AI 署名是下界。

## 4. 分层抽样与标注一致性

`scripts/eval_sample.py` 按 **layer 类别**（`both` / `fieldset-only` / `samename-only` /
`other`）× **score 桶**（`<0.5` / `0.5-0.8` / `>=0.8`）× **size 桶**（`2-3` / `4-6` / `7+`）
× **同文件/跨文件** 分层轮转抽样（固定 seed；`--include-top N` 强制纳入排序前 N 条），
输出 `labels.jsonl` 骨架。`dv eval` 的 `by_layers` / `by_score` / `by_size` /
`by_same_file` / `strata` 分别给每层 precision（只看已标注）。

**标注口径（先写规则再标；`fieldset` 组没有同名时也按此判）**：
- **同规则**：同名/同语义入口，或 `fieldset` 组共享同一字段集合且共享同一组字面量/错误码/
  控制流（至少满足「共享字段 + 共享常量/错误消息」或「字段集合相同且 body 相似度 ≥0.85」）。
  跨后端/跨 UI 主题的并行实现、同名异义（model vs GraphQL type）、只有共享形状 → 不算同规则。
- **body 相似度**：源码区间去掉 `#`/`//` 注释、折叠空白后，按标识符/数字/符号 token 序列做
  `difflib.SequenceMatcher.ratio()`；同规则且相似度 ≥0.85（或归一化文本完全相等）判
  `consistent`。
- `inconsistent`（正样本）：同规则且同一输入下行为/结果不同（必须有常量/条件/分支差异证据）；
- `consistent`：同规则且行为一致（完全复制、同体重复、等价实现）；
- `not_fork`：不是同一规则、并行 API/后端/UI、共享形状或证据不足；
- 空/null/`unknown`：未标注（不计入分母）。
- **双标流程**：第一遍（精确文本：归一化 body 完全相等或同名 token 相似度 ≥0.99 → consistent）
  与第二遍（规则：同规则 + token 相似度 ≥0.85 → consistent）独立跑，分歧按上面规则仲裁；
  `dv eval --second-labels other.jsonl` 输出一致率 + Cohen's kappa。结果存
  `examples/real/consistency/{sample,labels_pass1,labels_pass2,labels_adjudicated}.jsonl`
  与 `report.json`。**这是规则化两遍 + 仲裁，不是独立人工双标**；一致率 ≥0.6 才引用
  precision，kappa 低时不得把 0 正样本解释为「没有分叉」。

## 5. 半合成 ground truth（`scripts/synthetic_eval.py`）

**注入点**：优先取 `labels.jsonl` 里 `consistent` 且含 `fieldset`、size ≤3 的真实重复组成员，
不足时用候选排序靠前的 `fieldset` 小组成员补齐（每仓 8 个单元）；只选「可改一个数值常量
且可翻转一个比较/布尔运算符」的单元，保证三变体都真实发生变异。克隆保留原函数名（复制到
新文件）并只改：
- `copy`：原样复制；
- `const_change`：改一个数值常量；
- `branch_change`：翻转一个比较/布尔运算符。
注入临时数据集后跑**完整层 + merge 排序**，检查「原成员 + 克隆」是否出现在候选前 k 名：
输出 `recall_at.10/25/50`（按变体）、`found`、`median_rank`、`mutated`，以及
`error_analysis`：每个 k 把未命中分成 `not_candidate`（没进任何候选）与 `ranked_low`
（成了候选但排名靠后）。`found` 与 recall@k 的差距用于定位召回还是排序问题。
它是确定正样本的排序回归，不是真实仓库的精度替代。

**历史修复挖掘**：在 6 仓库的完整 git 历史里按 commit 关键词（also/duplicate/forgot/
same logic/copy-paste 等）找「同一修复跨多处相似实现」的提交，作为真实 known divergence
候选；当前案例见 `examples/real/actual/historical-case.md`（actual 提交 `5359007d`）。


## 6. 历史修复基准与噪声归类
- 历史基准：`examples/real/historical/README.md`（N=20，由 `scripts/historical_bench.py` 在 parent 源码重扫；recall@10/25/50、median、逐条漏召回）。
- 当前结果未达目标（recall@10 0.10、median 55），根因与调排序尝试见该 README；历史基准只报 recall，precision@10 改由 labels 口径计算（见第 8 节：60/60 覆盖，13/60=21.67%）。
- 自检噪声逐条归类：`examples/self-check/classification.md`（74 条，无确认同规则不同行为）。
- 一致性报告含混淆矩阵与 raw agreement（88%）；独立人类双标未完成（本机无第二个认证标注者），当前为规则化两遍，标记 unverified。


## 7. 独立双标与 R-A/R-B/R-C 仲裁规则

- 独立双标材料：`examples/real/consistency/independent/`（两个独立 pi 会话，非 human double-blind；
  worker A/B 互不通气、不读旧 labels）。A：inconsistent 6/consistent 4/not_fork 40；
  B：3/1/46；一致 42/50=84%，Cohen's kappa 0.373；仲裁后 **inconsistent 1 / consistent 7 / not_fork 42**。
- 旧单 agent 两遍基线的 `labels.jsonl` 已改名为 `labels_legacy.jsonl`（`legacy:true`）；新
  `labels.jsonl` 只来自独立双标 `adjudicated.jsonl`（其余未标注）。旧 0/720 不再作为可信基线。
- **R-A 组边界**：组内存在 ≥2 成员实现同一规则 → 组算 fork（consistency 看该子集）；
  多出的无关成员记为「组污染 mixed」，不改变组标签但要求修 merge union。
- **R-B inconsistent 边界**：结果/分支/条件/错误类型（code）不同 → inconsistent；
  仅错误文案/日志措辞不同 → consistent（note 注明）。
- **R-C 同规则 vs 并行实现**：per-type/per-provider/per-entity 同类实现，规则内容相同
  （同条件/同阈值）→ 同规则；参数/规则按类型本就不同 → not_fork。
- 唯一确认 inconsistent：`actual c075`（`examples/real/actual/real-case-c075.md`），top-100 内（rank 75）。


## 8. 6 仓 top-10 独立双标（正式 precision@10）

- 材料：`examples/real/consistency/top10/`（sample/RULES/worker-a/worker-b/adjudicated）；
  两个独立 pi 会话（Orca workers，非 human double-blind），60/60 条全部标注；一致 50/60=83.33%，
  Cohen's kappa=0.7453；仲裁后 inconsistent 13 / consistent 21 / not_fork 26。
- 覆盖率：6 仓 top-10 共 60 条，有独立双标标签 **60/60 = 100%**。
- 正式 precision@10：**13/60 = 21.67%**（95% Wilson CI 13.12%–33.62%，上界 33.62%）；
  每仓：saleor 2/10、oscar 1/10、pandera 4/10、actual 4/10、keystone 1/10、refine 1/10。
- 冲突重标 1 条：pandera c005（旧 independent50 not_fork；top10 双标均 inconsistent，
  按本轮覆盖）。旧单 agent 0/720 标签已名 `labels_legacy.jsonl`，不再用作精度基线。
- 各仓 `labels.jsonl` 已并入 top-10 标签，`eval.json` / `metrics.json` 已按新 labels 重算；
  历史基准仍只报 recall（recall@10=0.10、median=55，目标未达）。


## 9. judge 参照校准（group/standard，agent-judge vs 仲裁标签）

- 产物：`examples/real/consistency/judge_calib/{report.json,summary.md,judgments/}`；
  model=`group/standard`（magpie 路由组），冻结 prompt_sha=`2c2b6a46…`，106/106 validate。
- top-10 60 条：inconsistent **precision 75.0%、recall 92.3%**，三分类一致 46/60=76.7%、
  kappa 0.649；fork binary 一致 47/60=78.3%、precision 73.3%、recall 97.1%。
- 独立 50 条（负样本为主）：三分类一致 29/50=58.0%、kappa 0.253；fork **precision 29.6%**、
  recall 100%——对并行实现过度判 fork（R-C 不稳定）。
- 全部 106 条：三分类一致 73/106=68.9%、kappa 0.521；inconsistent precision 54.2%/recall 92.9%。
- c075 正确判 `fork/no/high`（3 条 diff_points）。定位：**top-10 一筛 / 待复核入口，不是终审**；
  高置信 fork 仍需人工复核；不能把 judge 结果当 labels，两组数字必须同时报告。


## 10. Round 1 排序实验（止损记录，2026-12-22）

- 预注册：`examples/real/historical/split.json`（dev 10 / test 10 固定分层；调参只看 dev，test 轮末一次）。
- 数据：`examples/real/historical/experiments/2026-12-22-r1/`（baseline/ablations/final/top10_changes/split/README）。
- 代码存根：opt-in 实验代码（`name_sim@2` / `fieldset_lab@1` / `overlap_lab@1`）**未进入 main**，
  保留在已关闭 PR #10 分支 `exp/rank-r1`（https://github.com/mosaice/divergence/pull/10）；
  main 默认仍 `fieldset@4 + overlap@5`，无维护面。
- 结果：found_any **18/20**（P1 name_sim@2 把召回打上去）、recall@10 **0.10**、median **241**、
  c075 **rank 135**；dev 上 `literal_sim_weight=0.10` 有效（R@10 0.20 / median 33），但 test
  R@10=0（过拟合迹象）；tier 弱惩罚与 name_mix 在 dev 为负；top 截断 4000/8000 与
  literal_diff 消融无泛化收益。
- 止损：主验收三项（recall@10 / median / c075）FAIL → 不进入 Round 2，不再磨排序；未合并默认。
- 最终诊断：**召回已基本解决，瓶颈在排序（name_sim-only 候选被 hard tier 压到 rank 200–1300；
  literal_sim / top 截断 / tier 三种消融都没有可泛化收益：dev 有效、test 归零）。
  排序优化到此停止，定位保持「候选队列 + 人工复核账本」。**
