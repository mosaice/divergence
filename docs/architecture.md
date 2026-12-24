# 架构与约束（architecture）

这份文档规定**模块怎么分层、谁可以依赖谁、什么绝不能做、新能力从哪个入口加、
常量/版本/参数各自归谁**。它不是建议：`tests/test_architecture.py` 会把这里的大部分规则
变成会失败的测试。**改规则 = 同时改这份文档 + 改测试，并在提交信息里写原因。**

数据格式与字段口径在 `docs/protocol/`；算法的契约、版本、参数与 bench 在
`docs/algorithm.md`。

## 1. 设计目标（按优先级）

1. **确定性优先（确定性外壳 + 受限 AI 裁决槽位）**：确定性代码作为外层 Harness 承担全部确定步骤（索引、候选、材料包、状态、快照、对比）；
   模型只落在受限的语义裁决槽位里，状态永远由脚本算。
2. **协议可替换**：每个阶段读写 `.divergence/` 下的文件；换索引器、换模型（裁决槽位）、换报告
   格式都不牵动别的阶段，协议、状态和历史结论依然成立。
3. **算法独立、带行为版本**：候选算法是纯函数模块，按 `name@version` 标识与选择，
   输出同格式、过同一合同（`algorithms/contract.py`）；**只注册当前版本实现**。
4. **演进优先、不背兼容包袱**：数据带命名版本（`protocol.VERSIONS`），算法带行为版本
   与实现指纹；不写旧格式迁移代码、不保留旧算法实现，结构/行为变了就升版本、旧数据不再混算。
5. **可复核**：任何结论都能追到「哪份材料包（`bundle_sha`）+ 哪个算法@版本 + 哪个模型/哪个人」。
6. **Rust 单二进制主干 + Python 验证台**：主干交付为 **Rust 单二进制 `dv`**（`rust/`，静态编译 `tree-sitter`、原生流式二进制 `.scip` 解码、内置 `auto` 适配器、完整 `scan`/`judge`/`verdict`/`snapshot`/`diff`/`report`/`config`/`layers`/`adapters`/`doctor`/`eval`/`bench` CLI 与子命令 `--help`；分发版不含 `demo`）；Python（`src/divergence/`）同仓保留为算法快速验证台，复用同一二进制 `index.scip` 协议，不再背负「零必需依赖」交付包袱。文档站由 `mkdocs.yml` 单源复用 `docs/*.md` 生成。**对 agent 友好**：单一来源、显式入口、可执行约束。

## 2. 分层（事实，也是规定）

数字越小越底层；**只允许依赖同层或更底层**。

| 层 | 模块 | 职责 |
|---|---|---|
| **L0 内核** | `protocol` `params` `scipdesc` `model` `layout` `config` `log` `indexfile` `jsonio` `langs` `files` | 协议版本/标准常量（读 `spec/protocol.json`）、参数 Spec、SCIP 描述符语法、成员地址与稳定 key、目录布局、配置、日志、索引读取、JSON 读写、跨语言规范/词法内核（读 `spec/languages.json` 与 `spec/ast_ir.json`）。**不依赖任何内部模块** |
| **L1 产出** | `algorithms/*` `dataset` `profiles` `adapters/*` `typedecl` | 候选算法（可多版本）、算法输入 `Dataset`、语言档案、索引适配器、类型定义一节 |
| **L2 阶段** | `bundle` `judge` `store` `diff` `render` `settings` `bench` `eval` | 材料包、判断协议与编排、快照/汇总、两期对比、渲染、配置→生效设置、基准、真实标注评估 |
| **L3 编排** | `pipeline` `cli` `doctor` `demo` `__main__` | 串阶段、参数解析与输出、退出码、环境自检、离线 demo |

依赖方向（实际）：只能向下。

```text
cli ─┬─ pipeline ─┬─ adapters ── indexfile
     │            ├─ algorithms ── scipdesc / params ── protocol / model
     │            ├─ dataset ── indexfile
     │            ├─ bundle ── typedecl ── profiles
     │            └─ store ── judge.state_of
     ├─ judge.run ── judge.provider ── urllib         # 唯一网络点
     └─ settings ── algorithms / bundle / profiles / params / protocol
```

**显式禁用**（`test_deny_boundaries` 逐模块检查）：

