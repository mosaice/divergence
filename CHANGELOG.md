# 变更日志

## [v0.3.0] — 2026-12-24

首个 Rust-First 单二进制正式分发版本。

### 亮点

- **Rust 单二进制主干交付（`dv`）**：静态编译 `tree-sitter`（Python / JS / TS / TSX / Rust）、原生流式二进制 `.scip` Protobuf 解码（移除 `scip.json` 与 Go `scip` CLI 依赖）、内置多语言 `auto` 索引适配器与 `prebuilt`。
- **完整纯 Rust CLI 闭环**：`scan`、`judge`（纯 Rust `ureq` + `rustls` 并发 OpenAI 兼容接口调用）、`verdict`、`snapshot`、`diff`、`report`（含 `pr-md`）、`config show`、`layers`、`adapters`、`doctor`（缺失索引器时直接给出安装命令）、`eval`、`bench`；所有子命令支持 `--help` / `-h`；分发版移除 `demo`（Python 算法验证台保留 `src/divergence/`）。
- **多语言混合仓与 Rust 支持**：默认 `adapter.name = "auto"` 与 `index.profile = "auto"`，自动探测并支持 TS/JS（`scip-typescript`）、Python（`scip-python`）与 Rust（`rust-analyzer scip`）多子索引合并；`fieldset@7` 支持 Rust 词法与常见 trait 排除；`RustProfile` / `AutoProfile` 与跨语言 `tree-sitter-rust` AST IR。
- **多平台分发与在线文档站**：GitHub Releases 5 平台预编译二进制（macOS ARM64/x86_64、Linux x86_64/ARM64、Windows x86_64）+ `SHA256SUMS` + POSIX `scripts/install.sh` 一键安装脚本；上线 FastAPI 风格在线文档站 <https://mosaice.github.io/divergence/>。
- **CI 自检升级**：PR 增量审计（`.github/workflows/divergence-pr.yml`）切换为编译后的 Rust `dv` 单二进制并同时覆盖 Python + Rust 源码；新增方案 A 自动发版流水线（`.github/workflows/release.yml`）。

### 历史变更（合并自未发布阶段）

- **默认多语言自动探测（`adapter.name = "auto"`、`index.profile = "auto"`）**：各适配器自报 `extensions` 与 `detect()`，扫描 `index.include/exclude` 口径内文件自动驱动一个或多个 SCIP 适配器（支持多子索引流式合并与 `--skip-index`）；缺工具显式报错不静默漏扫；默认 `index.exclude` 新增 `r"/target/"`；`meta["adapter"]` 规范化排序（如 `scip-python+scip-rust`）。
- **Rust 语言支持**：新增 `adapters/scip_rust.py`（支持根目录与子目录 `Cargo.toml` 并归一化 `relative_path`）；新增 `RustProfile`（`rs`）与 `AutoProfile`（`auto`，按文件扩展名路由），`typedecl.py` 兼容 Rust `#[derive(...)]` 属性与文档注释。
- **`scipdesc.py`**：支持无反引号模块前缀的 Rust 符号（`mod_a/fn().`、`mod_a/Struct#`）与 5 段式描述符保留反引号内空格。
- **`ast_engine.py` + `pyproject.toml`**：可选依赖组 `divergence[ast]` 新增 `tree-sitter-rust`；映射 Rust 节点至同一规范 IR，解锁 Rust `ast_gate` / `producer_consumer` 及 Python ↔ Rust 跨语言 AST 骨架比对。
- **`fieldset@7`（替换 `v6`）**：`literal_tokens` 区分 Rust 词法模式（生命周期 `'a`、原始串 `r#"..."#`、嵌套块注释、`#[...]` 属性跳过、区间 `1..10`、数值后缀 `0.13_f64`）；`_COMMON_IMPL_BASES` 补充 Rust 标准库与 serde 常见 trait。
- **离线夹具与测试**：新增 `tests/fixtures/tiny_rs/` 与 `tests/test_rust_polyglot.py`（覆盖 Rust 单仓与 Python+Rust 混合仓端到端扫描）。

## 已合并（PR #19：核心算法升级 — 统一跨语言 AST + SCIP 继承信号）

