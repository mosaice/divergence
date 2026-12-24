# divergence

**找出同一条业务规则被多处各写一份的地方——在副本已经分道之前。**

[English](README.md) · [MIT 许可](LICENSE)

> **定位**：`divergence` 是**候选队列 + 人工复核账本**，不是全自动 bug 发现器。
> 确定性算法给出候选重复，模型或人读自包含材料包下判断，结论按提交存档。
> 在 6 个开源仓库上的实测精度与局限见[评估说明](docs/eval.md)与 [`examples/real/`](examples/real/)。

## 它解决什么问题

一条业务规则很难只活在一个地方：会被复制、改名、重写——而现在其中一半还是 AI 生成的。
每一份单独看都对；只有同一个输入算出不同结果时，分道才暴露出来。
linter / 类型检查看不见它：每个文件都合法。让 AI 读单文件也看不见：一个文件里没有任何线索说明别处还有副本。
`divergence` 用确定性的方式找出候选重复，把**一份自包含的证据材料包**交给模型（或人）判断，
并把结论按提交存成快照，用来追踪漂移。

[`examples/shop`](examples/shop) 里的真实例子——同一条税额计算被写了三遍：

```ts
// src/rules/cart.ts                          // src/rules/checkout.ts
return Math.round(base * (region === "CN"    return Math.round(base * (region === "CN"
  ? 0.13 : 0.08));                             ? 0.13 : 0.13));   // ← 美国税率不一致
```

`subtotal=100, region=US` 时，cart/invoice 算出 **8**，checkout 算出 **13**。没有任何测试会红，但结账页多收 5 块。

## 快速开始

```bash
# 主干交付：Rust 单二进制 dv（静态编译 tree-sitter + 原生流式二进制 .scip）
cargo build --release --manifest-path rust/Cargo.toml --locked
./rust/target/release/dv scan --repo .     # 自动探测 Rust/Python/TS 索引器，直接产出 index.scip

# Python 算法验证台（与 Rust 对齐同一原生二进制 .scip 流程）
pip install -e .
dv demo                     # 全程离线（需在源码仓库目录运行）
dv demo --keep ./demo-out   # 保留演示仓库：cd demo-out && dv report --format md
```

## 输出长什么样

```text
examples/shop：同一条「税额计算」写在 3 个文件里
  src/rules/cart.ts:6      非 CN 地区 -> 8%
  src/rules/invoice.ts:6   与 cart 一致
  src/rules/checkout.ts:6  非 CN 地区 -> 13%   <- 已经分道

1) scan（prebuilt 索引，不走 Node/SCIP）  -> 候选 1 组、材料包 1 份
2) judge（canned 回复，仍过同一套 validate）-> 状态：要处理
3) snapshot -> 20261220-xxxxxxxx
4) report ->
快照 20261220-xxxxxxxx
提交 xxxxxxxx  demo: shop example
候选 1：要处理 1

## 要处理（1）
  - [要处理] US 税率在三处实现里不一致  66e3d6b2744b15fd
      impact: subtotal=100、region=US 时 cart/invoice 算出 8，checkout 算出 13
      差异: subtotal=100, region=US → src/rules/cart.ts:6=8 / src/rules/checkout.ts:6=13
      src/rules/cart.ts:3-7:cartTax
      src/rules/checkout.ts:3-7:checkoutTax
      src/rules/invoice.ts:3-7:invoiceTax

5) 能力边界（examples/edge，离线）
   同文件配对=True  字面量差异=True  hex/科学计数=True  私有字段=True  正则不吞行=True
   complete-link 不串链=True  merge 分层截断=True（省略 1 个成员）  name_sim 线索=2 组
```

在真实仓库里流程一样，只是判断步骤换成真的模型：

```bash
dv scan                                  # SCIP 索引 → 版本化候选算法 → 材料包
dv judge --endpoint http://localhost:11434/v1 --model qwen2.5-coder:7b
dv snapshot && dv report --format md     # 按提交冻结；用 dv diff 对比任意两期
```

（`dv doctor` 检查工具链；任何二进制 SCIP 索引都能用 `dv scan --index index.scip` 喂进来，非 TS 语言只需换 indexer，无需安装 Go `scip` CLI；`dv bench` 离线度量候选算法召回；`dv eval --labels file.jsonl` 用真实标注度量快照精度。）

## 为什么这样设计

AI 生成代码的速度已经超过人能逐行审核的速度。它带来的主要失败模式不是语法错误，而是**看起来合理的分裂**：
同一条规则被实现五遍，每一份局部都说得通，却已经在边界上互相矛盾。

概括起来，`divergence` 采用的是**「确定性外壳（Harness）+ 受限 AI 裁决槽位」**的分工：索引、材料压缩、状态计算、快照与对比全部由确定性代码完成，模型只放进最内层那个可替换的语义裁决槽位里——**换一个模型，协议、状态和历史账本依然成立**。