| 模块 | 不得依赖 |
|---|---|
| `algorithms` | 除 L0 里的 `protocol/params/scipdesc/model/langs` 外的一切（尤其 `config/layout/log/dataset/adapters/typedecl/profiles/bundle/judge/store/diff/render/settings/pipeline/cli`） |
| `dataset` | `config/algorithms/typedecl/profiles/adapters` 及所有 L2/L3 |
| `adapters`, `typedecl` | `algorithms/store/judge/bundle/diff/render/settings/bench/pipeline/cli` |
| `judge` | `store/bundle/typedecl/algorithms/adapters/diff/render/settings/pipeline/cli` |
| `bundle` | `store/judge/diff/render/settings/algorithms/adapters/pipeline/cli` |
| `store` | `diff/render/settings/bundle/algorithms/adapters/typedecl/pipeline/cli` |
| `diff`, `render` | `store/judge/bundle/cli/pipeline` 等（见测试表） |
| `settings` | `store/judge/diff/render/pipeline/cli/adapters/typedecl/dataset` |
| `bench` | `store/judge/diff/render/pipeline/cli` |

> 教训：曾出现 `judge/run.py` 为了读 `bundles.json` import `store`，而 `store` 又 import
> `judge.state_of` 的双向依赖。现在 judge 走 `layout.bundles_json`，算法走 `Dataset`/`params`。

## 3. 模块职责一句话

