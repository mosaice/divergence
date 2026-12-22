# judge 校准（骨架；当前未验证）

- **状态：judge 未验证（缺端点）**。本机没有 `OPENAI_API_KEY` / 本地兼容端点，未调用模型；
  `report.json` 是脚本在无端点时生成的占位报告，明确 `verified: false`。
- 冻结 prompt：`src/divergence/judge/prompt.md`（含 R-A/R-B/R-C，与 eval 标注同口径），
  当前 `prompt_sha` 见 `report.json`（sha1 40 hex）；prompt 改动会使旧 AI 判断 stale。
- `manifest.jsonl`：106 条去重样本 = 独立双标 50 条（含 c075）+ 6 仓 top-10 60 条
  （4 条重叠合并），每行含 `id/repo/key/cid/members/sources/label/note`。
- 脚本：`scripts/judge_calib.py`。有端点时：
  ```bash
  PYTHONPATH=src python3 scripts/judge_calib.py \
    --manifest examples/real/consistency/judge_calib/manifest.jsonl \
    --work-root /tmp/dv-real \
    --endpoint "$OPENAI_BASE_URL" --model "$OPENAI_MODEL" \
    --out examples/real/consistency/judge_calib/report.json
  ```
  输出 `model`、`prompt_sha`、token、耗时、`validate` 通过率、与标注的混淆矩阵/一致率、
  c075 判定；材料包从 `<work-root>/<repo>/.divergence/work/40-bundles/<key>.md` 读取
  （或 manifest 行内 `bundle` 路径）。
- 无端点（默认/当前位置）只生成占位报告：`verified: false`、`reason: "judge 未验证（缺端点）"`、
  `tokens.total: 0`、`c075: null`；**不要把它当成模型校准结果**。有端点后再跑测。
- 快照审计：`dv judge` 落盘 `model` + `prompt_sha` + `versions.judge=2`；快照 `meta.judge`
  记录当前 `prompt_sha`、本期用过的 `models/prompt_shas/judged`，条目 `ai` 保留
  `model/prompt_sha/judged_at`；`prompt_sha` 不进扫描 fingerprint，但进 AI 判断 stale
  绑定与 `dv diff` 可比性 warning（候选可比、AI 判定 prompt/model 不同不可直接对比）。
