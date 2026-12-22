# 历史修复挖掘案例（actual / AQL 条件转义）

- 仓库：`actualbudget/actual`
- 提交：`5359007d5bbfee60a99d88be3681a3d8fdffd857`（2026-12-08）
  `Fix filters, rules and schedules with a text condition that starts with $ or : (#9869)`
- 问题：AQL 字符串里以 `$`/`:` 开头的文本值会被解释成字段/命名参数。修复在同一提交里
  跨多处相似实现一起做：`conditionsToAQL`（transaction-rules.ts）对非 tag 条件值转义；
  `evaluateClause`（forecast-filters.ts）对期望值做 `unescapeAqlString`；
  `makeTagAqlRegex`（tags.ts）补 `:` 字符类；`query.ts` 新增 `escapeAqlString` /
  `unescapeAqlString`。这是典型的「同一规则在多处实现，修一处漏另一处」的历史修复。
- dv 当前扫描（新评分 fieldset@4 + overlap@4）找到的对应候选：
  `examples/real/actual/historical-case.json` —— 候选把
  `packages/loot-core/src/server/forecast/forecast-filters.ts:163-267:evaluateClause` 与
  `packages/loot-core/src/server/transactions/transaction-rules.ts:527-930:conditionsToAQL`
  放进同一组（fieldset 证据：`$gt/$gte/$lt/$lte` 等过滤运算符字面量），排名 **218/1024**。
  说明 dv **能召回**这两个同规则实现，但当前排序把这种「共享运算符字面量」的组排在
  200 名左右，尚未进 top-10；`makeTagAqlRegex` 未被同组召回（漏第三处），是后续排序/召回
  改进点。
- 修复前后差异（摘自提交 diff）：
  - 之前 `conditionsToAQL` 直接把文本值拼进 AQL；之后对非 `hasTags/hasAnyTag` 值调用
    `escapeAqlString`（`$`/`:` 前加反斜杠）。
  - 之前 forecast `evaluateClause` 拿 escaped 值直接比较；之后对字符串/数组调用
    `unescapeAqlString`。
  - 之前 `makeTagAqlRegex` 只处理 `\\$`→`[$]`；之后补 `:`→`[:]`。
- 结论：这是**真实历史修复案例**（非注入）；dv 在 HEAD 能召回相关两处，但排名 218，
  尚未达到 top-10 可展示；原生当前仓库的 `inconsistent` 仍未确认。
