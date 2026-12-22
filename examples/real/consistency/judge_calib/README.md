# judge 参照校准（magpie `group/standard` + 冻结 prompt）

- **状态：已用真实端点跑完 106/106 条**（不是占位）。端点 `http://127.0.0.1:3425/v1`，
  model id `group/standard`（magpie 路由组；owner 预期上游 deepseek-v4.1；保存响应未含具体上游
  模型名，未补记），`prompt_sha=2c2b6a46d7615a024ce3af66b75393b36278a127`（与当前冻结
  `src/divergence/judge/prompt.md` 一致）。全部 0 失败、106/106 通过 `validate`；约 4 分钟/仓（并行 4）。
- **定位结论**：judge 在 **top-10 区域可作一筛 / 待复核入口**，不是终审；高置信 fork 仍须人工复核。
  两组数字必须同时引用：
  - **top-10（60 条，正式精度基准）**：inconsistent **precision 75.0% / recall 92.3%**；
    三分类一致 46/60=76.7%，kappa 0.649；fork binary 一致 47/60=78.3%，precision 73.3% / recall 97.1%。
    分仓一致：pandera 10/10、actual 9/10、saleor 7/10、oscar 7/10、keystone 7/10、refine 6/10。
  - **独立 50（负样本为主的分层样本）**：judge 过度判 fork（R-C 并行实现不稳定）：
    三分类一致 29/50=58.0%，kappa 0.253；judge inconsistent 10 vs ref 1（FP 9），
    fork binary **precision 29.6% / recall 100%**。
  - **全部 106（union）**：三分类一致 73/106=68.9%，kappa 0.521；inconsistent ref 14 /
    judge 24 / TP 13 / FP 11 / FN 1 → precision 54.2%、recall 92.9%。
  - **c075**：judge = `fork/no/high`，标题「两条 getSyncError 分支覆盖不一致」，3 条
    `diff_points`（invalid-schema、out-of-sync、opfs-unavailable）带 `文件:行`，与仲裁标签一致。
- **运维发现**：refine 的大材料包（~40KB）在默认 `judge.timeout_sec=120` 下会超时；本次用
  timeout=600 重跑成功。建议大仓/大 bundle 配置 `judge.timeout_sec: 600`（或 300–600）；后续可做
  按 bundle 大小自适应超时（未实现）。见 `docs/protocol/30-judge.md`。
- 产物：
  - `report.json`：verified=true、model/endpoint/prompt_sha、counts、confusion、per_split
    (`union`/`top10`/`indep50`)、per_repo_top10、c075、disagreement 列表（33 条 union 分歧）、
    每条 rows。保存 verdict 无 token usage，`tokens` 为 null 并注明（不伪造）。
  - `summary.md`：上述结论摘要；`judgments/<repo>/<key>.json`：106 个原始判定。
  - `manifest.jsonl`：106 条去重样本（独立 50 含 c075 + top10 60，4 条重叠），带各 split 参照标签。
- 复现汇总（无需端点）：
  ```bash
  PYTHONPATH=src python3 scripts/judge_calib.py \
    --manifest examples/real/consistency/judge_calib/manifest.jsonl \
    --judgments-root /tmp/dv-real --endpoint-note http://127.0.0.1:3425/v1 \
    --out examples/real/consistency/judge_calib/report.json
  ```
  有端点重跑：去掉 `--judgments-root`，加 `--endpoint "$OPENAI_BASE_URL" --model "$OPENAI_MODEL"`
  （大仓设 timeout 600：`--timeout 600`）。
- 无端点时脚本仍可生成占位报告（`verified:false`、reason 缺端点），不假装跑过；本目录的
  `report.json` 是真实参照结论，不是占位。
