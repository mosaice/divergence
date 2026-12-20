# 架构与约束（architecture）

这份文档规定**模块怎么分层、谁可以依赖谁、什么绝不能做、新能力从哪个入口加**。
它不是建议：`tests/test_architecture.py` 会把这里的大部分规则变成会失败的测试。
**改规则 = 同时改这份文档 + 改测试，并在提交信息里写原因。**

数据格式/字段口径在 `docs/protocol/`；这里讲代码组织。

## 1. 设计目标（按优先级）

1. **确定性优先**：机器只做确定的事（索引、候选、材料包、状态、快照、对比）；
   模型只给判断，状态永远由脚本算。
2. **协议可替换**：每个阶段读写 `.divergence/` 下的文件；换索引器、换模型、换报告
   格式都不牵动别的阶段。
3. **可复核**：任何结论都能追到「哪份材料包（`bundle_sha`）+ 哪个模型/哪个人」。
4. **小而稳**：Python ≥ 3.9，零必需依赖；工具少而边界硬，胜过功能多边界软。
5. **对 agent 友好**：单一来源、显式入口、可执行的约束测试。

## 2. 分层（事实，也是规定）

数字越小越底层；**只允许依赖同层或更底层**。

| 层 | 模块 | 职责 |
|---|---|---|
| **L0 内核** | `protocol` `model` `layout` `config` `log` `indexfile` `jsonio` `langs` | 常量与枚举（唯一来源）、成员地址、目录布局、配置、日志、SCIP 读取、JSON 读写、围栏语言名。**不依赖任何内部模块** |
| **L1 产出** | `adapters/*` `layers/*` `typedecl` `merge` `profiles` | 把仓库变成索引 / 把索引变成候选组 / 把组并成候选 / 类型定义一节 / 语言档案（类型声明识别、签名扫描） |
| **L2 阶段逻辑** | `bundle` `judge`（`__init__` 协议+校验+状态、`run` 编排、`provider` 传输） `store` `diff` `render` | 材料包、判断校验与状态推导、快照与汇总、两期对比、渲染 |
| **L3 编排** | `pipeline` `cli` `doctor` `__main__` | 串阶段、参数解析、退出码、输出 |

依赖图（实际）：

```text
cli ─┬─ pipeline ─┬─ adapters ── indexfile
     │            ├─ layers ──── merge
     │            ├─ typedecl ── profiles
     │            ├─ bundle ──── typedecl
     │            └─ store ───── judge.state_of
     ├─ judge.run ── judge.provider ── (urllib)      # 只有这里碰网络
     ├─ store / diff / render / doctor / layers / adapters
     └─ config / layout / log / jsonio / protocol    # 内核
```

**显式禁用**（测试里逐模检查，不必等 review）：

| 模块 | 不得依赖 |
|---|---|
| `layers`, `adapters` | `store`, `judge`, `bundle`, `diff`, `render`, `pipeline`, `cli`（以及彼此） |
| `typedecl`, `merge` | 上面这些 + `layers`/`adapters` |
| `judge` | `layers`, `adapters`, `store`, `bundle`, `typedecl`, `pipeline`, `cli` |
| `bundle` | `store`, `judge`, `diff`, `render`, `pipeline`, `cli` |
| `store` | `cli`, `pipeline`, `diff`, `render`, `bundle` |
| `diff`, `render` | `store`, `judge`, `cli`, `pipeline`（彼此也不依赖） |

> 曾经踩过：`judge/run.py` 为了读 `bundles.json` 去 import `store`，而 `store` 又 import
> `judge.state_of`，形成隐式双向依赖。现在读 `bundles.json` 走 `layout.bundles_json`，
> judge 与 store 无依赖。

## 3. 模块职责一句话