| 模块 | 一句话 |
|---|---|
| `protocol.py` | 从 `spec/protocol.json` 加载 `VERSIONS`（命名协议版本）与协议标准常量（组成员下限、证据条数、标题上限、枚举、五态、退出码）的唯一来源 |
| `params.py` | `Spec(type, default, min, max, choices, doc)` 与 `resolve(specs, overrides, where)`、`canonical()` |
| `scipdesc.py` | SCIP 符号描述符语法唯一实现（`desc_of/top_name/type_name/field_owners/method_owners/short_name/range_lines`） |
| `model.py` | 成员串 `文件:起-止:名字` 解析/格式化、稳定 `key`、重叠率、`cid` |
| `layout.py` | `.divergence/` 下所有路径的唯一拼装处（含按 key 命名的材料包/判断路径、`eval/labels.jsonl`） |
| `config.py` | `DEFAULTS` 唯一来源（**只含选择/口径/运营项，不含算法参数默认值**）、加载、`kept(path)`、`with_overrides` |
| `jsonio.py` / `indexfile.py` / `langs.py` / `log.py` / `files.py` | JSON(L) 读写 / 原生二进制 `.scip` Protobuf 流式解码与合并（`MAX_DOCUMENT_BYTES = 128 MiB`、支持 `merge_scip_files` 与 `resolve_scip_paths` 越界校验）/ 跨语言规范与纯词法内核（读 `spec/languages.json`、`spec/ast_ir.json`，提供扩展名映射、围栏语言、Rust 词法与数值解析辅助）/ stderr 日志 / 源码按行读取 |
| `dataset.py` | 算法输入：`Dataset(scip_path, kept, repo=None)`、`ListDataset(docs, kept, repo=None, sources=None)`（含只读源码行 `lines(path)`） |
| `algorithms/__init__.py` | 版本化注册表：`name@version`、resolve、`impl_sha`、`describe` |
| `algorithms/contract.py` | 输出格式合同：`normalize_group(s)`、`validate_candidate(s)` |
| `algorithms/samename/v1.py` | 同名顶层定义层 |
| `algorithms/ast_engine.py` | 纯内存跨语言 AST 引擎（Tree-sitter 可选 + Python stdlib `ast` 零依赖回退，输出统一 canonical IR） |
| `algorithms/fieldset/core.py` + `v7.py` | 同字段 + 字面量（含 Rust 词法模式与常见 trait 排除）+ 严格数值分歧 + SCIP `is_implementation`（`same_base_impl`）+ 候选级按需 `ast_gate` 规则门控 + 读写角色 `producer_consumer` 软信号 |
| `algorithms/ast_shape/v1.py` | 归一化 AST 2-gram 骨架层（抗全改名副本，opt-in，不进默认 layers） |
| `algorithms/merge/overlap_v7.py` | merge：cluster 级 complete-link 跨层合并（Jaccard）、按 `member_key` 去重分层截断、来源内分数归一化、融合 AST/SCIP 软信号的排序、`cid/key`、`sources` |
| `algorithms/name_sim/v2.py` | 标识符 token containment 相似层（带高频 token 上限 `max_token_df`，opt-in，不进默认 layers） |
| `adapters/*` | 索引产出：`scip-typescript`、`scip-python`、`scip-rust`、`prebuilt`（自报 `extensions` 与 `detect()`；默认 `adapter.name = "auto"` 按口径内文件自动探测并支持多子索引合并） |
| `profiles.py` | 语言档案：类型声明识别 + 签名扫描（扩展名与共享词法辅助来自 `langs.py`；内置 `ts` / `py` / `rs` / `auto`） |
| `typedecl.py` | 材料包末尾「类型定义」一节（口径由 profile 决定） |
| `bundle.py` | `PARAMS`（材料包参数）与渲染/落盘：`<key>.md` + `bundles.json` |
| `judge/__init__.py` | 字段校验 `validate`、状态推导 `state_of`、回复 JSON 抽取 |
| `judge/provider.py` | OpenAI 兼容 `/chat/completions`（唯一网络点） |
| `judge/run.py` | 判断编排：按 key 缓存/失效、重问、落 `<key>.json` |
| `store.py` | 人工结论（按 key）、`build_forks`（`stale` 检测）、`collect`、快照（绑定 HEAD） |
| `diff.py` | `PARAMS`（对比配对阈值）、两期配对、可比性（版本/实现指纹/参数）、渲染、`has_action` |
| `eval.py` | 真实标注评估：`load_labels`、`evaluate`（precision@k / AI 改判率分桶 / 堆积 / origin）、文本渲染 |
| `render.py` | 快照 → text / md / json |
| `settings.py` | 配置 → 生效设置（算法解析、参数解析、运营项校验、**fingerprint 唯一计算处**）；`index.profile` 只在 `bundle.types=true` 时要求存在 |
| `bench.py` | 基准：植入克隆召回、标签口径（只计当前候选且 `bundle_sha` 新鲜的判断，孤儿/过期单列）、成本 |
| `scripts/dataset_build.py` | 真实仓库数据集骨架：提交级 AI/人类 trailer 分布 + `labels.jsonl` 骨架（不做行级 blame） |
| `pipeline.py` | scan 编排：索引 → 各算法（按注册表）→ merge → 材料包；写 `work/meta.json` |
| `doctor.py` | 环境自检（配置可解析性 + 工具链 + 仓库；返回行，不退出） |
| `cli.py` | 参数 → 调阶段 → 输出 → 退出码。**不放业务规则** |
| `demo.py` | 离线自包含 demo：把 `examples/shop` 拷进临时 git 仓库，跑 scan → canned judge → 快照 → 报告（不需要 Node/SCIP/网络） |

## 4. 常量、版本、参数各归其位

| 类 | 例子 | 唯一位置 | 可配置 | 进 fingerprint |
|---|---|---|---|---|
| **协议版本** | `VERSIONS = {candidates:2, bundle:3, judge:2, snapshot:3}` | `spec/protocol.json` → `protocol.py` | ❌ | `versions.candidates` 进 |
| **协议标准（冻结）** | `GROUP_MIN_MEMBERS=2`、`MIN_EVIDENCE=2`、`MAX_TITLE=25`、枚举、五态、退出码 | `spec/protocol.json` → `protocol.py` | ❌ | 通过 schema 版本体现 |
| **跨语言词法 / IR 规范** | 扩展名映射、围栏语言、常见字面量/基类、Rust 数值后缀、tree-sitter IR 映射表 | `spec/languages.json`、`spec/ast_ir.json` → `langs.py` | ❌ | 随算法 `impl_sha`/版本体现 |
| **算法默认参数** | `fieldset.min_shared=2`、`overlap.cross_layer_overlap_min=0.5`、`max_members=30` | 拥有者的 `PARAMS`（`algorithms/*`、`bundle.PARAMS`、`diff.PARAMS`） | ✅ 配置覆盖（`layers[].params` / `merge.params` / `bundle`）；`diff` 也可 CLI 覆盖 | ✅ 生效值进 |
| **协议/口径选择** | `layers`、`merge`、`index.include/exclude/profile` | `config.DEFAULTS` | ✅ | ✅ 进 |
| **运营旋钮** | `adapter.node_heap_mb`、`judge.{endpoint,model,api_key_env,parallel,timeout_sec,retries}`、`bundle.limit` | `config.DEFAULTS` | ✅（env 可覆盖 toolchain/config 路径） | ❌ 不进 |

