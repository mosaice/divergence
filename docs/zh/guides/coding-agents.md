# 配合 Coding Agent 使用

如果你平时就在用 **Claude Code、Cursor、Codex 或 Antigravity**，本地排查分叉**不需要 API Key、不需要 Ollama、不需要 `dv judge`，也不需要 `dv snapshot`**。

分工非常简单：**`dv` 负责跨文件扫描与打案卷，你的 Coding Agent 负责读案卷、下判断、修代码。**

## 2 条命令的本地闭环

直接对你的 Agent 说：

> 「用 `dv` 扫一下这个仓库（或当前分支改动），找出同一条业务规则写了两遍、结果已经不一致的地方。」

1. **扫描并生成案卷**（零 LLM token，非 Git 目录也可直接运行）：

    ```sh
    dv scan
    ```

    *（提示：建议将 `.divergence/` 加入 `.gitignore`，避免本地产物弄脏工作区。）*

    `dv scan` 会在 `.divergence/work/` 下准备好两份关键材料：
    - `40-bundles/<key>.md`：每条候选的一页自包含案卷（源码切片 ±15 行、类型定义、`numeric_diff` / `ast_skel` 等确定性信号）。
    - `REVIEW.md`：自动从编译内嵌的 `spec/judge-prompt.md` 生成的裁定规则（附 `prompt_sha` 与 [R-A / R-B / R-C 判定口径](../reference/protocols.md)）。

2. **看清单挑重点**（纯只读）：

    ```sh
    dv report                         # 默认直接读最新 work/
    dv report --changed origin/main   # 可选：只看当前分支改动（需 Git 且存在 origin/main）
    ```

    只要工作区里存在 `未判断` 候选，`dv report` 就会在末尾附 2 行路径路标，直接指向 `40-bundles/<key>.md` 和 `REVIEW.md`——哪怕 Agent 从未读过文档，也能顺着找到材料和裁定规则。

3. **Agent 输出固定 3 段式结论**：
    - **确诊分叉**：明确输入条件、两处 `文件:行` 结果差异与修复建议。
    - **一致重复**：同一规则但目前行为一致（维护风险提示）。
    - **已过滤误报**：并行接口或无关形状（若想在 CI 中长期静音，需在 `divergence.json` 配置 `ledger.feedback_path`，执行 `dv verdict <key> --verdict unrelated --note "..."` 并提交该文件）。

## 可复用 Skill

仓库内置了精简的标准 Skill 文件：[`skills/divergence/SKILL.md`](https://github.com/mosaice/divergence/blob/main/skills/divergence/SKILL.md)，可直接放进你的 Agent skills 目录复用。

## 什么时候才需要 `dv judge`？

仅在**无人值守 CI** 或需要批量走 OpenAI 兼容 HTTP 接口时才用 `dv judge --endpoint ... --model ...`。`dv judge` 始终直接读取编译内嵌的冻结 prompt，不会读取磁盘上的 `REVIEW.md`。
