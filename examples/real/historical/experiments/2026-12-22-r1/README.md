# Round 1 排序/召回实验（2026-12-22，预注册 dev/test）

- 状态：**Round 1 未达验收 → 按预注册止损，不进入第 2 轮、不合并默认**。
- 预注册划分：`split.json`（dev 10 / test 10：saleor 3/2、actual 2/2、pandera 3/3、keystone 2/1、oscar 0/1、refine 0/1；调参只用 dev，test 只在轮末跑一次）。
- 代码均为 opt-in，默认仍 `fieldset@4 + overlap@5` + 默认 `samename`/`fieldset` layers：
  - `name_sim@2`（替换原 opt-in name_sim@1；候选生成器：class 方法尾名 + token containment + 频次截断 + 锚点 + 稀有度分；仍不进默认 layers）
  - `fieldset_lab@1`（opt-in 实验层：可配 score 权重 + complete-link 保底二成员候选）
  - `overlap_lab@1`（opt-in 实验 merge：hard / penalty / name_mix tier 消融）
- 预注册验收（Round 1）：
  - dev+test recall_any ≥16/20 → **18/20 PASS**
  - recall@10 ≥0.25 → **0.10 FAIL**
  - median ≤45 → **241 FAIL**
  - c075 进 top-30 → **rank 135 FAIL**
  - top-10 precision ≥13/60 与 judge top-10 inconsistent recall ≥92.3% → **未重算**（主验收已失败并止损；且最终实验配置使 6 仓 top-10 全部变化，变化清单见 `top10_changes.json`；未把实验配置当默认，也未用旧标签冒充新 top-10）
- 结论：P1 名字层能显著提高 recall_any（11→18/20）且 dev 全中（10/10），但 name_sim-only 候选在 default hard tier 后面（rank 200–1300），recall@10/median/c075 均未改善；P3 的 literal_sim 下调单独在 dev 有效（dev R@10 0.2 / median 33），但与 P1 合用后 median 200；tier 弱惩罚在 dev 上被 samename/name_sim 通用名淹没（rank 更差），不可采用。

## 最终候选配置（仅实验，不默认）
layers：
```json
[
  {"name":"samename"},
  {"name":"fieldset_lab","params":{"literal_sim_weight":0.10}},
  {"name":"name_sim","params":{"top_pairs":25000,"max_df_ratio":0.05,"max_df_abs":100,"max_group":25}}
]
```
merge：`{"name":"overlap_lab"}`（hard tier）。

结果（`final.json`）：
- ALL：found 18/20；recall@10 0.10 / @25 0.10 / @50 0.20；median 241
- DEV：found 10/10；R@10 0.20 / @25 0.20 / @50 0.30；median 200
- TEST：found 8/10；R@10 0.00 / @25 0.00 / @50 0.10；median 357
- 运行：20 案总耗时 40.6s，peak RSS 2560 MB（实验脚本进程；候选数 saleor 1506、oscar 786、pandera 635、actual 1550、keystone 326、refine 604）
- c075：rank 135/1550（fieldsets+samename；未进 top-30）
- top-10 变化（`top10_changes.json`）：6 仓全部变化：saleor 9 换、oscar 3、pandera 10、actual 7、keystone 3、refine 6。

## Dev 消融（全部调参只看 dev；未用 test）
| 实验 | found/10 | R@10 | R@25 | R@50 | median | 结论 |
|---|---:|---:|---:|---:|---:|---|
| baseline (`fieldset@4+overlap@5`) | 5 | 0.10 | 0.40 | 0.40 | 16 | 基准 |
| P1 name_sim@2 (top25000,maxdf100,maxg25) | 10 | 0.10 | 0.40 | 0.40 | 200 | recall_any 强，排序差 |
| P3 literal_diff_weight=0 | 5 | 0.10 | 0.40 | 0.40 | 16 | 中性 |
| P3 literal_diff_weight=-0.10 | 5 | 0.10 | 0.40 | 0.40 | 16 | 中性 |
| P3 literal_sim_weight=0.10 | 5 | **0.20** | 0.20 | 0.30 | **33** | dev 正信号，但 @50 降 |
| P3 literal_sim_weight=0.00 | 5 | 0.10 | 0.10 | 0.10 | 75 | 负 |
| P3 fieldset top=4000 | 5 | 0.00 | 0.40 | 0.40 | 17 | 负（bf4 掉出 top10） |
| P3 fieldset top=8000 | 5 | 0.00 | 0.40 | 0.40 | 17 | 负 |
| P3 fallback_pairs=true (min .30,max 20) | 5 | 0.10 | 0.40 | 0.40 | 16 | dev 中性；补合成回归测试 |
| P3 tier_mode=penalty (.03/.15/.20) | 5 | 0/0.1/0 | 0 | 0 | 116–226 | 负（samename 通用名淹没） |
| P3 tier_mode=name_mix (0–.3) | 10 | 0.00 | 0.00 | 0.10–0.20 | 329–340 | 严重负 |
| P1+P3 litsim .10（最终） | 10 | 0.20 | 0.20 | 0.30 | 200 | 主验收不达 → 止损 |
| P1+litsim .10+diff0 | 10 | 0.10 | 0.40 | 0.40 | 200 | 不如 litsim 单独 |

## 复现
```bash
# 预注册 split + 基线
PYTHONPATH=src python3 scripts/historical_bench.py eval --cases examples/real/historical/cases.json --out /tmp/hist_base.json
# dev-only 实验（历史 cases 的 dev 子集；实现见 /tmp 实验脚本，落地代码为 name_sim@2/fieldset_lab@1/overlap_lab@1）
# 最终全量一次见 final.json；逐条 ranks 与候选数在 final.json
```
- 说明：P1 最初一次探索性选参曾跑过全 20 案（看到过 test 数字），随后立即切到 dev-only 并重新按 dev 选参；最终配置的 test 只按 dev 选出的配置跑一次。初始噪声不用于最终选择，如实记录。
- 未落默认；若 owner 决定不做第 2 轮（按本轮验收已触发止损），这些 opt-in 实验代码是否保留/清理可另行确认。实验代码未合并默认，不影响基线 fingerprint/协议版本。

## 落盘脚本
- `run_dev.py`：只跑 dev 10 案（`python3 examples/real/historical/experiments/2026-12-22-r1/run_dev.py '{...}'`）。
- `run_final.py`：跑最终配置全 20 案并把结果写 `/tmp/r1_final.json`。
- `run_repo_top10.py`：在 6 仓当前候选上跑最终配置，输出 top-10 变化与 c075 排名到 `/tmp/r1_repo.json`。
（依赖本机 `/tmp/dv-hist-cache`、`/tmp/dv-real` 缓存；仅实验复现，不参与默认扫描。）
