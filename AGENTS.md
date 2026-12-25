# AGENTS.md

给接手这个仓库的 agent 的硬规则。**先读 `docs/zh/contributing/architecture.md`、`docs/zh/contributing/algorithms.md`、
`docs/zh/reference/protocols.md` 再动代码。**

## 这是什么

`divergence`（命令 `dv`）：找「同一条业务规则被多处各写一份」的代码，把候选交给材料包 +
模型/人判断，按提交存档并做两期对比。

**交付架构（Rust-First）**：
- **主干交付为 Rust 单二进制 `dv`**（`rust/`）：静态编译 `tree-sitter`、原生流式二进制 `.scip`
  Protobuf 解码、内置 `auto` 多语言索引适配器，零外部运行时与 Go `scip` CLI 依赖；
  通过 GitHub Releases 自动分发多平台预编译二进制（版本唯一权威源为 `rust/Cargo.toml`）。
- **跨语言共享规范与夹具在仓库根**：`spec/`（`protocol.json`、`languages.json`、`ast_ir.json`、`judge-prompt.md`，Rust 编译期 `include_str!` 直接内嵌）与 `fixtures/`（离线 `.scip` 夹具）。
- **Python 算法验证台收编在 `workbench/`**：`workbench/src/divergence/`、`workbench/tests/`、`workbench/pyproject.toml`（与 Rust 对齐同一二进制 `.scip` 流水线，不再背负交付包袱）。

```bash
# Rust 单二进制（主干交付，每次 push/PR 必跑）
cargo build --release --manifest-path rust/Cargo.toml --locked
cargo fmt --manifest-path rust/Cargo.toml --check
cargo clippy --manifest-path rust/Cargo.toml --all-targets --locked -- -D warnings
cargo test --manifest-path rust/Cargo.toml --locked

# Python 算法验证台（workbench/）
PYTHONPATH=workbench/src python3 -m divergence --help
PYTHONPATH=workbench:workbench/src python3 -m unittest discover -s workbench/tests -t workbench
```

## 分层与模块（详见 docs/zh/contributing/architecture.md）

Rust 单二进制主干（`rust/src/`）：
- L0 内核：`protocol langs scipdesc model pathutil config layout indexfile`
- 引擎与适配器：`dataset ast_engine algo/{samename,fieldset,ast_shape,overlap} profiles typedecl bundle adapters/* scan`
- 阶段、工具与 CLI：`settings judge store diff render doctor eval bench cli/{mod,help,scan,judge,ledger,report,tools} main`（分发版不带 `demo`，各子命令支持 `--help`）
- 架构测试：`rust/tests/architecture.rs`（禁 `workbench/` 反向依赖、禁非 `provider.rs` 联网、禁非 `layout.rs` 硬编码 `.divergence`、禁非 `cli/` 打印与退出）

Python 算法验证台（`workbench/src/divergence/`）：
- L0 内核：`protocol params scipdesc model layout config log indexfile jsonio langs files`
- L1 产出：`algorithms/* dataset profiles adapters/* typedecl`
- L2 阶段：`bundle judge store diff render settings bench`
- L3 编排：`pipeline cli doctor __main__`

静态文档站：根目录 `mkdocs.yml` + `docs/`（FastAPI 风格 `mkdocs-material`）。

## 入口速查（只改这里）

