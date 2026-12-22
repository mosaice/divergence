# 独立双标结果（50 条，两个独立 pi 会话）

样本：/tmp/dv-double/sample.jsonl（沿用 examples/real/consistency/sample.jsonl，6 仓各 8–10 条）
标注者：worker A（独立 pi 聊天会话 c5f8eba8…）、worker B（独立 pi 聊天会话 39b5bd04…）
两者互不通气、不看旧 labels、各自读源码判 50 条（规则见 /tmp/dv-double/RULES.md）。
仲裁：本会话按 R-A/R-B/R-C 三条规则做（见下）。

## 1. 一致性与分布

- A：inconsistent 6 / consistent 4 / not_fork 40
- B：inconsistent 3 / consistent 1 / not_fork 46
- 四分类一致：42/50 = 84.0%，Cohen's kappa = 0.373
- 混淆矩阵：consistent/consistent 1；consistent/not_fork 3；inconsistent/inconsistent 2；inconsistent/not_fork 4；not_fork/inconsistent 1；not_fork/not_fork 39

## 2. 仲裁后的标签（adjudicated.jsonl）

- inconsistent 1 / consistent 7 / not_fork 42
- 一致直接采纳 40 条，仲裁 10 条（8 条分歧 + 2 条双方一致但按规则改判）

### 仲裁规则（建议写进 docs/eval.md）
- **R-A 组的边界**：以「组内是否存在 ≥2 个成员实现同一条规则」为准；存在则组算 fork（consistency 看该子集），多出来的无关成员记为「组污染（mixed）」，不影响组标签但要求算法修 merge 的 union。
- **R-B inconsistent 的边界**：计算结果/分支条件/校验规则/错误类型（code）不同 → inconsistent；**仅错误消息文案或日志措辞不同 → consistent**（note 注明）。
- **R-C 同规则 vs 并行实现**：per-type / per-provider / per-entity 的同类实现，如果规则内容相同（同条件/同阈值）→ 同规则；如果参数/规则按类型本就不同（如 bigInt 跳过 autoincrement、不同 provider 的不同过滤）→ not_fork。

## 3. 变化（旧单 agent 两遍 + 仲裁 → 独立双标 + 仲裁）

10/50 条改变（旧：consistent 8 / not_fork 42 / inconsistent 0 → 新：consistent 7 / not_fork 42 / inconsistent 1）：

| 变化 | 条数 | 例子 |
|---|---:|---|
| not_fork → consistent | 4 | saleor c156（billing address 校验同错误码不同文案）、saleor c036（Promise/同步两版）、saleor c018、pandera c028 |
| consistent → not_fork | 5 | saleor c032（CSV 导出不同消息）、oscar c014（suspend/unsuspend 不同操作）、pandera c030（跨 backend 并行）、keystone c228（类型校验并行）、keystone c001（字段类型模板并行） |
| **not_fork → inconsistent** | **1** | **actual c075：getSyncError 两处实现，desktop-client 版缺 `invalid-schema` + `isDatabaseSchemaMismatch` 分支和 `meta` 参数 → 同一错误码下用户看到的文案不同** |

## 4. 唯一确认真实正样本：actual c075（`getSyncError`）

- 文件：`packages/desktop-client/src/util/error.ts:208-245`（getSyncError，无 meta 参数、无 invalid-schema 分支）
  vs `packages/loot-core/src/shared/errors.ts:159-183`（getSyncError(error,id,meta?)，含 `invalid-schema && isDatabaseSchemaMismatch(meta)` → `getSchemaMismatchError()`）
- 行为差异：`error === 'invalid-schema'` 时 loot-core 走 schema mismatch 文案，desktop-client 落到 else「We had an unknown problem opening ...」；desktop 版还少了 `clock-drift` 分支。
- 该组在当前快照的 cid = **c075**（rank 75/1024），score 0.6084，layers = fieldset+samename。→ **算法能找到，但排在 top-50 之外**，这也是 top-50 precision 仍为 0 的直接原因。

## 5. 结论

1. 旧 0/720 的结论不完全可靠：独立双标下至少 1 条真实 inconsistent（c075）被旧标注漏成 not_fork，另有 4 条同规则重复也被漏标；反之旧标 5 条 consistent 被双标判成 not_fork。旧标注在两个方向都有偏差。
2. 一条真分叉存在但排在 75 名 → 下一步的靶子不是「有没有分叉」，是「让真分叉进 top-10」。
3. 分歧集中在三类边界（组污染 / 并行实现 / 文案差异），已写成 R-A/R-B/R-C 规则；建议进 docs/eval.md。
4. 组污染（merge union 把无关成员并进同组）会让组级标签本身不成立：3 条分歧（c036/c028/c014/c013 中的子集）都源于此，建议 merge 加跨层一致性约束或在 eval 里按 pair 判。
