# 算法工作原理与参数

`dv` 用几条互补的确定性规则找出「可能是同一条业务规则的多处实现」，再把最可疑的排到最前面。无需联网，也不用自己调参即可开箱使用。

## 几条检测规则分别找什么

| 规则层 | 默认开启 | 通俗说明 |
|---|---|---|
| `samename` | 是 | **同名函数**：不同文件里出现同名的函数/方法（例如多个模块都叫 `calculate_tax`）。 |
| `fieldset` | 是 | **共享字段与常量**：即使函数改了名，只要它们操作相同的字段、枚举值或数值常量（例如都引用 `subtotal`/`region` 和 `0.13`），就会被配成一组。同时会过滤纯 getter 和简单 CLI 接线壳。 |
| `ast_shape` | 可选 | **相似控制流骨架**：即使函数名和变量名全改了，只要 `if/else` 等分支结构高度相似，也能抓出来。 |

## 什么时候开启 `ast_shape`？

如果你怀疑仓库里有**大段复制粘贴后改了所有变量名**的多分支逻辑，可以按需开启 `ast_shape`。

它默认关闭，是因为在大量常规 CRUD 或模板代码里，相似的 `if/else` 骨架容易带来较多误报；默认只开 `samename` + `fieldset` 信噪比更高。

=== "单次运行"

    ```sh
    dv scan --layers samename,fieldset,ast_shape
    ```

=== "写入 `divergence.json`"

    ```json
    {
      "layers": [
        { "name": "samename" },
        { "name": "fieldset" },
        { "name": "ast_shape" }
      ]
    }
    ```

## 候选是怎么合并和排序的？

合并器（`overlap`）把不同规则层命中的高度重合分组并成一条，并按 3 个直觉原则排序：

1. **强证据优先**：含 `fieldset` 或 `ast_shape` 信号的组排在「仅同名」之前，跨文件组排在同文件之前。
2. **数值/常量有差异的往上浮**：如果两组代码高度相似，但某个数字或常量不一致（`[numeric_diff]`），最可能是规则写岔了，排得更靠前。
3. **明显像样板或上下游调用的往下压**：纯 getter、共享基类实现、或者「生产者→消费者」这种正常协作关系会主动降权，减少噪音。

---

<details markdown="1">
<summary>内部实现、排序公式与默认参数表（供贡献者参考）</summary>

算法是纯函数模块：接收 `(data, params)`，返回经契约校验的分组或候选。仓库内只保留每个算法的当前版本实现。

### 当前实现

| 类型 | Name@Version | Rust 路径 | Python 验证台路径 | 默认开启 |
|---|---|---|---|---|
| Layer | `samename@1` | `rust/src/algo/samename.rs` | `workbench/src/divergence/algorithms/samename/v1.py` | 是 |
| Layer | `fieldset@8` | `rust/src/algo/fieldset/mod.rs`（含 `literals.rs`） | `workbench/src/divergence/algorithms/fieldset/v8.py` | 是 |
| Layer | `ast_shape@1` | `rust/src/algo/ast_shape.rs` | `workbench/src/divergence/algorithms/ast_shape/v1.py` | 可选 |
| Layer | `name_sim@2` | — *（仅 Python 验证台，不在 `dv layers` 中）* | `workbench/src/divergence/algorithms/name_sim/v2.py` | 可选（验证台） |
| Merge | `overlap@8` | `rust/src/algo/overlap.rs` | `workbench/src/divergence/algorithms/merge/overlap_v8.py` | 是 |

### 实现修订号

- **Rust（`rust/src/settings.rs`）**：使用显式语义常量 `*_IMPL_REV`（`samename@1:rev2`、`fieldset@8:rev1`、`ast_shape@1:rev3`、`overlap@8:rev1`）计算修订指纹，避免纯排版/注释修改误触发快照不可比。
- **Python 验证台**：基于模块源码与 `SOURCES` 计算 `impl_sha`。

### 跨语言 v8 对齐契约（`INV-12`）

Rust 主干与 Python 验证台在以下确定性语义上严格等价（由 `fixtures/ast_cases.json` L1 黄金向量与 `scripts/parity_check.py` L2 10/10 离线差分门禁守卫）：