- `DEFAULTS` 字面量只允许出现在 `config.py`；`PARAMS = {...}` 字面量只允许出现在
  `algorithms/*`、`bundle.py`、`diff.py`；协议常量只允许出现在 `protocol.py`。
- 算法/owner 模块里**禁止** `params.get(key, 字面量)`（默认值只在 `PARAMS` 一处）。
- 配置里读的每个 `cfg.get("x.y")` 键必须存在于 `config.DEFAULTS`（防手滑回退默认值）。
- 覆盖校验：未知键、类型错、越界、非法取值 → `ParamError`（带 `where` 与可用键）。
- 配置类型校验入口：`index.include/exclude`（必须字符串数组）与 `index.profile` 在
  `Config.__init__` 抛 `ConfigError`；`adapter.*` / `judge.*` 运营项（类型与范围：
  `node_heap_mb ≥1`、`parallel ≥1`、`timeout_sec >0`、`retries ≥0`）在
  `settings.resolve` 抛 `ParamError`；算法/merge/bundle 参数走 `Spec` 校验。
- `index.profile` 只在 `bundle.types=true` 时要求是已登记档案；关掉类型定义节后没有
  档案的语言也能跑候选层（fingerprint 里 profile 记 `null`）。

## 5. 硬不变量（必须保持；改它们要改测试和协议文档）

1. **状态只由 `state_of(ai, human)` 算**。模型输出里出现 `state` 不被采信。
   人工优先；人给了 `verdict` 后一致性只听人的。
2. **判断方只读材料包**。`extra_reads` 必须为 0；`evidence` 等文本里的 `文件:行` 必须落在
   材料包显示窗口（成员本体 ± `bundle.context`）。
3. **候选身份 `key`** = 成员「文件:名字」集合的 sha1[:16]；行号与顺序不参与。
4. **材料包按 `key` 命名**（`<key>.md`），内容不含 `cid`；**判断按 `key` 存**
   （`50-judge/<key>.json`，内含 `key/cid/bundle_sha/versions`）。换算法版本/重排 `cid`
   不影响已有判断的归属。
5. **判断绑定材料包内容**：`bundle_sha` 不等于当前 `bundles.json[key]` → 该 AI 判断在
   汇总/快照里记 `stale: true`、`ai` 记空，不参与状态；人工结论只按 `key` 归属。
6. **快照绑定提交**：HEAD ≠ 扫描时记录的 commit → 拒绝存档（`--force` 才写并标 `forced`）；
   清单按存档顺序；快照不可变（`versions/algorithms/fingerprint` 记全）。
7. **算法是纯函数**：只拿 `(data, params)`，返回 `groups/candidates + diagnostics + artifacts`；
   不读配置、不写文件、不打印、不联网；输出必须过 `algorithms/contract.py`。
8. **算法版本与实现指纹**：行为变 → `VERSION += 1`；`impl_sha` 随每次运行记录；同版本但
   `impl_sha` 不同 → `diff` 判不可比并报「同版本实现已变」。算法组合/参数的差异也在
   可比性里给出具体原因。
9. **单一来源**：见第 4 节表。
10. **只有 `cli` 写 stdout / 决定退出码**；进度走 logger（stderr）。**只有 `judge/provider.py`
    碰网络**。工作目录 `.divergence` 只在 `layout.py` 拼。
11. **语言知识边界**：SCIP 描述符语法在 `scipdesc.py`（SCIP 规范，跨语言）；声明式语言/词法/AST IR 规则与共享词法扫描在 `src/divergence/spec/*.json` + `langs.py`；类型声明与签名扫描在 `profiles.py`；路径口径在配置 `index.include/exclude`。
12. **演进规则**：改字段结构 → 升 `protocol.VERSIONS[...]` + 改 `contract.py`/文档；
    改算法行为 → 升算法 `VERSION`；只调运营旋钮 → 不动版本。
