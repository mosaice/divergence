# judge 参照结论（magpie `group/standard` + 冻结 prompt）

- **结论定位**：judge 在 top-10 区域可用作**一筛 / 待复核入口**（inconsistent recall 92.3%、
  precision 75.0%，三分类 kappa 0.649）；在负样本为主的分层 50 样本上**过度判 fork**
  （fork precision 29.6%、recall 100%，三分类 kappa 0.253）——R-C 并行实现没有稳定执行。
  **不是终审**；高置信 fork 仍须人工复核（模型只给断言、状态由脚本算、人工优先）。
- 模型标识：`model = group/standard`（magpie 路由组；owner 预期上游 deepseek-v4.1；保存的响应
  未返回具体上游模型名，未补记）。端点 `http://127.0.0.1:3425/v1`；`prompt_sha =
  2c2b6a46d7615a024ce3af66b75393b36278a127`（与当前冻结 `judge/prompt.md` 一致）。
- 覆盖面：106/106 去重样本（top10 60 + 独立 50，4 条重叠）全部成功、0 失败、106/106 通过
  `validate`；约 4 分钟/仓（并行 4）。判定 JSON 已落库 `judgments/<repo>/<key>.json`。
- 运行发现：refine 默认 `judge.timeout_sec=120` 对 40KB 大材料包会超时；本次用 timeout 600
  重跑成功。建议大包/refine 设 300–600，或后续按 bundle 大小自适应超时。

## 指标（judge vs 独立双标仲裁标签）

映射：`fork + consistent=no` → inconsistent；其余 `fork` → consistent；
`shared-shape`/`unrelated` → not_fork。

| split | n | 三分类一致 | 一致率 | kappa | inc ref/judge | TP/FP/FN | inc precision/recall | fork binary precision/recall |
|---|---:|---:|---:|---:|---:|---:|---|---|
| union（全部） | 106 | 73 | 68.87% | 0.521 | 14 / 24 | 13 / 11 / 1 | 54.17% / 92.86% | 58.57% / 97.62% |
| top10（正式基准） | 60 | 46 | 76.67% | 0.649 | 13 / 16 | 12 / 4 / 1 | **75.00% / 92.31%** | **73.33% / 97.06%** |
| indep50（负样本为主） | 50 | 29 | 58.00% | 0.253 | 1 / 10 | 1 / 9 / 0 | 10.00% / 100% | **29.63% / 100%** |

- top10 分仓一致率：pandera 10/10、actual 9/10、saleor 7/10、oscar 7/10、keystone 7/10、refine 6/10。
- fork/non-fork（top10）：一致 47/60=78.33%，judge fork precision 73.33%、recall 97.06%。
- 两组数字必须同时引用：**不能只报 top-10 好看的 precision/recall**；独立 50 上 judge 判
  inconsistent 10 vs ref 1（FP 9），fork precision 仅 29.63%。
- 保存的 verdict 不含 token usage；`report.json` 的 `tokens` 为 null 并注明，不伪造 token 数。

## c075（真实正样本）

- 仲裁标签 `inconsistent`；judge：`verdict=fork` / `consistent=no` / `severity=high`，
  标题「两条 getSyncError 分支覆盖不一致」，`diff_points` 3 条（invalid-schema、out-of-sync、
  opfs-unavailable）均带 `文件:行`——与仲裁标签一致。

## 产物

- `report.json`：verified=true、model/prompt_sha/endpoint/counts/confusion/per_split/c075/
  disagreement 列表（33 条 union 分歧）。
- `manifest.jsonl`：106 条去重样本（含 split 各自参照标签）。
- `judgments/<repo>/<key>.json`：106 个原始判定；`scripts/judge_calib.py --judgments-root`
  可无需端点重新汇总。