| 要加的东西 | 只改这里（Rust 主干优先；`workbench/` 仅作算法实验台） |
|---|---|
| 算法新版本 / 新算法 | Rust：`rust/src/algo/*` + `rust/src/settings.rs` `*_IMPL_REV`；实验台：`workbench/src/divergence/algorithms/<name>/v<N>.py` + 同步 `docs/zh/contributing/algorithms.md` |
| 调/加参数 | Rust：`rust/src/config.rs` / `rust/src/settings.rs` / 算法默认结构体；实验台：拥有者 `PARAMS`（`Spec(type, default, min, max, choices, doc)`） |
| 新语言 / 索引器 | Rust：`rust/src/adapters/<名>.rs` + `spec/languages.json`；实验台：`workbench/src/divergence/adapters/<名>.py` |
| 跨语言语言/词法/AST IR 规则 | `spec/*.json` + `rust/src/langs.rs`（同步 `workbench/src/divergence/langs.py`） |
| 新模型服务 | 兼容 OpenAI `/chat/completions` 只改配置；否则改 `rust/src/judge/provider.rs` |
| 新报告格式 | `rust/src/render.rs` + `rust/src/cli/report.rs` `--format` |
| 新配置项 | `rust/src/config.rs`（`#[serde(deny_unknown_fields)]`）；实验台同步 `config.DEFAULTS` |
| 新命令 | `rust/src/cli/*` + `rust/src/cli/help.rs`（薄命令层，编排放核心模块） |
| 改判断字段/状态 | `spec/protocol.json` + `rust/src/protocol.rs` + `rust/src/judge/mod.rs` + 协议文档 + 测试 |
| 改候选/快照结构 | `spec/protocol.json` + `rust/src/store.rs` + 协议文档 + 测试 |
| 基准口径 | `rust/src/bench.rs`（固定 seed、离线、只读索引） |
| 门禁/评审规则 | `AGENTS.md` + `docs/zh/contributing/quality-gates.md` + `rust/tests/architecture.rs`；Python 侧同步 `workbench/tests/test_{architecture,guardrails,invariants}.py` |
| Rust 单二进制代码与 lint | `rust/src/*`、`rust/tests/*`、`rust/rustfmt.toml`、`rust/clippy.toml`、`rust/Cargo.toml`（禁 `unsafe`，`lib.rs` 禁 `unwrap`/`expect`/`print_stdout`/`print_stderr`） |

## 不许做（测试会红）

1. 在 `spec/protocol.json` + `rust/src/protocol.rs`（实验台 `protocol.py`）之外定义协议常量 / `VERSIONS`；在 `rust/src/config.rs`（实验台 `config.DEFAULTS`）之外写默认配置表；在实验台 `algorithms/*`、`bundle.py`、`diff.py` 之外写 `PARAMS = {...}`。
2. 在默认配置（`rust/src/config.rs` / 实验台 `config.DEFAULTS`）里写算法参数默认值或版本选择（`layers` 默认项不写 `version`/`params`）。
3. 在算法或参数拥有者模块里散落字面量默认回退（如实验台 `params.get(key, 默认值)`）；默认值与范围校验必须收敛到统一入口。
4. 让算法层（`rust/src/algo/*`；实验台 `algorithms/*`）依赖配置/布局/索引器/存储/判断/CLI，或在算法里读写磁盘、联网或打印（只返回结果与 `diagnostics`，由编排层落盘）。
5. 在 `rust/src/cli/*` 与 `rust/src/main.rs`（实验台 `cli.py`）之外直接打印 stdout/stderr 或退出进程（`rust/src/lib.rs` 库级禁 `print_stdout`/`print_stderr`；进度走日志/回调）。
6. 在 `rust/src/judge/provider.rs`（实验台 `judge/provider.py`）之外引入任何网络调用（`ureq`/`urllib`/`socket`/`http`/`requests`）。
7. 在 `rust/src/layout.rs`（实验台 `layout.py`）之外硬编码 `.divergence` 路径。
8. 在 `spec/*.json`、`rust/src/langs.rs`、`rust/src/profiles.rs`、`rust/src/scipdesc.rs`（实验台对应模块）之外写**语言语法**；不要往核心里写项目路径特判（用 `index.include/exclude`）。
9. 用 `cid` 归属判断或人工结论（一律用稳定 `key`）；采信 `bundle_sha` 不符的旧 AI 判断（必须标 `stale` → `ai` 记空）。
10. 写旧格式/旧配置的兼容或迁移代码；结构变了就升 `spec/protocol.json` `versions`，旧快照不再混算。
11. 改了算法行为不升 `VERSION` / `*_IMPL_REV`（`diff` 会报「同版本实现已变」）；把运营旋钮（并发/超时/堆/limit）写进口径指纹。
12. 把文档写反：`docs/{zh,en}/contributing/architecture.md`、`algorithms.md` 与 `AGENTS.md` 是行为说明，必须与 Rust 主干代码一致。
13. 在只读命令（`report` / `diff` / `eval` / `config show` / `layers` / `adapters` / `doctor`，以及 `bench` 除 `--out`）里创建 `.divergence/` 或写任何文件（目录只由写盘阶段按需建）。
14. 把校验散在调用处：配置字段类型与未知字段在 `rust/src/config.rs`（`#[serde(deny_unknown_fields)]`）校验，运营项范围与算法层去重/参数在 `rust/src/settings.rs` 统一校验（实验台对应 `config.Config`、`settings.resolve`、`Spec`）。
15. 让算法或运行期异常直接冒泡成未捕获崩溃：`rust/src/scan.rs`（实验台 `pipeline.run_scan`）与 CLI 入口必须转成结构化错误与约定退出码（见 `INV-6`），消息带对应算法/阶段标签。