13. **只读命令不写盘**：`report` / `diff` / `eval` / `config show` / `layers` / `adapters` /
    `doctor`（以及 `bench`，除 `--out`）不得创建 `.divergence/` 或任何文件；
    目录只由写盘阶段（`scan` / `judge` / `verdict` / `snapshot`）按需创建。
14. **算法异常边界**：算法 `run()` 抛异常、返回非 dict、或输出违反 `contract`
    （`normalize_groups` / `validate_candidates` 抛 `ContractError`）→ `pipeline` 统一转
    `ScanError`（退出码 2，消息带算法标签），不得把 traceback 漏给用户。

## 6. 运行时组织（真实写法）

`dv scan` 在**一个进程里顺序**跑：适配器 → 各候选算法（按配置顺序）→ merge 算法
→ 材料包。每个算法返回的 `diagnostics` / `artifacts` 落 `20-layers/<name>@<版本>/`；
`diagnostics.json` 也落 `20-layers/merge-<name>@<版本>/`。`work/meta.json` 记
`versions / algorithms[{name,version,params,impl_sha}] / fingerprint / bundle / index / timings / ast_backends`（`ast_backends` 不进 fingerprint；`diff.comparability` 对跨后端给 warning）。

`dv judge` / `dv verdict` / `dv snapshot` / `dv diff` / `dv report` 只读落盘文件
（索引、候选、材料包、`bundles.json`、`<key>.json`、快照），不依赖 scan 进程内存。
`dv config show` 只读配置并解析，不写盘。`dv bench` 只读索引（+ 可选读候选/判断目录）。
`dv scan` 重跑会清理 `20-layers/` 下未选中的旧算法目录，并在重写某算法目录前先清空
（避免旧 artifacts 残留）。

## 7. 新能力从哪个入口加（只改这些地方）

| 需求 | 入口 | 不要动 |
|---|---|---|
| 算法行为升级 | 新建 `algorithms/<name>/v<N>.py`（写 `VERSION`/`PARAMS`/`SOURCES`）→ 删除旧版本文件与注册 import → 在 `algorithms/__init__.py` 只 import 新版本 + 更新 `docs/algorithm.md` 参数表（**不保留旧版本共存/兼容**） | merge、bundle、judge、store |
| 新算法（新层/新 merge） | 新目录 `algorithms/<name>/v1.py` + 注册 import（或 `merge/<name>_v1.py`） | `pipeline`/`settings`/`contract` 都不用改 |
| 调默认参数 / 加参数 | 拥有者 `PARAMS` 里的 `Spec`（默认值唯一处）；配置只写覆盖 | 不要在 `config.DEFAULTS` 写算法默认值；不要在 `run()` 里写 `params.get(k, 字面量)` |
| 新语言 / 索引器 | `adapters/<名>.py`（`@register`）+ `index.include/exclude` + 必要时 `profiles.py` 档案 | 算法、bundle、judge、store |
| 新模型服务 | 兼容 OpenAI `/chat/completions` 只改配置；否则改 `judge/provider.complete()` | validate、state_of、快照 |
| 新报告格式 | `render.py` + `cli.cmd_report` 的 `--format` | 快照结构、协议 |
| 新配置项 | `config.DEFAULTS`（选择/口径/运营）；算法参数→`PARAMS` | 各模块自建默认值 |
| 新命令 | `cli.build_parser()` + 薄 `cmd_*`；编排进 `pipeline.py`/`judge/run.py` | 业务规则进 cli |
| 改判断字段 / 状态 | `protocol.py` + `judge/__init__.py` + 协议文档 + 测试 + 升 `VERSIONS["judge"]` | 另写一份枚举 |
| 改候选 / 快照结构 | `protocol.VERSIONS` + `algorithms/contract.py` / `store.py` + 协议文档 + 测试 | 旧快照兼容代码（不写） |
| 加评估口径 | `bench.py`（固定 seed、离线） | 不要在网络里做 bench |
| 改/加 demo 示例 | `examples/shop/`（`src/` + `index.scip` + `judge/canned.json`）+ `src/divergence/demo.py`；`tests/test_demo.py` 守离线可跑与示例不失真 |

## 8. 运行时与 Rust-First 单二进制主干演进

