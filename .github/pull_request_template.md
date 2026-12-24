## 改了什么 / 为什么

<!-- 一句话说清原因；协议/算法/约束变更必须写清为什么这么改 -->

## 影响的不变量

<!-- 列出受影响的 INV-n（见 AGENTS.md「必须守的不变量」）；没有就写「无」 -->

## 完成前检查（本地与 CI 同一入口）

- [ ] `sh scripts/ci.sh` 全绿（自动分级：改到高风险路径会跑 deep）
- [ ] 触发了架构约束：`workbench/tests/test_architecture.py`（改规则时同步改 `docs/zh/contributing/architecture.md` + 本文档，并说明原因）
- [ ] 协议/算法行为变化：已升 `protocol.VERSIONS` 或算法 `VERSION`，并同步 `docs/zh/contributing/algorithms.md` / `docs/zh/reference/protocols.md`
- [ ] 新增/修改的规则有反例（`workbench/tests/test_guardrails.py` 的注入用例确实会红）
- [ ] 规则编号/执行点同步（`AGENTS.md` 的 `INV-n` + `workbench/tests/test_invariants.py`）
- [ ] 已读并核查 `divergence-pr` 增量审计评论（`dv report --format pr-md`，默认 shadow 提示，非拦截门禁）
- [ ] 没用到 `SKIP_HOOKS=1` / `ALLOW_PUSH_MAIN=1` 绕过门禁；若用过，在下面写明原因

## 验证证据

<!-- 贴实际运行的命令与输出要点；没跑的检查必须标 unverified 并写原因，不许省略 -->
