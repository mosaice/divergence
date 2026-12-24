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

1. 在 `protocol.py` 之外定义协议常量 / `VERSIONS`；在 `config.py` 之外写 `DEFAULTS = {...}`；
   在 `algorithms/*`、`bundle.py`、`diff.py` 之外写 `PARAMS = {...}`。
2. 在 `config.DEFAULTS` 里写算法参数默认值或版本选择（`layers` 默认项不写 `version`/`params`）。
3. 在算法/owner 模块里写 `params.get(key, 默认值)` 或任何字面量默认回退。
4. 让 `algorithms/*` 依赖 `config/layout/log/indexfile/jsonio/dataset/adapters/typedecl/profiles/bundle/judge/store/diff/render/settings/bench/pipeline/cli`；
   在算法里 `open()`、import `os`/`shutil`/`glob`、写文件或打印（返回 `artifacts`/`diagnostics` 让编排层落盘）。
5. 在 `cli.py` 之外 `print()` / 直接写 `sys.stdout`/`sys.stderr`（进度用 logger）；在 `cli.py` 之外 `sys.exit`。
6. 在 `judge/provider.py` 之外引入 `urllib/socket/http/requests`。
7. 在 `layout.py` 之外硬编码 `.divergence` 路径。
8. 在 `profiles.py` 与 `spec/*.json` + `langs.py` 之外写**语言语法**（声明式语言/词法/AST IR 表与基础扫描在 `spec/*.json` + `langs.py`，类型声明与签名扫描在 `profiles.py`，SCIP 描述符语法在 `scipdesc.py`）；
   不要往核心里写项目路径特判（用 `index.include/exclude`）。
9. 用 `cid` 归属判断或人工结论（都用稳定 `key`）；采信 `bundle_sha` 不符的旧 AI 判断
   （必须 stale → `ai` 记空）。
10. 写旧格式/旧配置的兼容或迁移代码；结构变了就升 `protocol.VERSIONS`，旧快照不再混算。
11. 改了算法行为不升 `VERSION`（`diff` 会报「同版本实现已变」）；把运营旋钮（并发/超时/堆/limit）
    写进口径指纹。
12. 把文档写反：`docs/zh/contributing/architecture.md` 与 `docs/zh/contributing/algorithms.md` 是行为说明，必须与代码一致。
13. 在只读命令（`report` / `diff` / `eval` / `config show` / `layers` / `adapters` / `doctor`，
    以及 `bench` 除 `--out`）里创建 `.divergence/` 或写任何文件（`_setup` 不建目录，目录由写盘阶段按需建）。
14. 把校验散在调用处：`index.include/exclude/profile` 类型在 `config.Config` 校验，
    `adapter.*` / `judge.*` 运营项类型与范围在 `settings.resolve` 校验，算法参数在 `Spec`。
15. 让算法异常直接冒泡：`pipeline.run_scan` 必须把算法运行异常 / 输出违反 `contract`
    转成 `ScanError`（退出码 2，消息带算法标签）。

## 必须守的不变量

每行格式固定：`- **INV-n** [执行点…] 描述`。执行点：`[hook]`（pre-commit 自动跑）、
`[ci]`（`scripts/ci.sh` 自动跑）、`[review]`（AI/人工评审看）、`[human]`（流程约定）。
`tests/test_invariants.py` 校验编号与执行点一致（标了 `[hook]`/`[ci]` 必须有真实测试）。

- **INV-1** [ci] 状态 = `state_of(ai, human)`；人工优先；人给了 `verdict` 后一致性只听人的。
- **INV-2** [ci] 材料包按 `<key>.md` 命名且内容不含 `cid`；判断按 `50-judge/<key>.json` 存并带 `key/bundle_sha/versions`。
- **INV-3** [ci] 人工结论按稳定 `key`；`bundle_sha` 不符 → `stale`，不参与状态。
- **INV-4** [ci] 快照绑定 HEAD（不一致拒绝，`--force` 才写）；清单按存档顺序；meta 记 `versions/algorithms/fingerprint`。
- **INV-5** [hook] [ci] 协议标准（`GROUP_MIN_MEMBERS`、`MIN_EVIDENCE`、`MAX_TITLE`、枚举、五态、退出码）只在 `protocol.py`。
- **INV-6** [ci] 退出码：0 正常 / 1 有要处理 / 2 用法配置 / 3 缺工具 / 4 判断失败。
- **INV-7** [ci] 只读命令（`report`/`diff`/`eval`/`config show`/`layers`/`adapters`/`doctor`）不创建 `.divergence/`、不写任何文件。
- **INV-8** [ci] 算法运行异常/契约违例 → `ScanError`（退出码 2，消息带算法标签），不许直接冒泡。
- **INV-9** [review] 密钥不落仓库：只从环境变量读（`judge.api_key_env` 是变量名）。
- **INV-10** [review] 未实际运行的验证必须标 `unverified` 并写明原因；不许把「应该能过」写成「已验证」。
- **INV-11** [review] 新增或升级对外能力（子命令/选项/状态/适配器/报告格式/配置）必须同步在对应契约矩阵或 L2 E2E 补上正反向用例，禁止只补单点开心路径。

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
