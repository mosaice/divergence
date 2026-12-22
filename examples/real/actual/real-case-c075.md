# 真实正样本：actual c075（getSyncError 两处实现不一致）

- 候选：`cid=c075`，`key` 以独立双标样本 `examples/real/consistency/independent/sample.jsonl` 为准，
  `layers=fieldset+samename`，旧快照排序 **rank 75/1024**、score 0.6084（top-50 外）。
- 成员：
  - `packages/desktop-client/src/util/error.ts:208-245:getSyncError`
  - `packages/loot-core/src/shared/errors.ts:159-183:getSyncError`
- 差异（独立双标 worker A/B 与仲裁确认）：
  - desktop-client 版 `getSyncError(error, id)` **缺 `meta` 参数**、缺
    `invalid-schema && isDatabaseSchemaMismatch(meta)` 分支（loot-core 走 `getSchemaMismatchError()`），
    也缺 `clock-drift` 分支；`invalid-schema` 时 desktop 落到 `else` 的 unknown 文案
    （"We had an unknown problem opening ..."），用户可见结果不同。
  - 同输入 `error='invalid-schema'`（且 `meta` 为 schema mismatch）：
    loot-core → schema mismatch 文案；desktop-client → unknown 文案。
- 结论：这是当前唯一经独立双标仲裁确认的 **inconsistent**；算法能召回但 top-50 排在 75，
  top-100 内含 1 条已确认正样本。旧单 agent labels 把它误标为 `not_fork`（legacy）。