| 模块 | 一句话 |
|---|---|
| `protocol.py` | 版本、判断枚举、五态、退出码的**唯一**定义处 |
| `model.py` | 成员串 `文件:起-止:名字` 的解析、稳定 `key`、重叠率 |
| `layout.py` | `.divergence/` 下所有路径的唯一拼装处（别的模块不许出现字面量） |
| `config.py` | 配置默认值唯一来源、加载、`kept(path)` 源码口径、`with_overrides` |
| `log.py` | 进度日志（stderr）；`--quiet` 时静默 |
| `indexfile.py` | 读 SCIP JSON（ijson 流式，缺 ijson 时小文件回退） |
| `jsonio.py` | JSON / JSONL 读写（UTF-8、sort_keys、稳定输出） |
| `langs.py` | 扩展名 → Markdown 代码块语言 |
| `profiles.py` | 语言档案：类型声明识别 + 签名扫描（核心允许出现语言语法的唯一处） |
| `adapters/*` | 索引产出：`scip-typescript`、`prebuilt`；接口见 `docs/protocol/10-index.md` |
| `layers/*` | 候选层：`samename`、`fieldset`（`fieldset_core` 是算法）；接口见 `layers/__init__.py` |
| `merge.py` | 跨层重叠 ≥50% 合并、去重、截断、稳定排序 → `cid` |
| `typedecl.py` | 材料包末尾「类型定义」一节（口径由 profile 决定） |
| `bundle.py` | 材料包渲染与落盘（判断方唯一输入） |
| `judge/__init__.py` | 判断字段校验 `validate`、状态推导 `state_of`、回复 JSON 抽取 |
| `judge/provider.py` | OpenAI 兼容 `/chat/completions` 调用（唯一网络点） |
| `judge/run.py` | 判断编排：选待判（`bundle_sha`）、重问一次、落盘 |
| `store.py` | 人工结论（按 key）、快照 `build_forks / save_snapshot`、`collect` 汇总 |
| `diff.py` | 两期配对（key + 重叠）、可比性、`has_action`、文本渲染 |
| `render.py` | 快照 → text / md / json |
| `pipeline.py` | `scan` 编排：适配器 → 层 → 合并 → 材料包；写 `work/meta.json`（含 timings/峰值内存） |
| `doctor.py` | 环境自检（返回行，不退出） |
| `cli.py` | 参数 → 调阶段 → 输出 → 退出码。**不放业务规则** |

## 4. 硬不变量（必须保持；改它们要改测试和协议文档）

1. **状态只由 `state_of(ai, human)` 算**。模型输出里即使带了 `state` 也不采信（校验允许的
   字段表里没有它）。人工优先，且人给了 `verdict` 后一致性只听人的。
2. **判断方只读材料包**。`extra_reads` 必须为 0；`evidence` 等文本里的 `文件:行` 必须落在
   材料包显示窗口（成员本体 ± `bundle.context`）。
3. **候选稳定身份 `key`** 只由成员「文件:名字」决定；行号与顺序不参与。
4. **判断绑定材料包**：`judge/<cid>.json` 的 `bundle_sha` 不等于当前 `bundles.json[<cid>]`
   → 该 AI 判断记 `stale`，不参与状态（`ai` 记空）。人工结论不受材料包变化影响。
5. **人工结论只按 `key` 归属**。`cid` 是每次扫描的位置号，不参与匹配（否则重扫会贴错组）。
6. **快照绑定提交**：HEAD ≠ 扫描时记录的 commit → 拒绝存档（`--force` 才写并标 `forced`）。
   快照列表按**存档顺序**，不按名字排序。
7. **单一来源**：枚举/状态/退出码只在 `protocol.py`；配置默认值只在 `config.py` 的
   `DEFAULTS`；围栏语言只在 `langs.py`；工作目录路径只在 `layout.py`。
8. **只有 `cli` 写 stdout / 决定退出码**；进度一律 logger（stderr）。
   **只有 `judge/provider.py` 碰网络**。
9. **语言知识边界**：SCIP 描述符语法（SCIP 规范）可用；随语言变的语法判断只在
   `profiles.py`（类型声明、签名扫描）。`index.include/exclude` 是配置，不是特判。
10. **协议改动**：改字段/枚举/退出码 → 同步 `docs/protocol/*.md` → 考虑
    `protocol.SCHEMA_VERSION += 1` → 更新测试。

## 5. 运行时组织（真实写法）

`dv scan` 内部是**进程内顺序编排**：`pipeline.run_scan` 依次调适配器 → 各层 → merge →
bundle，每步把产物写到 `.divergence/work/` 的对应目录（检查点），并把耗时、峰值内存写进
`work/meta.json`。**不声称“阶段完全不共享内存”**：`scan` 内部在内存里传递中间结果。

`dv judge` / `dv verdict` / `dv snapshot` / `dv diff` / `dv report` 都**只读落盘文件**
（索引、候选、材料包、`bundles.json`、`bundle_sha`、快照），不依赖 scan 进程的内存。
这条边界保证：历史快照可复现、重扫不影响已存结论、换语言/换模型不牵动其它阶段。

## 6. 新能力从哪个入口加（只改这些地方）

