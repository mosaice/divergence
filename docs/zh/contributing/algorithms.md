# 算法、版本与参数

算法是纯函数模块：接收 `(data, params)`，返回经契约校验的分组或候选。仓库内只保留每个算法的当前版本实现。

## 当前实现

| 类型 | Name@Version | Rust 路径 | Python 验证台路径 | 默认开启 |
|---|---|---|---|---|
| Layer | `samename@1` | `rust/src/algo/samename.rs` | `workbench/src/divergence/algorithms/samename/v1.py` | 是 |
| Layer | `fieldset@7` | `rust/src/algo/fieldset/mod.rs`（含 `literals.rs`） | `workbench/src/divergence/algorithms/fieldset/v7.py` | 是 |
| Layer | `ast_shape@1` | `rust/src/algo/ast_shape.rs` | `workbench/src/divergence/algorithms/ast_shape/v1.py` | 可选 |
| Layer | `name_sim@2` | — *（仅 Python 验证台，不在 `dv layers` 中）* | `workbench/src/divergence/algorithms/name_sim/v2.py` | 可选（验证台） |
| Merge | `overlap@7` | `rust/src/algo/overlap.rs` | `workbench/src/divergence/algorithms/merge/overlap_v7.py` | 是 |

## 实现修订号

- **Rust（`rust/src/settings.rs`）**：使用显式语义常量 `*_IMPL_REV`（`samename@1:rev1`、`fieldset@7:rev1`、`ast_shape@1:rev1`、`overlap@7:rev1`）计算修订指纹，避免纯排版/注释修改误触发快照不可比。
- **Python 验证台**：基于模块源码与 `SOURCES` 计算 `impl_sha`。

## `overlap@7` 排序公式

跨层分组按 cluster 级 **complete-link** Jaccard 重叠度（`>= cross_layer_overlap_min`）合并，排序优先级为：

1. 证据层级（含 `fieldset` 或 `ast_shape` 优先于仅 `samename`）
2. 跨文件组优先于同文件组
3. `rank_strength`：
   ```text
   strength
     - 0.005 * (size - 2)
     + 0.04  * (multi_layer)
     + 0.08  * (numeric_diff && !producer_consumer)
     + 0.10  * ast_skel_sim
     - 0.12  * (ast_dec_shared == 0, when AST parsed)
     - 0.08  * (same_base_impl)
     - 0.14  * (producer_consumer)
   ```
4. 平局决胜：`numeric_diff`、是否含字面量、`literal_diff`、来源内归一化分、`size` 升序、排序后的成员串。

## 默认参数表

| 拥有者 | 参数 | 默认值 | 约束 / 说明 |
|---|---|---|---|
| `samename@1` | `min_files` | `2` | ≥ 2 |
| `fieldset@7` | `min_shared` | `2` | ≥ 1（符号 + 字面量特征；区分 Py/TS/Rust 词法） |
| | `max_df` | `0.0002` | ≥ 0 |
| | `max_df_abs` | `500` | ≥ 1 |
| | `df_floor` | `8` | ≥ 1 |
| | `top` | `2000` | ≥ 1 |
| | `max_group` | `30` | ≥ 2 |
| | `ast_gate` | `true` | AST 解析 ≥ 2 时过滤纯 getter / CLI 接线壳 |
| `ast_shape@1` | `min_shingles` / `min_sim` / `max_df` / `max_df_abs` / `df_floor` / `top` / `max_group` | `8` / `0.65` / `0.05` / `200` / `8` / `500` / `20` | 归一化 AST 2-gram 骨架 |
| `overlap@7` | `cross_layer_overlap_min` | `0.5` | 0..1（Jaccard） |
| | `max_members` | `30` | ≥ 2 |
| `bundle` | `context` / `member_lines` / `max_members` / `max_lines` / `types` / `limit` | `15` / `120` / `16` / `900` / `true` / `0` | `limit` 不进入口径指纹 |
| `diff` | `match_overlap_min` | `0.5` | 0..1 |

## 修改算法流程

1. 行为变化 → 升 `VERSION` 并替换旧版本（不保留多版本并存）。
2. Rust 中若语义变化，同步更新 `rust/src/settings.rs` 里对应的 `*_IMPL_REV`。
3. Schema 变化 → 升 `spec/protocol.json` 中 `versions.*`，并在同一 PR 同步测试与文档。