- **统一跨语言 AST 引擎（`algorithms/ast_engine.py`）**：新增可选依赖组 `divergence[ast]`（`tree-sitter`，覆盖 Python/TS/TSX/JS，不入 git 二进制）；未安装时 Python 自动回退标准库 `ast`，双后端降维到同一精简规范 IR；`ast_backends` 记入 `work/meta.json` 与 `snapshot.meta` 并在 `diff.comparability` 作软提示（不进口径指纹）。
- **`fieldset@6`**：新增 `scipdesc.method_owners` 零碰撞提取 SCIP `relationships.is_implementation` → 软信号 `same_base_impl`；新增严格数值常量分歧 `numeric_diff` / `diff_numbers`（保留 `literal_diff` 兼容）；候选级按需 AST 规则门控（`ast_gate=True`，自动剔除纯 getter / CLI 接线壳），`self-check` 双后端一致并降至 **71**。
- **`ast_shape@1`（可选层）**：归一化 AST 2-gram 结构骨架召回（倒排索引 + 长度剪枝 + `heapq` Top-K），专治全变量/字段改名副本。
- **`overlap@7`**：融合多层印证、`numeric_diff`（`producer_consumer` 时不触发加分）、`ast_skel_sim`、`ast_dec_shared == 0` 软罚（严格守卫 `is not None`）、`same_base_impl` 软罚与 `producer_consumer` 写→读反向互补软罚（`-0.14`）。
- **生产者-消费者定向降噪（`ast_engine.group_producer_consumer`）**：双后端（`tree-sitter` / Python `stdlib-ast`）提取统一 `write_keys` / `read_keys`；写方→读方反向互补组在 `bundle` 附加 `producer_consumer` 信号，在 `pr-md` 自动降级至折叠表标注「写→读」。
- **`protocol.VERSIONS["bundle"]` 2→3**：材料包头部按需附加 `- signals:`（不含 `cid`）；`render.py` 仅 `numeric_diff=True` 报数值分歧并新增 `_PROTOCOL_MARKERS` 白名单；修复 `bench.py` 克隆扩展名硬编码 `.ts`。
- **`algorithms/__init__.py`**：`SOURCES` 做 `normpath` 与 `algorithms/` 目录边界校验。

### 破坏性变化（不保留兼容）
- 候选算法只保留当前版本实现：`fieldset@4`、`overlap@5`、`name_sim@1`、`samename@1`。
  旧版 `fieldset@1` / `overlap@1` 代码与注册已删除，配置里显式写 `"version": 1` 会报错；
  不提供旧版本切换或迁移代码。
- `protocol.VERSIONS["bundle"]` 1→2（成员超上限时列出被省略成员 `文件:行:名字`），
  `bundle_sha` 会变：旧 `.divergence` 下的 AI 判断会 stale（人工结论按稳定 `key` 归属不过期），需重跑 `scan` / `judge`；
  跨算法版本 / `impl_sha` / bundle 协议的 `dv diff` 直接判不可比。

### 算法（当前版本）
- `fieldset@4`：字面量特征（`num:`/`str:`，支持 hex/下划线/科学计数、保留负号、
  跳过模板字符串与正则字面量、TS `#private` 不当注释、Python `#` 注释、Python `//`
  不当注释；过滤 0/1/布尔/null）、同文件单元配对、complete-link 聚类防链式混合；
  诊断 `literals_missing_files` / `literals_truncated_units`。
- `overlap@5`：跨层 Jaccard 重叠、按来源分层保覆盖截断并报告省略成员、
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
- 文档/协议示例同步到当前版本（`bundle: 2`、`fieldset@4`、`overlap@5`）。

### 排序修复与评估升级（PR #5 后续）
- `fieldset@4`：配对/组 score 改为非饱和证据分（weighted Jaccard + 共享特征数 + 字面量加成），
  修复旧 `min(sidf/ta, sidf/tb)` 恒为 1.0；group extra 带 `shared/idf/has_literals`。
- `overlap@5`：evidence tier（fieldset∩samename > fieldset > 其它；仅 samename 降后）→
  跨文件优先（同文件降权）→ 证据分 → 字面量 → 归一化 → `size` 升序；候选 `score` 为证据强度，
  `extra` 标 `same_file/has_literals/strength`。
- 评估：`dv eval` 增加分层 precision（layer/score/size/same_file/strata）与
  `--second-labels` 一致率/kappa；新增 `scripts/eval_sample.py`（分层抽样骨架）、
  `scripts/synthetic_eval.py`（真实函数注入半合成 recall@10/25/50）。
- `examples/real/` 更新 before/after、分层 120 条/仓、半合成 recall、一致率/kappa、
  真实代码注入案例（`actual/injected-case.md`）；结论仍为负结果（top-50 0/300，不能宣称高精度）。

### 评分/排序 v4 与评估升级（真实样例跟进）
- `fieldset@4`：符号与字面量特征分离：`symbol_sim`（符号特征 weighted Jaccard）与
  `literal_sim` 分开，`literal_diff_signal` 对字面量缺失/不同单独加分；不再用混合特征
  weighted Jaccard 让改常量拉低相似度；配对资格允许「共享符号 + 字面量差异」；group extra
  增加 `shared_symbols/shared_literals/symbol_sim/literal_diff_signal/full_equal`。
