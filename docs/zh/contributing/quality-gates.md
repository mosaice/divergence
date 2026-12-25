# 质量门禁与协作

本地与 GitHub Actions 共用同一套 **Rust-First** 质量门禁。

## GitHub Actions 工作流

| 工作流 | 触发条件 | 用途 |
|---|---|---|
| `ci.yml` | PR 与推送 `main`（不再对 PR 分支重复跑 push） | `rust`（`fmt`/`clippy`/`test`）无条件执行；改动 `rust/`、`spec/`、`fixtures/`、`scripts/install.sh`、`scripts/e2e_acceptance.py`、`scripts/self_check.py`、`examples/self-check/` 或 `ci.yml` 时运行 `e2e-real-indexers`（L2 真三索引器验收 + Rust `self_check.py`）；改动 `rust/`、`workbench/src/divergence/`、`workbench/pyproject.toml`、`spec/`、`fixtures/`、`examples/shop/`、`examples/edge/`、`scripts/parity_check.py` 或 `ci.yml` 时运行 `parity`（L2 10/10 跨语言差分门禁，`DV_REQUIRE_AST=1`）；仅在改动 `workbench/`、`spec/`、`fixtures/`、`scripts/`、`examples/self-check/`、`.githooks/`、`ci.yml`、`AGENTS.md`、`README*` 或 `docs/` 时运行单个轻量 Python 3.12 `workbench` job（安装 `workbench/pyproject.toml` `[ast]` 依赖并开启 `DV_REQUIRE_AST=1`，跑单测 + `ruff` + `basedpyright`） |
| `divergence-pr.yml` | PR | 使用编译后的 Rust `dv` 单二进制对本仓执行多语言自检（`examples/self-check/polyglot.json`） |
| `release.yml` | 推送 `main`（及手动 `workflow_dispatch`） | 方案 A 自动 5 平台发版（macOS ARM64/x86_64、Linux x86_64/ARM64、Windows x86_64）+ `SHA256SUMS`；对**解压后的归档二进制**做冒烟，并强制过 `e2e-release-artifact`（全套 L2 真三索引器验收）后才允许 `publish` |
| `docs.yml` | 改动 `docs/**` 或 `mkdocs.yml` | 严格构建双语站点（`mkdocs build --strict`）并部署 GitHub Pages |
| `mutation.yml` | 手动 `workflow_dispatch` | 按需对改动 diff 或核心模块运行 `cargo-mutants` 变异测试，检验测试套件真实杀伤力 |

> `ci.yml` 的 `changes` 任务在每个 PR 上强制执行 `scripts/gate.py --check-capability-tests`（`INV-11`）：改动对外能力代码（含 `rust/src/algo/`、`rust/src/ast_engine.rs`、`rust/src/langs.rs`、`rust/src/dataset.rs`、`workbench/src/divergence/algorithms/`、`workbench/src/divergence/langs.py`、`spec/ast_ir.json`、`spec/languages.json`）却未同步改动任何测试文件时直接红灯拦截（无豁免开关）。
>
> `INV-12` 强制 CI 开启 `DV_REQUIRE_AST=1`：在 `workbench` 与 `parity` 任务中禁止因缺 `tree-sitter` 而静默跳过 AST 测试。

## 三层防假通过验收标准

1. **L1 — 离线契约与失败路径测试（`cargo test`）**：覆盖核心不变量、假可执行文件测 `run_tool` 根因提取与崩溃 `--version` 健康检查、`check_scip` 全流截断校验、嵌套 `tsconfig.json` 发现、非 Git 边界与 `judge` 重试/脱敏。
2. **L2 — 真三索引器 E2E 验收套件（`scripts/e2e_acceptance.py`）**：真调 `rust-analyzer`、`scip-python`、`scip-typescript`（禁 `--index` 绕过），覆盖 8 组场景：非 Git 单语言 Rust/Python/TS 嵌套、非 Git 三语混语、真实失败路径（缺 `tsconfig.json` / 残缺 `Cargo.toml` / 非 Git `snapshot` 与 `--changed`）、本仓根零配置扫描、完整 Git 闭环（`doctor` → `scan` → `report` → `verdict` → `snapshot` → `diff` → `eval` → `bench`），以及 `scripts/install.sh` 本地 HTTP 与篡改 `SHA256SUMS` 拒绝。
3. **L3 — CI 与发版硬门禁**：`ci.yml` 的 `e2e-real-indexers`（含 Rust `self_check.py`）覆盖 Rust/适配器 PR；`release.yml` 强制 `e2e-release-artifact`（直接测最终打包出的归档二进制）通过后才允许执行 `publish`。

## 本地 Hooks

启用仓库 hooks：

```sh
git config core.hooksPath .githooks
```

- `pre-commit`：Rust-First——暂存 `rust/` 或 `spec/` 时优先跑 `cargo fmt --check`、`cargo clippy --all-targets --locked -- -D warnings` 与 `cargo test --test architecture --locked`；暂存 `.py` 时跑 `py_compile`；仅当暂存 `workbench/`、`spec/`、`scripts/`、`docs/`、`AGENTS.md`、`README*`、`.githooks/` 或 `.github/` 时才跑 Python 护栏测试。
- `pre-push`：禁止直接推送 `main`（允许推送 `v*` 标签）。

## 风险分级门禁（`scripts/gate.py`）

```sh
sh scripts/ci.sh                      # 自动分级（fast / full / deep），Rust-First
python3 scripts/gate.py --force deep  # 手动跑满
```

| 层级 | 触发条件 | 执行内容 |
|---|---|---|
| `fast` | 仅改文档 | 探测 4 语种 `tree-sitter`（缺且未设 `DV_REQUIRE_AST=1` 时显式输出 `unverified (missing tree-sitter)` 警告；设了 `DV_REQUIRE_AST=1` 则失败）+ Rust `fmt`/`clippy`（cargo 可用且未设 `DV_SKIP_CARGO` 时）+ Python `compileall`、`test_architecture`、`test_guardrails`、`test_invariants` |
| `full` | 其他常规改动 | `fast` + `cargo test` + 全量 `workbench/tests` + CLI smoke |
| `deep` | `rust/`、`spec/`、`fixtures/`、`workbench/src/divergence/`、`scripts/parity_check.py`、规则/工作流 | 强制 4 语种 `tree-sitter`（缺失即硬失败）+ `full`（`DV_REQUIRE_AST=1`）+ `scripts/parity_check.py`（cargo 可用且未设 `DV_SKIP_CARGO` 时）+ Rust `scripts/self_check.py` + `bench` smoke |

## 本仓自检（`scripts/self_check.py`）

`scripts/self_check.py` 为纯标准库脚本（零 `workbench/` 与 Python `tree-sitter` 依赖），直接调用编译后的 Rust `dv` 二进制搭配 `examples/self-check/polyglot.json`（扫描 `rust/src/` + `scripts/`），使用临时 `--out` 目录与 `examples/self-check/baseline.json` 对比：

- 命中基线或成员重叠 ≥ 0.5：通过。
- 出现基线外新候选：退出码 `1`，确认后修复代码或执行 `--update-baseline`。
- 缺少 `dv` 二进制或索引器：退出码 `3`（传 `--allow-missing` 时跳过并返回 `0`）。
