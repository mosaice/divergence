## 改了什么 / 为什么

<!-- 一句话说清原因；协议/算法/约束变更必须写清为什么这么改 -->

## 影响的不变量

<!-- 列出受影响的 INV-n（见 AGENTS.md「必须守的不变量」）；没有就写「无」 -->

## 完成前检查（Rust-First，本地与 CI 同一入口）

- [ ] Rust 主干：`cargo fmt --manifest-path rust/Cargo.toml --check`、`cargo clippy --manifest-path rust/Cargo.toml --all-targets --locked -- -D warnings`、`cargo test --manifest-path rust/Cargo.toml --locked` 全绿
- [ ] 若改动涉及 `rust/`、`spec/`、`fixtures/`、`scripts/install.sh` 或 `scripts/e2e_acceptance.py`：L2 真三索引器验收 `python3 scripts/e2e_acceptance.py --bin ./rust/target/release/dv` 与 `python3 scripts/self_check.py --bin ./rust/target/release/dv` 通过
- [ ] 架构与护栏：Rust 侧 `rust/tests/architecture.rs` 全绿；若同时改到 `workbench/`、`spec/`、`scripts/` 或规则文档，额外确认 `sh scripts/ci.sh` 与 `ruff`/`basedpyright` 通过
- [ ] 协议/算法行为变化：已升 `protocol.VERSIONS` / 算法版本与 `*_IMPL_REV`，并同步 `docs/zh/contributing/algorithms.md` / `docs/zh/reference/protocols.md`
- [ ] 能力变更覆盖（`INV-11`）：已按 `AGENTS.md`「能力变更 → 必补测试映射」同步补齐正反向契约矩阵或 L2 E2E 用例
- [ ] 已读并核查 `divergence-pr` 增量审计评论（`dv report --format pr-md`，默认 shadow 提示，非拦截门禁）
- [ ] 没用到 `SKIP_HOOKS=1` / `ALLOW_PUSH_MAIN=1` 绕过门禁；若用过，在下面写明原因

## 验证证据

<!-- 贴实际运行的命令与输出要点；没跑的检查必须标 unverified 并写原因，不许省略 -->