- `overlap@5`：排序按证据强度 `rank_strength = strength - 0.005*(size-2)
  + 0.03*(fieldset∩samename)`（size 弱惩罚），tier 只把无 fieldset 的 samename-only 降后；
  候选 extra 增加 `rank_strength`。
- `scripts/synthetic_eval.py`：注入点改为真实重复组（consistent fieldset size≤3 + 排序靠前
  fieldset 小组），克隆保留函数名只改常量/分支；新增 `error_analysis`（not_candidate /
  ranked_low / hit）；聚合 6 仓 48/变体 recall@10：copy 0.729、const 0.646、branch 0.729（const/branch 达 ≥0.60；copy 未达 0.80，错误分析：copy 1 not_candidate + 12 ranked_low；recall@25/50 0.938/0.958）。
- `examples/real/consistency/`：50 条规则化两遍双标 + 分歧仲裁（一致 88%，kappa 0.359；
  非独立人工双标）；`actual/historical-case.md`：历史修复提交 5359007d（AQL 转义）被召回但
  排名 217/1024；`actual/injected-case.md` 更新为当前排序第 16/1024。
- 真实仓库 top-50 精度仍 0/300（负结果基线保留）；自检基线随 fieldset@4/overlap@5 更新。

### 历史修复基准 + 噪声归类（PR #7 跟进）
- `scripts/historical_bench.py` + `examples/real/historical/`：在 6 仓库历史中挖出 20 个
  「同一修复触及 ≥2 函数」的提交，替换 repair 相关文件为 `commit^` 版本重建索引后扫描；
  结果（fieldset@4+overlap@5）：found 11/20，recall@10/25/50 = 0.10/0.25/0.25，median 55
  （目标 ≥0.5/≤30 未达标，诚实记录）；记录每条 case 的 matched/missing（漏第几处）与调排序尝试。
- `examples/real/historical/README.md` 根因：9/20 函数仅共享对称但不同的字面量/1 个字段；
  同组候选常被 symbol-rich 并行后端压到 100+；score 调权（generic 惩罚/同名/literal_diff boost/
  external symbols）未提升 recall@10 到目标。
- `examples/self-check/classification.md`：74 个自检基线逐条归类（算法内部/脚本/布局配置/
  适配器并行 API/工具函数共享形状 8 类），无确认真实同规则不同行为；新增
  `scripts/historical_bench.py` 加入 self-check exclude 防止噪声继续增长。
- `examples/real/consistency/report.json` 补混淆矩阵与 raw agreement（88%，kappa 0.359）；
  说明无法启动两个独立人类标注者（codex 无认证），当前仍为规则化两遍，已标记未验证。
- `examples/real/historical/precision10.jsonl`：6 仓 top-10 逐条规则/人工判，0/60 命中已知历史修复对。

### 独立双标 + 真实正样本 c075 + merge 组污染修复
- 独立双标落库 `examples/real/consistency/independent/`（两个独立 pi 会话，非 human double-blind）：
  A 6/4/40、B 3/1/46、一致 42/50=84%（kappa 0.373）；仲裁后 inconsistent 1 / consistent 7 / not_fork 42。
  唯一确认真实正样本：actual c075 `getSyncError`（分支/参数缺失，rank 75/1024，top-100 内），
  写入 `examples/real/actual/real-case-c075.md`；旧 labels 改名 `labels_legacy.jsonl`（legacy:true），
  新 `labels.jsonl` 仅采用独立双标 sample；旧 0/720 降级 legacy。
- `R-A/R-B/R-C` 三条仲裁规则写入 `docs/eval.md`；`precision10.jsonl` 改为 labels 口径（top-10 已覆盖
  仅 4 条/unlabeled 56，precision 0/4）；历史基准只报 recall（cancel 旧 0/60 错口径）。
- `overlap@5`：跨层 merge 改 cluster 级 **complete-link**（两 cluster 内任意两条来源组两两重叠
  ≥阈值才合并），修复组污染链式合并；`fieldset@4` 不变；219 tests（+1 组污染测试）OK；自检 74/74。
- 历史基准（overlap@5）：found 11/20，recall@10 0.10、@25 0.25、@50 0.25，median 55；
  c075 rank 75，仍未进 top-10（目标未达，如实记录）。

### 止损收口：top-10 独立双标 + judge 审计/prompt_sha + 校准骨架 + 文档
- 6 仓 top-10 共 60 条由两个互不通气独立 pi 会话按含 R-A/R-B/R-C 的 `RULES.md` 完整双标
  （`examples/real/consistency/top10/`）：一致 50/60=83.33%，kappa 0.7453；仲裁后
  inconsistent 13 / consistent 21 / not_fork 26；覆盖率 60/60=100%；
  **正式 precision@10 = 13/60 = 21.67%**（95% Wilson CI 13.12%–33.62%）。
