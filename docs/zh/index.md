# divergence

<p class="dv-hero-tagline">找出同一条业务规则被多处各写一份的地方——在副本已经分道之前。</p>

`divergence`（命令行工具 `dv`）是一个开箱即用的单文件命令行工具：跨文件找出疑似重复的业务规则，把每组代码整理成一页审阅文档，并持续跟踪人工或 AI 的复核结论。

## 它解决什么问题

同一条业务规则很难只活在一个地方：会被复制、改名、部分重写——现在其中一半还可能是 AI 生成的。每一份单独看都合法，linter、类型检查和单文件 review 都看不见它，因为一个文件里没有任何线索说明别处还有副本。

[`examples/shop`](https://github.com/mosaice/divergence/tree/main/examples/shop) 里的真实例子——同一条税额计算被写了三遍：

```ts
// src/rules/cart.ts                           // src/rules/checkout.ts
return Math.round(base * (region === "CN"     return Math.round(base * (region === "CN"
  ? 0.13 : 0.08));                              ? 0.13 : 0.13));   // ← 美国税率不一致
```

`subtotal=100, region=US` 时，`cartTax` 和 `invoiceTax` 算出 **8**，`checkoutTax` 算出 **13**。

## 安装

单个可执行文件，不依赖外部运行时，内置 Python、JavaScript、TypeScript、TSX 和 Rust 语法支持。

=== "macOS / Linux"

    ```sh
    curl -fsSL https://raw.githubusercontent.com/mosaice/divergence/main/scripts/install.sh | sh
    dv --version
    ```

=== "Windows"

    前往 [GitHub Releases 最新版本](https://github.com/mosaice/divergence/releases/latest) 下载 `x86_64-pc-windows-msvc` `.zip` 压缩包与 `SHA256SUMS`，解压 `dv.exe` 并加入 `PATH`。

=== "从源码编译"

    需要 Rust 1.80+ 及用于编译内置 `tree-sitter` 语法的 C 编译器：

    ```sh
    cargo build --release --manifest-path rust/Cargo.toml --locked
    ./rust/target/release/dv --version
    ```

## 真实输出预览

在自带的离线示例 `examples/shop` 上直接运行：

```console
$ dv --lang zh scan --index index.scip
dv scan: adapter=prebuilt docs=5 units=4 candidates=1 bundles=1 total=6ms (index=0ms dataset=0ms layers=3ms merge=0ms bundles=0ms)

$ dv --lang zh report
快照 work
候选 1：未判断 1

## 未判断（1）
  - [未判断] fieldset:fields:Order#region.,Order#subtotal.;literals:num:0.13,str:CN  [numeric_diff(0.08) · ast_skel=1.00]  66e3d6b2744b15fd
      src/rules/cart.ts:3-7:cartTax
      src/rules/checkout.ts:3-7:checkoutTax
      src/rules/invoice.ts:3-7:invoiceTax

材料包: .divergence/work/40-bundles/<key>.md
裁定口径（供人或 Coding Agent 参考）: .divergence/work/REVIEW.md
```

执行 `dv verdict 66e3d6b2744b15fd --verdict fork --consistent no` 录入人工结论后：

```console
$ dv --lang zh report
快照 work
候选 1：要处理 1

## 要处理（1）
  - [要处理] fieldset:fields:Order#region.,Order#subtotal.;literals:num:0.13,str:CN  [numeric_diff(0.08) · ast_skel=1.00]  66e3d6b2744b15fd
      src/rules/cart.ts:3-7:cartTax
      src/rules/checkout.ts:3-7:checkoutTax
      src/rules/invoice.ts:3-7:invoiceTax
```

## 真实开源项目实测

在几个真实开源项目上直接跑了一遍（静态代码对比结果，是否属于刻意设计需由原项目维护者判断）：

- **[oven-sh/bun](https://github.com/oven-sh/bun/tree/f4d77acea0cafb126149762d7b155707ac7d99ec) `@ f4d77acea`（Rust，10 万+ 函数）**：4 秒扫完全仓；排名前 10 里 7 处是真实重复、3 处已经写岔（如 `__proto__` 守卫遗漏、HTML 标签表漂移）、0 条纯误报。
- **[honojs/hono](https://github.com/honojs/hono/tree/v5.0.5) `@ v5.0.5`（TypeScript Web 框架）**：0.1 秒扫完；排名前 10 里 7 处真实重复、2 处写岔（服务端与浏览器端 `<title>`/`<script>` 处理不一致）、0 条纯误报。
- **[facebook/react](https://github.com/facebook/react/tree/v19.3.1/compiler/packages/babel-plugin-react-compiler) `@ v19.3.1`（React Compiler，TypeScript）**：0.2 秒扫完；排名前 10 找出 2 处不一致，包括两处对 `useMemo`/`useCallback` 别名识别的语义差异。

完整表格、具体案例与大型 Rust 仓库的跑法见[实测评估与局限](benchmarks.md#bun-case-study)。

## 工作流程

```mermaid
flowchart LR
    A["SCIP 索引<br/>(Rust / Python / TS / JS / 其他语言)"] --> B["dv scan<br/>(本地扫描)"]
    B --> C["一页审阅文档<br/>(.divergence/work/40-bundles/)"]
    C --> D["dv judge<br/>(可选 AI 初筛)"]
    C --> E["dv verdict<br/>(人工复核账本)"]
    D --> F["汇总报告 / PR 评论"]
    E --> F
    F --> G["dv snapshot 与 dv diff"]
```

<div class="grid cards" markdown>

-   :material-rocket-launch:{ .lg .middle } **快速上手**

    ---

    安装 `dv`，免 Git 跑通自带的 `examples/shop` 示例，并选择适合你的协作路径。

    [:octicons-arrow-right-24: 开始使用](getting-started.md)

-   :material-robot-outline:{ .lg .middle } **配合 Coding Agent 使用**

    ---

    2 条命令（`dv scan` → `dv report`）配合 Claude Code、Cursor、Codex 或 Antigravity——不需要 API Key。

    [:octicons-arrow-right-24: 查看 Agent 指南与 Skill](guides/coding-agents.md)

-   :material-source-pull:{ .lg .middle } **PR 增量审计（CI）**

    ---

    全仓扫描找跨文件重复，但只评论本次 PR 改到的部分——有/无模型都能跑。

    [:octicons-arrow-right-24: 接入 GitHub Actions](guides/pr-audit.md)

-   :material-console:{ .lg .middle } **CLI 命令参考**

    ---

    全部 12 个子命令、全局 `--lang en|zh`、`--flag=value` 语法、退出码与只读保障。

    [:octicons-arrow-right-24: 查看命令参考](reference/cli.md)

-   :material-chart-bar:{ .lg .middle } **实测评估与局限**

    ---

    在 Bun、Hono、React Compiler 等真实开源项目上的实测表现与能力边界。

    [:octicons-arrow-right-24: 阅读实测数据](benchmarks.md)

</div>

!!! note "定位"
    `divergence` 是**候选队列 + 人工复核账本**，不是全自动找 bug 工具。本地扫描负责找出疑似跨文件重复，AI 或人只看一页整理好的代码切片下判断，人工结论（`dv verdict`）永远优先。
