# 实测评估与局限

我们严格区分**合成召回**（`dv bench`）与**真实精度**（`dv eval`），绝不混用。

## 6 个开源仓库 top-10 真实精度

在 6 个开源仓库（`saleor`、`oscar`、`pandera`、`actual`、`keystone`、`refine`）中，对每仓排名前 10 的候选（共 60 条）按 R-A / R-B / R-C 口径进行独立双标：

- **覆盖率**：60 / 60（100%）
- **标注一致率**：50 / 60（83.33%），Cohen's κ = **0.7453**
- **仲裁结果**：`inconsistent` 13、`consistent` 21、`not_fork` 26
- **正式 `precision@10`**：**13 / 60 = 21.67%**（95% Wilson CI：13.12%–33.62%）

| 仓库 | Precision@10 |
|---|---|
| `saleor` | 2 / 10 |
| `oscar` | 1 / 10 |
| `pandera` | 4 / 10 |
| `actual` | 4 / 10 |
| `keystone` | 1 / 10 |
| `refine` | 1 / 10 |

## LLM Judge 参照校准

对照同一批仲裁标签（共 106 条：60 条 top-10 + 50 条负样本为主的独立样本）：

- **Top-10（60 条）**：`inconsistent` 精确率 **75.0%**、召回率 **92.3%**；三分类一致 46/60（76.7%，κ = 0.649）。
- **负样本为主（50 条）**：三分类一致 29/50（58.0%，κ = 0.253）；二元 `fork` 精确率 **29.6%**、召回率 **100%**（对并行实现存在过度判 fork 倾向）。

**结论**：LLM judge 适合作为 top 区域的**一筛 / 待复核入口**，不能作为终审。人工复核（`dv verdict`）仍是权威结论。

## 历史修复召回基准

从上述 6 个仓库的 git 历史中选取 20 个「同一次修复触及 ≥2 个函数」的提交，在 parent 提交上重扫：

- **总体找到**：11 / 20
- **`recall@10`**：0.10（`recall@25`：0.25，`recall@50`：0.25）
- **排名中位数**：55

**诊断**：主要瓶颈在**排序**——共享字面量或符号较少的真实分叉，常被较大的并行 API 组压到靠后位置。

## 合成克隆召回（`dv bench`）

`dv bench` 逐个植入 5 类变异克隆（`copy`、`rename`、`rename_fields`、`const_change`、`rename_fields_const`），用于召回回归检测：

| 夹具 | 算法层 | copy / rename / rename_fields / const_change / rename_fields_const |
|---|---|---|
| `fixtures/tiny` | `samename@1` | 1.0 / 0.0 / 0.0 / 0.0 / 0.0 |
| `fixtures/tiny` | `fieldset@7` | 0.6667 / 0.6667 / 0.6667 / 0.6667 / 0.6667 |
| `examples/shop` | `samename@1` | 1.0 / 0.0 / 0.0 / 0.0 / 0.0 |
| `examples/shop` | `fieldset@7` | 1.0 / 1.0 / 1.0 / 1.0 / 1.0 |
| `examples/shop` | `ast_shape@1` | 1.0 / 1.0 / 1.0 / 1.0 / 1.0 |

## 已知局限

- **极短单行表达式**（如 `x * 0.13` vs `x * 0.15`）若无共享字段符号或字面量，既无 `fieldset@7` 信号，也低于 `ast_shape@1` 的最小骨架阈值（`min_shingles=8`）。
- **改名副本**：`samename@1` 天然漏召回；较长的结构性副本可开启 opt-in `ast_shape@1`。
- **轻量级字面量扫描**：不解析跨行字符串拼接或复杂宏展开。
- **不自动修复、不做旧快照迁移**：协议或结构变更直接升版本号，不迁移旧格式。