## 必须守的不变量

每行格式固定：`- **INV-n** [执行点…] 描述`。执行点：`[hook]`（pre-commit 自动跑）、
`[ci]`（`scripts/ci.sh` 自动跑）、`[review]`（AI/人工评审看）、`[human]`（流程约定）。
`tests/test_invariants.py` 校验编号与执行点一致（标了 `[hook]`/`[ci]` 必须有真实测试）。

- **INV-1** [ci] 状态 = `state_of(ai, human)`；人工优先；人给了 `verdict` 后一致性只听人的。
- **INV-2** [ci] 材料包按 `<key>.md` 命名且内容不含 `cid`；判断按 `50-judge/<key>.json` 存并带 `key/bundle_sha/versions`。
- **INV-3** [ci] 人工结论按稳定 `key`；`bundle_sha` 不符 → `stale`，不参与状态。
- **INV-4** [ci] 快照绑定 HEAD（不一致拒绝，`--force` 才写）；清单按存档顺序；meta 记 `versions/algorithms/fingerprint`。
- **INV-5** [hook] [ci] 协议标准（`GROUP_MIN_MEMBERS`、`MIN_EVIDENCE`、`MAX_TITLE`、枚举、五态、退出码）只在 `spec/protocol.json` + `rust/src/protocol.rs`（实验台同步 `protocol.py`）。
- **INV-6** [ci] 退出码：0 正常 / 1 有要处理 / 2 用法配置 / 3 缺工具 / 4 判断失败。
- **INV-7** [ci] 只读命令（`report`/`diff`/`eval`/`config show`/`layers`/`adapters`/`doctor`）不创建 `.divergence/`、不写任何文件。
- **INV-8** [ci] 算法运行异常/契约违例 → 结构化错误（实验台 `ScanError`，退出码 2，消息带算法标签），不许直接冒泡。
- **INV-9** [review] 密钥不落仓库：只从环境变量读（`judge.api_key_env` 是变量名）。
- **INV-10** [review] 未实际运行的验证必须标 `unverified` 并写明原因；不许把「应该能过」写成「已验证」。
- **INV-11** [ci] 新增或升级对外能力（子命令/选项/状态/适配器/报告格式/配置）必须同步在对应契约矩阵或 L2 E2E 补上正反向用例，禁止只补单点开心路径（由 `scripts/gate.py` 与 CI 强制拦截）。
- **INV-12** [ci] Rust 主干与 Python 验证台同名同版本算法在 L1 黄金向量 `fixtures/ast_cases.json` 与 L2 离线差分 `scripts/parity_check.py` 上保持等价；CI 强制开启 `DV_REQUIRE_AST=1`，禁止静默跳过 AST 测试。

## 能力变更 → 必补测试映射

改到下表任一能力时，同一 PR 必须补齐对应层的**正反向**用例（禁止只补单点开心路径）：