| 需求 | 入口 | 不要动 |
|---|---|---|
| 换一种语言 / 索引器 | `adapters/<名字>.py`（`@register`）+ `index.include/exclude` + 必要时 `profiles.py` 加档案 | layers 算法、merge、bundle、judge、store |
| 新的候选来源（如重复代码块） | `layers/<名字>.py`（`@register` 的类：`NAME/ORDER/TITLE/run(ctx)`）；返回 `[{members, score, evidence}]` | merge（它按层无关规则合并）、协议 |
| 新模型服务 | 支持 OpenAI 兼容 `/chat/completions` 即可只改配置 `judge.endpoint/model`；非兼容服务 → 在 `judge/provider.py` 的 `complete()` 内实现（仍只此一处碰网络） | case 校验、状态、快照 |
| 新报告格式 | `render.py` 加函数 + `cli.cmd_report` 的 `--format` 分支 | 快照结构、协议 |
| 新配置项 | `config.DEFAULTS` 一处；读它的模块用 `cfg.get("a.b")` | 各模块自建默认值 |
| 新命令 | `cli.build_parser()` + `cli.cmd_*`（薄）+ 需要阶段编排就放 `pipeline.py` / `judge/run.py` | 不要在 cli 里写判断/状态/文件格式 |
| 改判断字段 / 状态口径 | `protocol.py` + `judge/__init__.py`（`validate` / `state_of`）+ 4 份协议文档 + 测试；考虑 `SCHEMA_VERSION` | 不要另写一份枚举 |
| 改快照字段 | `store.py` + `docs/protocol/40-snapshot.md` + 测试；`SCHEMA_VERSION` 决定可比性 | 不要动旧快照文件（不可变） |

## 7. 性能与运行时（Python）

当前选择 Python，**不换运行时**，依据：

- 大仓库实测（见 `guard-platform` 的 operations 记录）：主要成本是外部索引器
  （10–15 分钟）、索引导出（分钟级）和模型调用（~20 秒/组）；Python 候选层是分钟级，
  **不是主瓶颈**。
- Python 侧真正的热点只有：①多趟流式读 GB 级 `scip.json`；②`fieldset_core` 配对计数
  （纯 Python dict）；③大仓库 `defined`/`sym_id` 符号集合的内存；④`typedecl` 双趟扫描。
- 已做的低成本可观测：`scan --json` 与 `work/meta.json` 里有 `timings`（index / 每层 /
  merge / bundles / total）与 `peak_rss_mb`。**先量再优化**。
- 触发线：若候选层耗时 > 总时长 30%，或扫描阶段 RSS > 索引器内存 ×2，或 `scip.json`
  > 5 GB 且多趟解析成为主导 → 把**热点内核**（读索引 + 层计算）用 Go/TS 写成小二进制，
  挂在 `10-index → 30-candidates` 的文件协议后面；judge/store/diff/render/cli 不动。
  这是把阶段做成文件检查点的直接收益。
- 换 TS 的远期理由（要重写时再权衡）：直接用 `@sourcegraph/scip` 读 protobuf，省掉
  `scip print --json` 与多趟 GB 级 JSON；Node 22 为基线，Bun 只作可选目标。

## 8. 约束如何被执行

`tests/test_architecture.py` 对应关系：

| 规则 | 测试 |
|---|---|
| 只依赖同层或更低层 | `test_only_allowed_direction` |
| 显式禁用边界 | `test_deny_boundaries` |
| 只有 provider 碰网络 | `test_network_only_in_judge_provider` |
| 只有 cli 输出/退码；stdout 只经 cli/log | `test_only_cli_prints_and_exits` |
| 工作目录字面量只在 layout | `test_workdir_literal_only_in_layout` |
| 协议常量 / DEFAULTS 单一来源 | `test_protocol_constants_defined_once`、`test_defaults_single_dict` |
| 配置键存在（防手滑读不存在的键回默认） | `test_config_get_keys_exist` |
| layer / adapter 契约 | `test_layer_and_adapter_contracts` |
| 文档齐备 + README 链接 | `DocsTest` |

行为类不变量（状态、stale、key 归属、key 稳定、diff 判定、校验窗口）在
`tests/test_judge.py`、`tests/test_store_diff.py`、`tests/test_cli.py` 里。

## 9. 评审 checklist（人 / agent 都过一遍）

- [ ] 改动落在上表对应入口，没在 `cli.py` 里塞业务规则
- [ ] 没新增第二份枚举 / 默认值 / 路径字面量 / 语言语法（除非进 `profiles.py`）
- [ ] 新依赖方向不越层；没让 `judge` 和 `store` 互相依赖
- [ ] 改协议字段就改文档、考虑 `SCHEMA_VERSION`、补测试
- [ ] `python3 -m unittest discover -s tests -t .` 全过
- [ ] 新增层/适配器：注册 + 契约测试样例；新增配置：写进 `config.DEFAULTS`
