# 独立双标（两个独立 pi 会话，非 human double-blind）

- 来源：两个互不通气、未读旧 labels 的独立 pi 聊天会话（worker A `c5f8eba8…` / worker B `39b5bd04…`）
  按 `RULES.md` 各自读源码标注 `sample.jsonl` 的 50 条候选；本会话按 R-A/R-B/R-C 做分歧仲裁。
- 结果：A inconsistent 6 / consistent 4 / not_fork 40；B 3 / 1 / 46；raw agreement 42/50=84%，
  Cohen's kappa 0.373；仲裁后 inconsistent **1** / consistent 7 / not_fork 42。
- **这不是 human double-blind**：标注者是两个独立 agent 会话；仍需人类复核。
- 唯一确认 inconsistent：`actual c075`（`getSyncError` 两处实现分支/参数缺失），见
  `examples/real/actual/real-case-c075.md`。
- 旧单 agent 两遍结果已降级为 legacy（`examples/real/<repo>/labels_legacy.jsonl`）；新
  `labels.jsonl` 仅采用本目录 `adjudicated.jsonl` 中该仓的 50 条独立标注（其余为未标注）。