- **AST 引擎（`ast_engine`）**：按嵌套函数隔离的树形 2-gram `skel` 骨架、统一 `BOOL` 规范 token、复合赋值（如 `+=`）LHS 同时记写键与读键；函数区间匹配采用基于区间重叠与端点距离匹配（`extract_function`）；`-0.0` 归一化为 `+0.0`。
- **数值舍入与差异**：`round4` 采用十进制精确半偶舍入（ties-to-even）；`diff_nums` 统一格式化并按字典序排序。
- **`samename@1`**：过滤空行号区间（empty-range）的符号出现。
- **`fieldset@8`**：统一 `short_name`、`feat_name` 平局顺序、解耦 `best_dec`、跨配对字典序 `diff_nums`，并新增 `v8` 信号与 AST 规则：
  - **`h3_perf`**：仅指 `overlap@8` 在 `cross_layer_overlap_min > 0.0` 时使用基于 `MemberKey` 的倒排索引构建跨层边（`<= 0.0` 回退全对枚举），排序结果与全对算法逐位等价。
  - **`h1a_strict`**：第二趟 `.scip` `call_edges` 提取（Rust `for_each_call_document` / `peek_doc_relative_path`；Python `fieldset/core.py` 第二趟 `iter_docs()`）+ 严格单向调用边（XOR）覆盖至少一半成员对（`unidir_pairs > 0 && unidir_pairs * 2 >= total_pairs`）时标记 `direct_call = true`；在 `overlap@8` 中关闭 `effective_num_diff` 并对 `rank_strength` 罚 `-0.14`。
  - **`h2a_soft2`**：`fieldset@8` 在分组无共享符号且仅共享单一字面量（`syms.is_empty() && lits.len() == 1`）时标记 `single_lit_only = true`；在 `overlap@8` 中触发 `demote_single_lit`（若为多来源或满足 `ast_skel_sim >= 0.65 && ast_dec_shared >= 2` 则豁免），关闭 `effective_num_diff` 并对 `rank_strength` 罚 `-0.14`。
  - **`h1b`**：`record_destructuring_keys` 采集 Rust `struct_pattern`（`field_pattern`）与 JS/TS `object_pattern`（`shorthand_property_identifier_pattern`、`object_assignment_pattern`、`pair_pattern`）中的解构读键。
  - **`h1c_guard`**：`match_arm` 模式对 guard 条件调用 `collect_decision`，并对模式本身调用 `collect_decision_literals`（跳过 guard 子树）；决策字面量采集允许 Rust 字节串（`b"..."`），容器/调用键提取仍保持严格禁用。
- **`ast_shape@1`**：保留 `top` 截断边集、全高频时触发稀有 shingle 回退、证据串附 `;shingles:` 标记。
- **`overlap@8`**：完整 9 元组排序/平局键（含 `score_position` 归一化分、`has_literals`），截断输出保持干净的 `evidence` 并将省略项写入 `omitted`，并新增 `direct_call` 与 `demote_single_lit` 降权。

### `overlap@8` 排序公式

跨层分组按 cluster 级 **complete-link** Jaccard 重叠度（`>= cross_layer_overlap_min`，`> 0.0` 时走倒排索引）合并，排序优先级为：

1. 证据层级（含 `fieldset` 或 `ast_shape` 优先于仅 `samename`）
2. 跨文件组优先于同文件组
3. `rank_strength`：
   ```text
   effective_num_diff = numeric_diff && !producer_consumer && !direct_call && !demote_single_lit
   demote_single_lit  = all_fieldset_single_lit && !has_samename && !has_ast_shape
                        && !(ast_skel_sim >= 0.65 && ast_dec_shared >= 2)

   strength
     - 0.005 * (size - 2)
     + 0.04  * (multi_layer)
     + 0.08  * (effective_num_diff)
     + 0.10  * ast_skel_sim
     - 0.12  * (ast_dec_shared == 0, when AST parsed)
     - 0.08  * (same_base_impl)
     - 0.14  * (producer_consumer)
     - 0.14  * (direct_call)
     - 0.14  * (demote_single_lit)
   ```
4. 平局决胜：`numeric_diff`、是否含字面量、`literal_diff`、来源内归一化分、`size` 升序、排序后的成员串。

### 默认参数表

| 拥有者 | 参数 | 默认值 | 约束 / 说明 |
|---|---|---|---|
| `samename@1` | `min_files` | `2` | ≥ 2 |
| `fieldset@8` | `min_shared` | `2` | ≥ 1（符号 + 字面量特征；区分 Py/TS/Rust 词法） |
| | `max_df` | `0.0002` | ≥ 0 |
| | `max_df_abs` | `500` | ≥ 1 |
| | `df_floor` | `8` | ≥ 1 |
| | `top` | `2000` | ≥ 1 |
| | `max_group` | `30` | ≥ 2 |
| | `ast_gate` | `true` | AST 解析 ≥ 2 时过滤纯 getter / CLI 接线壳 |
| `ast_shape@1` | `min_shingles` / `min_sim` / `max_df` / `max_df_abs` / `df_floor` / `top` / `max_group` | `8` / `0.65` / `0.05` / `200` / `8` / `500` / `20` | 归一化 AST 2-gram 骨架 |
| `overlap@8` | `cross_layer_overlap_min` | `0.5` | 0..1（Jaccard） |
| | `max_members` | `30` | ≥ 2 |
| `bundle` | `context` / `member_lines` / `max_members` / `max_lines` / `types` / `limit` | `15` / `120` / `16` / `900` / `true` / `0` | `limit` 不进入口径指纹 |
| `diff` | `match_overlap_min` | `0.5` | 0..1 |

### 修改算法流程

1. 行为变化 → 升 `VERSION` 并替换旧版本（不保留多版本并存）。
2. Rust 中若语义变化，同步更新 `rust/src/settings.rs` 里对应的 `*_IMPL_REV`。
3. Schema 变化 → 升 `spec/protocol.json` 中 `versions.*`，并在同一 PR 同步测试与文档。

</details>
