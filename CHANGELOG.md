# 变更日志

## 未发布（feat/algo-v2）

### 升级注意（迁移）
- 默认层不写 `version` 时自动解析到最高版本（`fieldset@2` / `overlap@2`）；需要旧行为请
  显式指定 `version: 1`。
- `bundle` 协议版本 1→2（截断时列出被省略成员 `文件:行:名字`），`bundle_sha` 会变：
  升级后第一次扫描/判断时旧的 AI/人工判断会 stale，需要重跑 `dv judge` / 人工确认。
- 跨算法版本的 `dv diff` 会判为不可比（这是预期行为）。

### 新增
- `fieldset@2`：字面量特征（`num:` / `str:`，过滤 0/1/布尔/null；支持 hex/下划线/科学计数、
  保留负号、跳过模板字符串与正则字面量、TS `#private` 不当注释）、`pair_same_file`
  开关、complete-link 聚类防链式混合；诊断 `literals_missing_files` /
  `literals_truncated_units`。
- `overlap@2`：Jaccard 重叠、按来源分层截断并报告省略成员、来源内分数归一化
  （组数 <5 时百分位与绝对分各半，单组用绝对分，避免误排序）。
- `name_sim@1`：标识符 token containment 相似度（默认阈值 0.5），默认不进默认 layers。
- `bundle` v2：`max_members` 默认 8→16，截断时列出所有被省略成员。
- `bench`：五种克隆变异族 `copy / rename / rename_fields / const_change /
  rename_fields_const`，克隆同时生成合成源码让字面量特征被公平评估。

### 修复
- `literal_tokens` 的三处解析缺陷（`#` 误注释、正则带引号吞行、数字格式）与 400 行截断无诊断。
- `merge@2` 单组来源归一化恒为 1.0 导致的误排序。
- `name_sim@1` 默认阈值抓不到文档示例；合并时成员重复计数导致 `max_group` 提前拒绝。
- `bench._new_literal` 对 0/1 追加 "1" 后被公共字面量过滤导致“常量没变”。
