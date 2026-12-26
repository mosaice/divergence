# divergence

<p class="dv-hero-tagline">找出同一条业务规则被多处各写一份的地方——在副本已经分道之前。</p>

`divergence`（命令行工具 `dv`）是一个静态编译的 **Rust 单二进制**工具：结合原生二进制 [SCIP](https://github.com/sourcegraph/scip) 索引与内置 `tree-sitter` 语法解析，跨文件找出疑似重复的业务规则，把每组候选打包成自包含材料包，并按提交追踪人工或 AI 的复核结论。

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

零运行时依赖，内置 Python、JavaScript、TypeScript、TSX 与 Rust 的 `tree-sitter` 语法。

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

在离线夹具 `examples/shop` 上实测运行：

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

## 多仓 `v8` 盲评实测

在 **3 个真实开源仓库**（Rust 与 TypeScript）上对 `v8` 做了 3 族模型隔离盲评（客观静态差异记录，不作漏洞定性）：

- **`oven-sh/bun @ f4d77acea`（Rust，412 MB `.scip` / 109,223 单元）**：全量 `src/` 仅耗时 **3.97 s**（峰值 **570.1 MB**，倒排 `merge` 快 **5.6×** 至 `21 ms`），Top-10 命中 **7/10 真实重复**、**3/10 共识分叉**（**0 条纯误报**），`nDCG@10` **`0.4914 → 0.5573`**。
- **`honojs/hono @ v5.0.5`（TypeScript，591 单元）**：耗时 **0.11 s**，Top-10 命中 **7/10 真实重复**（**2/10** 分叉、**0** 纯误报），`nDCG@25` **`0.5545 → 0.6465`（+0.0920）**。
- **`facebook/react @ v19.3.1`（`babel-plugin-react-compiler`，1,049 单元）**：耗时 **0.22 s**，Top-10 命中 **2/10 共识分叉**，检出 `isManualMemoization` 与 `DropManualMemoization` 对别名/导入 hook 的语义差异。

完整表格、源码核对案例与大型 Rust 仓库复现步骤见[实测评估与局限](benchmarks.md#bun-case-study)。

## 工作流程

```mermaid
flowchart LR
    A["SCIP 索引<br/>(Rust / Python / TS / JS / 其他语言)"] --> B["dv scan<br/>(确定性分层 + AST)"]
    B --> C["自包含材料包<br/>(.divergence/work/40-bundles/)"]
    C --> D["dv judge<br/>(可选 LLM 裁决槽位)"]
    C --> E["dv verdict<br/>(人工复核账本)"]
    D --> F["五态报告 / pr-md"]
    E --> F
    F --> G["dv snapshot 与 dv diff"]
```

<div class="grid cards" markdown>

-   :material-rocket-launch:{ .lg .middle } **快速上手**

    ---

    安装 `dv`，免 Git 跑通离线 `examples/shop` 示例，并选择适合你的协作路径。

    [:octicons-arrow-right-24: 开始使用](getting-started.md)

-   :material-robot-outline:{ .lg .middle } **配合 Coding Agent 使用**

    ---

    2 条命令（`dv scan` → `dv report`）配合 Claude Code、Cursor、Codex 或 Antigravity——零 API Key。

    [:octicons-arrow-right-24: 查看 Agent 指南与 Skill](guides/coding-agents.md)

-   :material-source-pull:{ .lg .middle } **PR 增量审计（CI）**

    ---

    保留全仓跨文件视野，同时只输出 PR 命中候选的紧凑评论——有/无模型均可运行。

    [:octicons-arrow-right-24: 接入 GitHub Actions](guides/pr-audit.md)

-   :material-console:{ .lg .middle } **CLI 命令参考**

    ---

    全部 12 个子命令、全局 `--lang en|zh`、`--flag=value` 语法、退出码与只读保障。

    [:octicons-arrow-right-24: 查看命令参考](reference/cli.md)

-   :material-chart-bar:{ .lg .middle } **实测评估与局限**

    ---

    多仓 `v8` 盲评基准（`bun` / `hono` / `react-compiler`）与 6 仓双标精度基线。

    [:octicons-arrow-right-24: 阅读实测数据](benchmarks.md)

</div>

!!! note "定位"
    `divergence` 是**候选队列 + 人工复核账本**，不是全自动 bug 发现器。确定性算法负责发现疑似跨文件重复；模型或人只读一页封闭材料包下判断；人工结论（`dv verdict`）永远优先。