- 各仓 `labels.jsonl` 并入 top-10 独立标签（重标冲突 pandera c005 以本轮双标为准），
  `eval.json` 与 `metrics.json["eval"]`/`top10_double` 重算；`precision10.jsonl` 改为 labels 口径。
- 旧 0/720 单 agent 标签继续 legacy；README/README.zh-CN 顶部改为止损口径：
  候选队列 + 人工复核账本；列 6 仓候选数/耗时、top-10 precision、独立双标 1/50（c075 rank75）、
  历史基准 recall@10=0.10/median55、judge 未验证（缺端点）与三条未验证项。
- judge prompt 写入 R-A/R-B/R-C 并冻结；`judge@2` 落盘 `prompt_sha`，快照 `meta.judge` 记录
  prompt_sha/models/judged，条目 `ai` 保留 model/prompt_sha/judged_at；`prompt_sha` 不进入扫描
  fingerprint，但绑定 AI 判定 stale，并在 `diff.comparability` 对 prompt/model 不同给 warning；
  `snapshot` 协议 2→3、`judge` 协议 1→2，文档同步。
- 新增 `scripts/judge_calib.py` + `examples/real/consistency/judge_calib/`（106 条 manifest +
  无端点占位 report，明写 judge 未验证缺端点）；新增 provider usage/prompt_sha、snapshot 审计、
  stale prompt、diff warning、judge_calib 与真实评估产物测试。

### judge 参照校准（magpie group/standard，106 条真跑）
- `examples/real/consistency/judge_calib/` 从占位改为真实参照结论：106/106 判定落库
  `judgments/<repo>/<key>.json`，`report.json` verified=true、model=group/standard、
  endpoint=http://127.0.0.1:3425/v1、prompt_sha=2c2b6a46…、106/106 validate 通过。
- top-10 60 条：inconsistent precision 75.0% / recall 92.3%，三分类一致 46/60=76.7%、
  kappa 0.649；fork binary precision 73.3%/recall 97.1%；独立 50（负样本为主）：fork
  precision 29.6%/recall 100%、三分类一致 29/50=58.0%、kappa 0.253（过度判 fork）；
  union 106：三分类一致 73/106=68.9%、kappa 0.521、inconsistent precision 54.2%/recall 92.9%；
  c075 正确判 fork/no/high（3 条 diff_points）。
- 定位：top-10 区域一筛/待复核入口，不是终审；高置信 fork 仍须人工复核。README/README.zh-CN
  顶部 judge 状态改为参照结论并同时列两组数字；docs/protocol/30-judge、docs/eval、docs/algorithm
  同步；记录 refine 40KB 材料包默认 timeout 120 超时、600 重跑成功的运维建议。
- `scripts/judge_calib.py` 新增 `--judgments-root` 对已保存 50-judge 汇总与 per_split
  (union/top10/indep50) 指标；fork+unknown 校准映射为 consistent；补保存判定/报告断言测试。

### 对抗审查整改与文档收口（PR #12–#16）
- **PR #12**：加固 `ai-review.yml`（`.base` 隔离运行、secret 下沉）、`ai_review.py`（扩充脱敏、动态围栏、输出转义、空 `diff_files` 防护、限制 `http/https`）、`ci.yml`（`env:` 传递 + `scip` v0.10.0 SHA-256 校验）、`gate.py` `HIGH_RISK`、`divergence.json` exclude 正则及 `test_architecture.py` AST 护栏。
- **PR #13**：修复 `judge/run.py:plan()` `prompt_sha`/`versions.judge` 缓存裂脑、`files.py`/`config.py`/`layout.py` 路径穿越、`config.env()` 密钥隔离、`provider.py` scheme/重定向/读上限、`bundle.py` 动态围栏、`judge.validate()` 结束行/ref/`bool` 校验、`jsonio`/`store`/`pipeline` 原子写盘及 Python 3.9 `HTTPError.close()` 兼容。
- **PR #14**：算法升级 `fieldset@5`（Python 三引号跳过、`.5` 浮点、Decimal 防展开、双边 `literal_diff`、修 `sym_union==0` 双倍计权）、`overlap@6`（截断按 `member_key` 去重、排序接入 `literal_diff`）、`name_sim@2`（`max_token_df=100`）；加固 `contract.py`/`profiles.py`/`typedecl.py`/`dataset.py`；自检基线 78 → 72。
- **PR #15**：清理 146 个废弃/不可复现评估转储文件（`examples/real/` 2.95 MB → 844 KB），脱敏本机环境泄露，修正文档数值矛盾并解耦评估测试。
- **PR #16**：清理 `README.md` / `README.zh-CN.md` 顶部内部止损日记并修正自相矛盾，全线对齐 `docs/` 与协议文档。
