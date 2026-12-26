# 配合 Coding Agent 使用

如果你平时就在用 **Claude Code、Cursor、Codex 或 Antigravity**，本地排查分叉**不需要 API Key、不需要 Ollama、不需要 `dv judge`，也不需要 `dv snapshot`**。

分工很简单：**`dv` 负责跨文件找出疑似重复并整理成一页审阅文档，你的 Coding Agent 负责读文档、下判断、修代码。**

## 2 条命令的本地闭环

直接对你的 Agent 说：

> 「用 `dv` 扫一下这个仓库（或当前分支改动），找出同一条业务规则写了两遍、结果已经不一致的地方。」

1. **本地扫描并整理材料**（纯本地运行，不调用大模型，非 Git 目录也能跑）：

    ```sh
    dv scan
    ```

    *（提示：建议把 `.divergence/` 加入 `.gitignore`，避免本地扫描文件弄脏工作区。）*

    `dv scan` 会在 `.divergence/work/` 下准备好两份材料：
    - `40-bundles/<key>.md`：每组候选的一页审阅文档，包含相关函数前后 ±15 行源码、用到的类型定义，以及数字差异（`numeric_diff`）、结构相似度（`ast_skel`）等关键线索。
    - `REVIEW.md`：给人工或 Agent 看的评审标准（基于内置评审模板生成，带 `prompt_sha` 与 [R-A / R-B / R-C 判定口径](../reference/protocols.md)）。

2. **查看清单、挑重点看**（纯只读）：

    ```sh
    dv report                         # 默认直接读最新 work/
    dv report --changed origin/main   # 可选：只看当前分支改动（需 Git 且存在 origin/main）
    ```

    只要工作区里还有 `未判断` 的候选，`dv report` 就会在末尾附 2 行路径提示，直接指向 `40-bundles/<key>.md` 和 `REVIEW.md`——就算 Agent 没读过文档，也能顺着找到代码和评审标准。

3. **让 Agent 按 3 类汇报结论**：
    - **确诊分叉**：写明触发条件、两处 `文件:行` 实际结果差在哪，以及修复建议。
    - **一致重复**：同一条规则但目前行为一致（提示后续维护风险）。
    - **已过滤误报**：只是长得像的独立接口（如果想在 CI 中长期静音，可在 `divergence.json` 配置 `ledger.feedback_path`，执行 `dv verdict <key> --verdict unrelated --note "..."` 并提交该文件）。

## 可复用 Skill

仓库自带一份精简的 Skill 文件：[`skills/divergence/SKILL.md`](https://github.com/mosaice/divergence/blob/main/skills/divergence/SKILL.md)，可以直接放到你的 Agent skills 目录里复用。

## 什么时候才需要 `dv judge`？

只在**无人值守 CI** 或需要批量调用 OpenAI 兼容接口时才用 `dv judge --endpoint ... --model ...`。注意 `dv judge` 始终使用程序内置的标准评审提示词，不会读取磁盘上的 `REVIEW.md`。