| 能力变更 | 必补测试位置 |
|---|---|
| 新增/修改子命令或选项（如 `--only`/`--work`/`--snapshot`） | `rust/tests/contract_matrix.rs`（互斥、边界、大小写、跨 CWD） |
| 五态流转 / `verdict` / `render` 报告格式（`pr-md` 等） | `rust/tests/contract_matrix.rs`（状态×语言矩阵）+ `scripts/e2e_acceptance.py` S7 |
| `dv judge` 过滤 / 缓存 / 跳过策略 | `rust/tests/contract_matrix.rs`（本地 mock OpenAI 计数 + 退出码） |
| 适配器 / 项目发现 / `divergence.json` 配置校验 | `rust/tests/contract_matrix.rs` + `scripts/e2e_acceptance.py` S1–S6 |
| 损坏文件 / 冲突标记 / 非法输入等故障路径 | `rust/tests/contract_matrix.rs`（断言退出码 `2` 且不破坏原文件） |
| 裸环境 / 安装脚本 / 发布产物 smoke | `scripts/e2e_acceptance.py` S8 / S9 |
| `spec/protocol.json` schema 或跨语言不变量 | `rust/tests/architecture.rs` + `workbench/tests/test_{architecture,invariants}.py` |
| 算法 / `ast_engine` / `spec/{ast_ir,languages}.json` | `fixtures/ast_cases.json` + `scripts/parity_check.py` + `rust/tests/` + `workbench/tests/` |

## 工程开发与评审默认流程

默认自动生效（无需等用户点名技能；仅单行文案微调或明确要求快速原型时豁免）：

- **动手前先对齐边界**：涉及对外交互、配置项、适配器、持久化或失败路径时，先显性确认非主路径、缺依赖退化与损坏输入保护，不悄悄把假设写进代码。
- **修复与边界先红后绿**：先在真实接缝复现红灯测试，再做最小修复，禁止用过配合 Mock 或仅测开心路径糊弄。
- **提 PR 前独立双轴复核**：以全新独立上下文并行跑「规范/架构轴」与「一手原始需求轴」，视野覆盖 **Diff + 一跳影响面**（对称路径、直接调用方、关联 CI/文档、测试真实度）；高风险/架构/发版前改动主动提示升级强模型或跨模型交叉审。
- **漏网即棘轮**：每发现一次真实缺陷或漏审，优先补最小确定性测试/门禁永久拦截同类问题，不依赖口头承诺。

## 完成前

```bash
# 1) Rust 主干（必跑，第一优先级）
cargo fmt --manifest-path rust/Cargo.toml --check
cargo clippy --manifest-path rust/Cargo.toml --all-targets --locked -- -D warnings
cargo test --manifest-path rust/Cargo.toml --locked
cargo build --release --manifest-path rust/Cargo.toml --locked

# 2) 若改动涉及 rust/、spec/、fixtures/、scripts/install.sh、scripts/e2e_acceptance.py 或 scripts/self_check.py：
python3 scripts/e2e_acceptance.py --bin ./rust/target/release/dv   # L2 真三索引器 8 场景验收（禁 --index 绕过）
python3 scripts/self_check.py --bin ./rust/target/release/dv       # Rust dv 自检（polyglot.json）

# 3) 若改动涉及 workbench/、spec/、scripts/ 或规则文档：
sh scripts/ci.sh                    # 自动分级（fast/full/deep），Rust-First
python3 scripts/gate.py --force deep  # 改到高风险路径/发版前手动跑满
```

本地启用 hook：`git config core.hooksPath .githooks`（pre-commit 拦截 + pre-push 禁推 main；
流程、风险分级与 `unverified` 约定见 `docs/zh/contributing/quality-gates.md`）。

改了约束/协议/参数表 → 同步改 `workbench/tests/test_architecture.py`、`docs/zh/contributing/architecture.md`、
`docs/zh/contributing/algorithms.md`、`docs/zh/reference/protocols.md`；提交信息写清原因。别为了让测试变绿去删测试，
先确认规则是否该变。
