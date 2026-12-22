# 历史修复基准（N=20，parent commit 扫描）

> **数据质量说明**：该探索性 N=20 基准包含若干非业务规则分叉的提交（例如 `keystone 62228769`
> 为纯注释拼写修改、`pandera 7fc756c1` 为返回类型注解修改、`saleor 6b6c73f4` 为添加日志），
> 且部分宽提交触及 15–25 个函数（命中 ≥2 即算命中）。因此以下数字仅作探索性参考，
> 不应解释为严格的规则分叉召回率。

规则：从 6 仓库 git 历史按 fix/duplicate/forgot/sync/escape/missing 等关键词与「同一修复触及 ≥2 个函数」挖出 20 个修复提交；
对每个提交的 **parent 源码**（替换修复涉及文件后重建索引）跑 `dv scan`（`fieldset@4 + overlap@5`），
检查修复涉及的多个函数是否出现在同一候选组及排名（`scripts/historical_bench.py`）。

## 结果（当前默认 v4）

- 案例 N=20；至少 2 个修复函数进同一候选：**11/20**；
- **recall@10 = 0.1**（目标 ≥0.5，未达标）、recall@25 = 0.25、recall@50 = 0.25（目标未达标）；**median rank = 55**（目标 ≤30，未达标）。

| 仓库 | 提交 | 主题 | 修复函数数 | 命中 | 同组函数数 | 排名 |
|---|---|---|---|---|---|---|
| saleor | `ea4a69fa` | Fix product filters generating SQL that makes | 24 | 否 | 0 | — |
| saleor | `6b6c73f4` | fix: add GraphQL validation logs (#19175) | 2 | 否 | 0 | — |
| saleor | `b8025bac` | Fix deadlock between order line mutations and | 5 | 否 | 0 | — |
| saleor | `b0087d6d` | Fix permission checks for attribute value and | 15 | 否 | 0 | — |
| saleor | `e195e891` | Replace all sync webhook trigger with promise | 18 | 是 | 2 | 14 |
| actual | `068222f5` | fix report pages loading forever when opened  | 7 | 否 | 0 | — |
| actual | `02f1f724` | fix: skip wide left margin for compact report | 4 | 是 | 2 | 127 |
| actual | `5359007d` | Fix filters, rules and schedules with a text  | 10 | 是 | 2 | 218 |
| actual | `987c13da` | Fix the mobile calculator's decimal key, care | 14 | 是 | 2 | 358 |
| pandera | `2901239d` | fix(strategies): escape regex metacharacters  | 2 | 否 | 0 | — |
| pandera | `bf4fa9c9` | fix(io): keep renamed built-in checks in seri | 6 | 是 | 3 | 1 |
| pandera | `d580cad5` | fix(io): keep check title and description in  | 3 | 是 | 2 | 55 |
| pandera | `7fc756c1` | fix: correct get_metadata return annotation ( | 2 | 否 | 0 | — |
| pandera | `5ef56c81` | fix(polars,ibis): ignore nulls in unique_valu | 2 | 是 | 2 | 17 |
| pandera | `857a3b2c` | Warn when optional columns are missing via on | 25 | 是 | 2 | 5 |
| oscar | `954e1414` | Fix Unicode slug redirect loop (#4599) (#4619 | 2 | 否 | 0 | — |
| keystone | `61d6f164` | Fix `id: null`, `id: { in: null }`, `id: { no | 9 | 否 | 0 | — |
| keystone | `741739d5` | Fix `{ kind: 'autoincrement' }` behaviour for | 4 | 是 | 2 | 16 |
| keystone | `62228769` | Fix typos in comments (#9815) | 4 | 是 | 2 | 234 |
| refine | `bf3cc65f` | fix(core,nextjs-router,remix-router): parse d | 5 | 是 | 3 | 378 |

## 调排序尝试（都未达目标，未改默认）
| 尝试 | recall@10 | median |
|---|---|---|
| v4 baseline（20 例 parent 扫描） | 0.10 | 55 |
| 同名字段/同名字符加成（Y 公式） | 0.05 | 141 |
| 同名证据 + 同名 boost | 0.10 | 148 |
| 纳入全部外部符号引用（不限仓内定义） | 0.05 | 157 |

## 根因与漏召回
- 11/20 个提交在 parent 扫描中至少 2 个修复函数同组；9 个无同组候选：多是**对称实现但无共享稀有特征**
  （例如 pandera 2901239d 的 `str_startswith_strategy` / `str_endswith_strategy` 只有不同正则字面量；
  oscar 954e1414 的 `redirect_if_necessary` 只共享 1 个字段；saleor 部分宽修复触及 15–24 个函数）。
- 已同组的 11 个中仅 2 个进 top-10（pandera bf4fa9c9 rank1、857a3b2c rank5）；其余 rank 14–378，
  top candidates 共享更多符号/字面量特征（IDF 和 40–110 vs 历史案例 15–38）；score 权重不足以压过
  symbol-rich 并行后端；简单降 generic/升 literal_diff 会同时抬高其他符号+字面量组，或使候选对掉出 top 2000 配对。
- 结论：目标 recall@10≥0.5/median≤30 **未达到**；下一步需要把「同名/相似函数名、body 结构相似、外部 API 调用名」
  纳入特征（当前 fieldset 只看仓内已定义符号+字面量），并限制候选配对规模后再调排序；本轮不改口径、不改默认阈值。

## precision@10（只能由 labels.jsonl 算，历史基准只报 recall）
- 之前用「HEAD top-10 是否匹配历史修复函数」算 0/60 的口径已废弃；历史修复在 HEAD 已修好，本就不该命中。
- 正式数字来自 6 仓 top-10 独立双标（60 条全部双标 + 仲裁，见 `examples/real/consistency/top10/`）：
  **labels 覆盖 60/60 = 100%，inconsistent 13/60，precision@10 = 21.67%**
  （95% Wilson 区间 13.12%–33.62%，上界 33.62%）；`precision10.jsonl` 为逐条标签。
- 每仓 top-10：saleor 2/10、oscar 1/10、pandera 4/10、actual 4/10、keystone 1/10、refine 1/10。
- 历史基准（`results.json`）只报 recall：fieldset@4+overlap@5 found 11/20，recall@10=0.10、
  @25=0.25、@50=0.25、median=55；目标 recall@10≥0.5/median≤30 未达，已止损记录。
## 复现
```bash
python3 scripts/historical_bench.py prepare --cases examples/real/historical/cases.json
python3 scripts/historical_bench.py eval --cases examples/real/historical/cases.json --out examples/real/historical/results.json
```
- parent 索引缓存可通过 `--cache` 或环境变量 `DV_HIST_CACHE` 指定（不提交大 SCIP 文件）；函数按 `(文件, 函数名)` 匹配，记录 matched/missing（漏第几处）。


## Round 1 排序实验（已归档至 git 历史）
- 预注册 split：`split.json`。Round 1 原始实验转储已从主分支清理（仍保留在 git 历史中）；结论为 `found_any 18/20`、`recall@10 0.10`、`median 241`、`c075 rank 135`，未达验收，不改默认算法。
- opt-in 实验代码存根保留在已关闭 PR #10 分支 `exp/rank-r1`（未进入 main）。
