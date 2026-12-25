# 架构与约束

`divergence` 采用 **Rust-First** 交付架构：编译后的 Rust 单二进制 `dv` 是唯一主干交付物；`workbench/` 下的 Python 验证台仅用于快速算法实验与护栏验证。

## 仓库目录结构

```text
rust/                  Rust 单二进制主干交付（dv）
  src/                 L0 内核、引擎、适配器、阶段、CLI
  tests/               集成测试与架构不变量测试
spec/                  跨语言规范（Rust 编译期 include_str! 内嵌）
  protocol.json        协议版本、枚举、五态与退出码
  languages.json       各语言词法与注释规则
  ast_ir.json          跨语言规范 AST IR 映射
  judge-prompt.md      冻结的 LLM system prompt
fixtures/              离线二进制 .scip 测试夹具
examples/              公开示例（shop、edge、self-check）
workbench/             Python 算法验证台（次级，不参与交付）
  src/divergence/
  tests/
  pyproject.toml
docs/                  双语 MkDocs 文档站（docs/en/ 与 docs/zh/）
scripts/               CI、门禁、自检与 install.sh
```

## Rust 分层（`rust/src/`）

- **L0 内核**：`protocol`、`langs`、`scipdesc`、`model`、`pathutil`、`config`、`layout`、`indexfile`、`i18n`
- **引擎与适配器**：`dataset`、`ast_engine`、`algo/{samename,fieldset,ast_shape,overlap}`、`profiles`、`typedecl`、`bundle`、`adapters/*`、`scan`
- **阶段、工具与 CLI**：`settings`、`judge`、`store`、`diff`、`render`、`doctor`、`eval`、`bench`、`cli/{mod,help,scan,judge,ledger,report,tools}`、`main`

## 强制护栏

### Rust（`rust/Cargo.toml`、`rust/src/lib.rs`、`rust/tests/architecture.rs`）

- `unsafe_code = "forbid"`
- 库级 `#![deny(clippy::unwrap_used, clippy::expect_used, clippy::print_stdout, clippy::print_stderr)]`
- `rustfmt.toml`（`max_width = 100`）与 `clippy.toml`（`too-many-lines = 120`、`cognitive-complexity = 30`、`too-many-arguments = 7`）
- `rust/tests/architecture.rs` 强制校验：
  1. 禁止反向依赖 `workbench/`
  2. 网络请求（`ureq`）只允许在 `judge/provider.rs`
  3. `.divergence` 字面量只允许在 `layout.rs`
  4. 打印与进程退出只允许在 `cli/`

### Python 验证台（`workbench/tests/test_architecture.py`）

- 严格 L0 → L1 → L2 → L3 单向依赖
- 算法模块隔离（禁碰文件系统、配置、日志及 `params.get(key, 默认值)`）
- `protocol.py`、`config.DEFAULTS` 与拥有者 `PARAMS` 单一来源
- `workbench/tests/test_guardrails.py` 提供 mutation 自测

### 跨语言等价棘轮（`INV-12`）

- **L1 黄金向量**：`fixtures/ast_cases.json` 同时驱动 `rust/tests/ast_golden.rs` 与 `workbench/tests/test_ast_engine.py`（`AstEngineGoldenVectorTest`）。
- **L2 离线差分**：`scripts/parity_check.py` 在 5 个离线夹具 × 2 组层配置（10 个单元）上逐字段比对 Rust `dv scan` 与 Python `workbench` 输出，强制要求 4 语种（`py`/`ts`/`js`/`rs`）`tree-sitter` 就绪。
- **共享非 editable 环境**：本地多 worktree 可复用主仓库的 `workbench/.venv`（非 editable 安装 `[ast]` 依赖），由 `scripts/parity_check.py` 与 `scripts/gate.py` 通过 `git --git-common-dir` 自动定位（设 `DV_NO_VENV_AUTO=1` 可禁用以便负向测试）。

## 核心不变量（`INV-1` – `INV-12`）

权威列表见 [`AGENTS.md`](https://github.com/mosaice/divergence/blob/main/AGENTS.md)，并由 `workbench/tests/test_invariants.py` 自动追溯执行点：

- **INV-1**：状态 = `state_of(ai, human)`，人工优先。
- **INV-2**：材料包按 `<key>.md` 命名且不含 `cid`；判断存 `50-judge/<key>.json`。
- **INV-3**：人工结论按稳定 `key`；`bundle_sha` 不符标为 `stale`。
- **INV-4**：快照绑定 `HEAD`（`--force` 覆盖），记录 `versions`/`algorithms`/`fingerprint`。
- **INV-5**：协议常量只定义于 `spec/protocol.json` / `protocol`。
- **INV-6**：退出码固定为 `0 / 1 / 2 / 3 / 4`。
- **INV-7**：只读命令绝不创建 `.divergence/` 或写文件。
- **INV-8**：算法异常/契约违例统一转为退出码 `2` 并带算法标签。
- **INV-9**：密钥只从环境变量读取。
- **INV-10**：未实际运行的验证必须标为 `unverified`。
- **INV-11**：新增或升级对外能力（含算法/`ast_engine`/`spec/{ast_ir,languages}.json`）必须同步补齐测试文件，由 `scripts/gate.py --check-capability-tests` 拦截。
- **INV-12**：Rust 主干与 Python 验证台同名同版本算法在 L1 黄金向量与 L2 离线差分上保持等价；CI 强制 `DV_REQUIRE_AST=1`，禁止静默跳过 AST 测试。