项目主干交付已切换为 **Rust 单二进制（`rust/`，命令 `dv`）**，Python（`src/divergence/`）
保留在同仓作为算法快速原型验证台：

- **统一原生二进制 `.scip` 协议**：Rust（`rust/src/indexfile.rs`）与 Python
  （`src/divergence/indexfile.py`）均直接流式解码原生 Protobuf `.scip` 文件
  （`MAX_DOCUMENT_BYTES = 128 MiB`），不再调用外部 Go `scip` 二进制或转储 JSON。
- **跨语言共享边界**：仅共享声明式规范 JSON（`src/divergence/spec/{protocol,languages,ast_ir}.json`，
  Rust 编译期 `include_str!` 直接内嵌）与离线二进制样本仓（`examples/shop/index.scip`、
  `examples/edge/index.scip`、`tests/fixtures/*/index.scip`）；不背跨运行时快照兼容包袱。
- **实测性能（本仓库 `release` 8.3 MB 单二进制）**：Rust 二进制 `index.scip` 扫描
  **48 ms / 20.9 MB RSS（81 候选）**，对比旧 Python `scip.json` **630 ms / 136.7 MB RSS（77 候选）**，
  提速 **12.6×**、内存降低 **6.6×**，对 Python 候选召回 **77/77（100%）**。
- **已落地阶段**：
  - **Phase 1**：`rust/` L0 内核（`protocol` / `langs` / `scipdesc` / `model` / `pathutil` /
    `config` / `layout`）+ 原生流式二进制 `.scip` 解码器。
  - **Phase 2**：核心扫描引擎 + `rayon` 并行 + 静态编译 `tree-sitter-{python,javascript,typescript,rust}`
    + `dataset` / `ast_engine` / `algo/{samename,fieldset,ast_shape,overlap}` / `profiles` /
    `typedecl` / `bundle` / `scan` / `dv scan`。
  - **Phase 3A（当前）**：全仓全面切换纯二进制 `.scip`（移除 JSON 索引回退、外部 `scip`
    命令行与 `ijson`），并落地 Rust `adapters/`（`auto` 多语言自动探测 + `scip-rust` /
    `scip-python` / `scip-typescript` / `prebuilt`）与零配置 `dv scan`（已用真实
    `rust-analyzer scip` 端到端验证通过）。
- **后续阶段**：Phase 3B（完整 Rust CLI：`judge` / `store` / `verdict` / `snapshot` / `diff` /
  `report` 含 `--changed` 与 `pr-md` / `doctor` / `demo` / `bench`）→ Phase 4（GitHub Releases
  多平台单二进制分发）。
- **Rust Lint 与可读性门禁**：`rust/rustfmt.toml`（`max_width = 100`）、`rust/clippy.toml`
  （`too-many-lines = 120`、`cognitive-complexity = 30`、`too-many-arguments = 7`）、
  `rust/Cargo.toml` `[lints.rust]`（`unsafe_code = "forbid"`）与 `[lints.clippy]`，
  以及 `rust/src/lib.rs` 库级禁 `unwrap`/`expect`/`print_stdout`/`print_stderr`；
  本地检查与 pre-commit / CI 同一套命令：`cargo fmt --manifest-path rust/Cargo.toml --check`
  与 `cargo clippy --manifest-path rust/Cargo.toml --all-targets --locked -- -D warnings`。

## 9. 约束如何被执行（`tests/test_architecture.py`）