- **机器只做确定的事**：SCIP 建索引、版本化的纯函数候选算法（`samename`、`fieldset` + 候选级按需 AST 规则门控与 SCIP 继承软信号，可选 `ast_shape` 骨架层）出候选、merge、拼材料包、算状态、存快照、对比。
- **模型只判断，且只读材料包**：一个候选 = 一份 Markdown（带行号的源码片段、类型定义、为什么被标出）；不让它读仓库，输出固定 JSON，格式与证据行号由脚本校验——**状态永远不由模型给**。
- **每个结论都可追溯**：候选身份是稳定 `key`（成员「文件:名字」集合）；判断绑定材料包 hash（`bundle_sha`），代码一变旧判断自动失效而不是静默复用；快照按提交不可变。
- **人永远能覆盖**：`dv verdict <cid|key>` 按稳定 `key` 归属，进入下一期快照，优先于 AI。
- **为演进设计**：算法与 merge 按 `name@version` 注册并带 `impl_sha` 指纹；版本/参数一变，`dv diff` 的可比性检查就会明说——不会悄悄混用两套标准。

更多：[设计理念与团队接入](docs/guide.md) · [架构与约束](docs/architecture.md) · [算法契约/版本/bench](docs/algorithm.md) · [判断协议](docs/protocol/30-judge.md) · [agent 规则](AGENTS.md) · [质量门禁](docs/workflow.md) · [Python 自检](docs/self-check.md)

> **背景长文**：
> - [《从源头约束到分叉追踪：AI 时代的产品治理演进》](https://mosaice.github.io/Blog/posts/89/)——从 AI 时代代码治理的五道门演进，讲清为什么需要这本跨文件、跨时间的一致性账本，以及背后的设计取舍与团队落地方式。
> - [《人负责许愿，机器负责成真：AI 时代的软件形态与 Harness》](https://mosaice.github.io/Blog/posts/90/)——从软件形态角度解释 `divergence` 这类「确定性外壳 + 受限 AI 裁决槽位」的实践，以及为什么核心壁垒正迁向前置材料的标准化。

## 局限

- **已实测 TS/JS、Python 与 Rust（默认 `auto` 多语言自动探测）**：默认 `adapter.name = "auto"` 与 `index.profile = "auto"` 会按口径内源码文件自动驱动 `scip-typescript`、`scip-python`（CI 自检已验证）与 `scip-rust`（已用真实 `rust-analyzer 1.100.1 scip` 配合 Rust 零配置 `dv scan` 端到端验证）并支持多子索引二进制 `index.scip` 合并；其它 SCIP indexer 可通过 `prebuilt`（`--index index.scip`）接入。
- **候选是队列，不是事实**：`samename` 抓不到改名副本；`fieldset` 抓不到不共享字段/字面量信号的规则；阈值（`top`、`max_group`、`cross_layer_overlap_min` 等）会截掉低分候选。6 个开源仓上独立 agent 双标（非 human double-blind）的 top-10 精度为 13/60（21.67%），详见 [`docs/eval.md`](docs/eval.md)。
- **AI 判断只是建议**：在负样本为主的样本上可能过度判 fork；建议 AI review 保持 `shadow`，高置信 fork 仍须人工复核。
- **demo 需源码目录运行**：`dv demo` 从仓库目录读取 `examples/shop` 与 `examples/edge`（请用 `pip install -e .`）。
- **基准还小**：`dv bench` 使用 5 种植入变异族（`copy` / `rename` / `rename_fields` / `const_change` / `rename_fields_const`）做回归基准，不代表真实世界召回。
- **不自动修复 & 不做旧格式兼容**：格式带版本（`protocol.VERSIONS`），结构或行为变化直接升版本，不迁移旧数据。

## 质量门禁

- **pre-commit hook**：暂存 `.py` 编译 + 架构 fitness + 护栏 mutation + 不变量编号校验（约 1 秒）；改动 `rust/` 时自动跑 `cargo fmt --check` 与 `cargo clippy`。
- **`sh scripts/ci.sh`**：按改动路径自动分级（`fast` / `full` / `deep`）；`deep` 跑全部单测、CLI smoke、bench smoke，工具可用时还会跑 Python 自检。
- **Rust 门禁**：`cargo fmt --check`、`cargo clippy --all-targets --locked -- -D warnings`（严格 `rustfmt.toml` / `clippy.toml`、`unsafe_code = "forbid"`）与 `cargo test --locked`。
- **Python 自检**（`python3 scripts/self_check.py`）：用 `scip-python` 直接产出二进制 `index.scip` 索引本仓库→找候选→与基线对比；由 CI 的 `self-check` job 与 `deep` 层执行，见 [`docs/self-check.md`](docs/self-check.md)。
- **CI（GitHub Actions）**：Python 3.9 / 3.12 / 3.13 矩阵、`ruff` + `basedpyright` 静态检查、`self-check` 与 `rust` job；PR 可选 AI review（shadow）。
- **规则唯一来源**：`AGENTS.md` + `docs/architecture.md` + `tests/test_architecture.py`（有 mutation 测试证明每条规则真会红）。

详见 [`docs/workflow.md`](docs/workflow.md)。

## 许可

[MIT](LICENSE) © 2026 mosaice
