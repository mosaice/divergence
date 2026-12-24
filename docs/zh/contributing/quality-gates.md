# 质量门禁与协作

本地与 GitHub Actions 共用同一套风险分级检查入口。

## GitHub Actions 工作流

| 工作流 | 触发条件 | 用途 |
|---|---|---|
| `ci.yml` | PR 与推送 `main` | Rust fmt/clippy/test/release 构建无条件执行；Python 验证台任务仅在改动 `workbench/`、`spec/`、`fixtures/`、`scripts/`、文档或 CI 时触发 |
| `divergence-pr.yml` | PR | 使用编译后的 Rust `dv` 单二进制对本仓执行多语言自检（`examples/self-check/polyglot.json`） |
| `release.yml` | 推送 `main`（及手动 `workflow_dispatch`） | 方案 A 自动 5 平台发版（macOS ARM64/x86_64、Linux x86_64/ARM64、Windows x86_64）+ `SHA256SUMS`（当 `rust/Cargo.toml` 版本与 `CHANGELOG.md` 匹配且远程尚无对应 tag 时触发） |
| `docs.yml` | 改动 `docs/**` 或 `mkdocs.yml` | 严格构建双语站点（`mkdocs build --strict`）并部署 GitHub Pages |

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