| 规则 | 测试 |
|---|---|
| 只依赖同层或更低层 | `test_only_allowed_direction` |
| 显式禁用边界 | `test_deny_boundaries` |
| 算法隔离（无 fs/无 os/无 params.get 默认值） | `test_algorithms_are_isolated` |
| 只有 provider 碰网络 | `test_network_only_in_judge_provider` |
| 只有 cli 输出/退码；stdout 只经 cli/log | `test_only_cli_prints_and_exits` |
| 工作目录字面量只在 layout | `test_workdir_literal_only_in_layout` |
| `VERSIONS`/协议常量只在 protocol；`DEFAULTS` 只在 config；`PARAMS` 只在算法/bundle/diff | `test_protocol_constants_defined_once`、`test_defaults_single_dict`、`test_params_only_in_owners` |
| `config.DEFAULTS` 不含算法参数/版本 | `test_config_defaults_has_no_algorithm_params` |
| owner 模块不许写参数默认回退 | `test_params_no_literal_fallback_in_owners` |
| 配置读取键必须存在 | `test_config_get_keys_exist` |
| 算法/适配器注册表契约（版本、Spec、impl_sha） | `test_layer_and_adapter_contracts` + `tests/test_algorithms.py` |
| 文档齐备 + README 链接 | `DocsTest` |
| 只读命令不建目录 / 无材料包跳过 / 算法异常→退出码 2 / 旧层目录清理 | `tests/test_cli.py` |
| 配置/运营项校验、profile 按需、adapter 生效名 | `tests/test_model_config.py` |
| 清除人工结论为空、缺 versions 不可比 | `tests/test_store_diff.py` |
| bench 标签过滤（孤儿/过期）与夹具基线 | `tests/test_bench.py` |
| 离线 demo 全链路（scan → canned judge → 快照 → 报告）与示例 bench 基线 | `tests/test_demo.py` |
| 字面量特征 / complete-link / 同文件配对 / merge 分层截断 / Jaccard / 分数归一化 / `name_sim` | `tests/test_algorithms.py`（`FieldsetV5Test`、`MergeV2Test`、`LiteralTokensTest`） |
| AST 引擎双后端同构 / `ast_shape@1` / SCIP `is_implementation` / 严格 `numeric_diff` / 规则门控 | `tests/test_ast_engine.py`、`tests/test_algorithms.py`、`tests/test_pr_audit.py` |
| Rust 语言支持（`scipdesc` / `RustProfile` / 词法 / `tree-sitter-rust`）与多语言 `auto` 混合仓 | `tests/test_rust_polyglot.py`、`tests/fixtures/tiny_rs/` |
| bench 五种变异族（copy / rename / rename_fields / const_change / rename_fields_const） | `tests/test_bench.py`、`tests/test_demo.py` |
| 真实标注评估（precision@k / 改判率分桶 / 堆积 / origin） | `tests/test_eval.py` |
| 数据集骨架（提交级 AI/人类 trailer 分布 + labels 骨架 + 归因） | `tests/test_dataset_build.py` |
| demo 的 v2 能力边界（同文件/字面量/complete-link/截断/name_sim） | `tests/test_demo.py` |
| 分层抽样骨架与一致性/kappa | `tests/test_eval_sample.py`、`tests/test_eval.py` |
| 半合成注入排序评估（recall@10/25/50） | `tests/test_synthetic_eval.py` |
| 自检脚本（基线/更新/缺工具跳过）与 Python 夹具/档案 | `tests/test_self_check.py`、`tests/test_py_fixture.py`、`tests/test_profiles.py` |

行为类不变量（状态、stale、key 身份、key 稳定、diff 判定、校验窗口、bench）在
`tests/test_judge.py`、`tests/test_store_diff.py`、`tests/test_algorithms.py`、`tests/test_bench.py`、
`tests/test_cli.py`。

## 10. 评审 checklist（人 / agent 都过一遍）

- [ ] 改动落在第 7 节对应入口；没在 `cli.py` 里塞业务规则
- [ ] 算法改动只碰 `algorithms/`；没新增 `config`/文件系统/日志依赖；默认值只在 `PARAMS`
- [ ] 没新增第二份协议常量 / 枚举 / 路径字面量 / 语言语法（语言语法进 `profiles.py`）
- [ ] 算法行为变了 → 升 `VERSION`；结构变了 → 升 `protocol.VERSIONS`；运营旋钮不进指纹
- [ ] 新依赖方向不越层；没让 `judge` 与 `store`、算法与上层互相依赖
- [ ] 新校验放对位置：`index.*` 类型在 `config`，运营项在 `settings.resolve`，算法参数在 `Spec`
- [ ] 只读命令不创建目录/不写盘；算法异常经 `pipeline` 转 `ScanError`（不泄 traceback）
- [ ] 协议/文档/`docs/algorithm.md` 同步更新
- [ ] `PYTHONPATH=src python3 -m unittest discover -s tests -t .` 全过；改动涉及 `rust/` 或 `spec/` 时 `cargo fmt --check`、`cargo clippy --all-targets --locked -- -D warnings`、`cargo test --locked` 全过
