# 质量门禁与协作

本地与 GitHub Actions 共用同一套风险分级检查入口。

## GitHub Actions 工作流

| 工作流 | 触发条件 | 用途 |
|---|---|---|
| `ci.yml` | PR 与推送 `main` | Rust fmt/clippy/test 无条件执行；改动 `rust/`、`spec/`、`fixtures/`、`scripts/install.sh`、`scripts/e2e_acceptance.py` 或 `ci.yml` 时运行 `e2e-real-indexers`（L2 真三索引器验收）；Python 验证台任务按路径触发 |
| `divergence-pr.yml` | PR | 使用编译后的 Rust `dv` 单二进制对本仓执行多语言自检（`examples/self-check/polyglot.json`） |
| `release.yml` | 推送 `main`（及手动 `workflow_dispatch`） | 方案 A 自动 5 平台发版（macOS ARM64/x86_64、Linux x86_64/ARM64、Windows x86_64）+ `SHA256SUMS`；对**解压后的归档二进制**做冒烟，并强制过 `e2e-release-artifact`（全套 L2 真三索引器验收）后才允许 `publish` |
| `docs.yml` | 改动 `docs/**` 或 `mkdocs.yml` | 严格构建双语站点（`mkdocs build --strict`）并部署 GitHub Pages |

## 三层防假通过验收标准

1. **L1 — 离线契约与失败路径测试（`cargo test`）**：覆盖核心不变量、假可执行文件测 `run_tool` 根因提取与崩溃 `--version` 健康检查、`check_scip` 全流截断校验、嵌套 `tsconfig.json` 发现、非 Git 边界与 `judge` 重试/脱敏。
2. **L2 — 真三索引器 E2E 验收套件（`scripts/e2e_acceptance.py`）**：真调 `rust-analyzer`、`scip-python`、`scip-typescript`（禁 `--index` 绕过），覆盖 8 组场景：非 Git 单语言 Rust/Python/TS 嵌套、非 Git 三语混语、真实失败路径（缺 `tsconfig.json` / 残缺 `Cargo.toml` / 非 Git `snapshot` 与 `--changed`）、本仓根零配置扫描、完整 Git 闭环（`doctor` → `scan` → `report` → `verdict` → `snapshot` → `diff` → `eval` → `bench`），以及 `scripts/install.sh` 本地 HTTP 与篡改 `SHA256SUMS` 拒绝。
3. **L3 — CI 与发版硬门禁**：`ci.yml` 的 `e2e-real-indexers` 覆盖 Rust/适配器 PR；`release.yml` 强制 `e2e-release-artifact`（直接测最终打包出的归档二进制）通过后才允许执行 `publish`。

## 本地 Hooks

启用仓库 hooks：

```sh
git config core.hooksPath .githooks
```

- `pre-commit`：跑架构 fitness、护栏 mutation 自测与不变量追溯；暂存 `rust/` 或 `spec/` 时加跑 `cargo fmt`/`clippy`。
- `pre-push`：禁止直接推送 `main`（允许推送 `v*` 标签）。

## 风险分级门禁（`scripts/gate.py`）

```sh
sh scripts/ci.sh                      # 自动分级（fast / full / deep）
python3 scripts/gate.py --force deep  # 手动跑满
```

| 层级 | 触发条件 | 执行内容 |
|---|---|---|
| `fast` | 仅改文档 | Python `compileall`、`test_architecture`、`test_guardrails`、`test_invariants` |
| `full` | 其他常规改动 | `fast` + 全量 `workbench/tests` + CLI smoke |
| `deep` | `rust/`、`spec/`、`fixtures/`、`workbench/src/divergence/`、规则/工作流 | `full` + `dv bench` smoke + `scripts/self_check.py` + `cargo fmt`/`clippy`/`test` |

## 本仓自检（`scripts/self_check.py`）

对照 `examples/self-check/baseline.json` 检查本仓候选。基线外的新候选必须修复，或说明理由后用 `--update-baseline` 更新基线。

## Rust 检查命令

```sh
cargo fmt --manifest-path rust/Cargo.toml --check
cargo clippy --manifest-path rust/Cargo.toml --all-targets --locked -- -D warnings
cargo test --manifest-path rust/Cargo.toml --locked
```
