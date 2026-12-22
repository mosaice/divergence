# 变更日志

## 未发布

### 破坏性变化（不保留兼容）
- 候选算法只保留当前版本实现：`fieldset@3`、`overlap@3`、`name_sim@1`、`samename@1`。
  旧版 `fieldset@1` / `overlap@1` 代码与注册已删除，配置里显式写 `"version": 1` 会报错；
  不提供旧版本切换或迁移代码。
- `protocol.VERSIONS["bundle"]` 1→2（成员超上限时列出被省略成员 `文件:行:名字`），
  `bundle_sha` 会变：旧 `.divergence` 下的 AI/人工判断会 stale，需重跑 `scan` / `judge`；
  跨算法版本 / `impl_sha` / bundle 协议的 `dv diff` 直接判不可比。

### 算法（当前版本）
- `fieldset@3`：字面量特征（`num:`/`str:`，支持 hex/下划线/科学计数、保留负号、
  跳过模板字符串与正则字面量、TS `#private` 不当注释、Python `#` 注释、Python `//`
  不当注释；过滤 0/1/布尔/null）、同文件单元配对、complete-link 聚类防链式混合；
  诊断 `literals_missing_files` / `literals_truncated_units`。
- `overlap@3`：跨层 Jaccard 重叠、按来源分层保覆盖截断并报告省略成员、
  来源内分数归一化（组数 <5 时百分位与绝对分各半，单组用绝对分，避免误排序）；
  真实仓库验证修复：排序后按稳定 `key` 去重（同文件多个同名定义导致 key 冲突），
  去重后不足 2 个成员的组丢弃（`duplicate_keys_dropped` / `dropped_small` 诊断）。
- 真实评估：`dv eval`（precision@10/25/50、AI fork 改判率按层/score 分桶、堆积、
  未判断占比、按 origin 分组）+ `scripts/dataset_build.py`（提交级 AI/人类 trailer
  分布 + `labels.jsonl` 骨架）；只做提交级归因，不做行级 blame。
- `dv demo` 增加 `examples/edge` 能力边界演示：同文件配对、字面量边界（私有字段/
  hex/科学计数/正则）、complete-link、merge 分层截断、name_sim 线索。
- `examples/real/`：6 个真实开源仓库（saleor、actual、pandera、oscar、keystone、refine）
  的试跑数据、top-50 保守标注、评估结果与淘汰/未验证说明。
- `name_sim@1`：标识符 token containment 相似度（`min_score` 默认 0.5），默认不进默认 layers。
- `bundle`：`max_members` 默认 8→16，截断时列出所有被省略成员。
- `bench`：五种克隆变异族 `copy / rename / rename_fields / const_change /
  rename_fields_const`，克隆同时生成合成源码让字面量特征被公平评估。

### 清理
- 移除 `overlap_mode` / `truncate_policy` 兼容模式、`use_literals` / `pair_same_file`
  切换开关（当前算法始终启用字面量与同文件配对）、旧 `fieldset/v1.py` /
  `merge/overlap_v1.py` / 旧 `fieldset/core.py`；`core_v2.py` 合并为 `fieldset/core.py`。
- 修复 `literal_tokens` 解析缺陷、单组来源归一化误排序、`name_sim` 默认值抓不到
  文档示例、`name_sim` 合并重复计数、`bench._new_literal` 对 0/1 空变异。
- 文档/协议示例同步到当前版本（`bundle: 2`、`fieldset@3`、`overlap@3`）。

### 排序修复与评估升级（PR #5 后续）
- `fieldset@3`：配对/组 score 改为非饱和证据分（weighted Jaccard + 共享特征数 + 字面量加成），
  修复旧 `min(sidf/ta, sidf/tb)` 恒为 1.0；group extra 带 `shared/idf/has_literals`。
- `overlap@3`：evidence tier（fieldset∩samename > fieldset > 其它；仅 samename 降后）→
  跨文件优先（同文件降权）→ 证据分 → 字面量 → 归一化 → `size` 升序；候选 `score` 为证据强度，
  `extra` 标 `same_file/has_literals/strength`。
- 评估：`dv eval` 增加分层 precision（layer/score/size/same_file/strata）与
  `--second-labels` 一致率/kappa；新增 `scripts/eval_sample.py`（分层抽样骨架）、
  `scripts/synthetic_eval.py`（真实函数注入半合成 recall@10/25/50）。
- `examples/real/` 更新 before/after、分层 120 条/仓、半合成 recall、一致率/kappa、
  真实代码注入案例（`actual/injected-case.md`）；结论仍为负结果（top-50 0/300，不能宣称高精度）。
