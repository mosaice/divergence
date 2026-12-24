# divergence

找出同一条业务规则被多处各写一份的代码——在副本已经分道之前。
{: .dv-hero-tagline }

[快速上手](getting-started.md){ .md-button .md-button--primary }
[GitHub 仓库](https://github.com/mosaice/divergence){ .md-button }

!!! info "定位"
    `divergence`（命令行工具 `dv`）是一份**候选队列 + 人工复核账本**，不是全自动 bug 发现器。
    确定性算法找出候选重复，模型或人读一页自包含材料包下判断，结论按提交存档。
    在 6 个开源仓库上的实测精度与局限见[实测评估与局限](eval.md)。

## 它解决什么问题

一条业务规则很难只活在一个地方：它会被复制、改名、重写——而现在其中一半还是 AI 生成的。
每一份单独看都合法，测试也可能全绿；只有**同一个输入算出不同结果**时，分道才暴露出来。

以下是仓库里 [`examples/shop`](https://github.com/mosaice/divergence/tree/main/examples/shop) 的真实例子——同一条税额计算被写了三遍：

```ts
// src/rules/cart.ts                            // src/rules/checkout.ts
return Math.round(base * (region === "CN"       return Math.round(base * (region === "CN"
  ? 0.13 : 0.08));                                ? 0.13 : 0.13));  // (1)!
```

1. 非 `CN` 地区（如 `US`）在 `cart.ts` / `invoice.ts` 算出 **8**，在 `checkout.ts` 算出 **13**。没有任何测试报错，但结账页多收 5 块。

## 一行安装 `dv`

`dv` 以静态编译的 **Rust 单二进制**分发：内置 `tree-sitter` 语法解析与原生二进制 `.scip` 解码，零运行时依赖。

=== "macOS / Linux（推荐）"

    ```sh
    curl -fsSL https://raw.githubusercontent.com/mosaice/divergence/main/scripts/install.sh | sh
    dv --version
    ```

=== "Windows"

    前往 [GitHub Releases 最新版本](https://github.com/mosaice/divergence/releases/latest) 下载 `x86_64-pc-windows-msvc` `.zip` 压缩包，解压后将 `dv.exe` 加入 `PATH`。

=== "从源码编译"

    ```sh
    cargo build --release --manifest-path rust/Cargo.toml --locked
    ./rust/target/release/dv --version
    ```

!!! tip "语言索引器按需安装"
    `dv` 与各语言的 SCIP 索引器保持解耦。安装完 `dv` 后运行 `dv doctor`，它会检查你的仓库语言并给出对应的安装命令（Rust / Python / TS），也可以直接用 `dv scan --index index.scip` 传入任意语言生成的二进制索引。

## 核心工作流

```sh
dv doctor                                            # 检查 git、tree-sitter 与语言索引器
dv scan                                              # 自动探测语言 → 生成候选与材料包
dv judge --endpoint http://localhost:11434/v1 \      # 读取材料包做结构化判断（不读仓库）
         --model qwen2.5-coder:7b
dv snapshot && dv report --format md                 # 按 HEAD 提交冻结快照并生成报告
```

## 文档导航

<div class="grid cards" markdown>

-   :material-rocket-launch-outline:{ .lg .middle } **快速上手**

    ---

    多平台安装、`dv doctor` 索引器指引、离线 `examples/shop` 演练与 PR 增量审计配置。

    [:octicons-arrow-right-24: 开始使用](getting-started.md)

-   :material-compass-outline:{ .lg .middle } **设计理念与团队接入**

    ---

    「确定性外壳 + 受限 AI 裁决槽位」七个设计取舍、三种团队接入方式与 Python 验证台说明。

    [:octicons-arrow-right-24: 阅读指南](guide.md)

-   :material-layers-outline:{ .lg .middle } **架构与算法**

    ---

    Rust/Python 双栈分层约束、单一来源规则、`samename` / `fieldset` / `ast_shape` 契约与基准。

    [:octicons-arrow-right-24: 架构与分层](architecture.md) · [:octicons-arrow-right-24: 算法与基准](algorithm.md)

-   :material-file-document-outline:{ .lg .middle } **协议规范**

    ---

    流水线总览、二进制 SCIP 索引、材料包格式、五态判断计算与不可变快照对比。

    [:octicons-arrow-right-24: 判断与五态](protocol/30-judge.md) · [:octicons-arrow-right-24: 总览](protocol/00-pipeline.md)

</div>

## 背景长文

- [《从源头约束到分叉追踪：AI 时代的产品治理演进》](https://mosaice.github.io/Blog/posts/89/)
- [《人负责许愿，机器负责成真：AI 时代的软件形态与 Harness》](https://mosaice.github.io/Blog/posts/90/)
