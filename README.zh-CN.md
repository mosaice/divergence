# divergence

**找出同一条业务规则被多处各写一份的地方——在副本已经分道之前。**

[在线文档](https://mosaice.github.io/divergence/zh/) · [English](README.md) · [快速上手](docs/zh/getting-started.md) · [MIT 许可](LICENSE)

> **定位**：`divergence`（命令行工具 `dv`）是**候选队列 + 人工复核账本**，不是全自动 bug 发现器。
> 确定性算法给出候选重复，模型或人读一页自包含材料包下判断，结论按提交存档。
> 在 6 个开源仓库上的实测精度与局限见[实测评估与局限](docs/zh/benchmarks.md)。

## 它解决什么问题

一条业务规则很难只活在一个地方：会被复制、改名、重写——而现在其中一半还是 AI 生成的。
每一份单独看都对，linter、类型检查和单文件 review 都看不见它，因为一个文件里没有任何线索说明别处还有副本。

[`examples/shop`](examples/shop) 里的真实例子——同一条税额计算被写了三遍：

```ts
// src/rules/cart.ts                          // src/rules/checkout.ts
return Math.round(base * (region === "CN"    return Math.round(base * (region === "CN"
  ? 0.13 : 0.08));                             ? 0.13 : 0.13));   // ← 美国税率不一致
```

`subtotal=100, region=US` 时，cart/invoice 算出 **8**，checkout 算出 **13**。

## 安装

`dv` 以静态编译的 **Rust 单二进制**分发：内置 `tree-sitter`（Python / JS / TS / TSX / Rust）与原生二进制 `.scip` 解码，零运行时依赖。

**macOS / Linux（推荐）**

```sh
curl -fsSL https://raw.githubusercontent.com/mosaice/divergence/main/scripts/install.sh | sh
dv --version
```

**Windows / 手动下载**

前往 [GitHub Releases 最新版本](https://github.com/mosaice/divergence/releases/latest) 下载对应平台压缩包与 `SHA256SUMS`：
`aarch64-apple-darwin`、`x86_64-apple-darwin`、`x86_64-unknown-linux-gnu`、`aarch64-unknown-linux-gnu`、`x86_64-pc-windows-msvc`（`.zip`）。

> macOS 预编译二进制当前未签名。若通过浏览器手动下载后被 Gatekeeper 拦截，可执行 `xattr -d com.apple.quarantine /path/to/dv`。

**从源码编译（Rust 1.80+）**

```sh
cargo build --release --manifest-path rust/Cargo.toml --locked
./rust/target/release/dv --version
```

## 快速开始

SCIP 索引器与 `dv` 解耦，只需为你仓库用到的语言安装对应索引器：

```sh
rustup component add rust-analyzer            # Rust
pnpm add -g @sourcegraph/scip-python          # Python
pnpm add -g @sourcegraph/scip-typescript      # TypeScript / JS
```

在任意仓库根目录运行：

```sh
dv doctor                                     # 检查 git、tree-sitter 与索引器（缺什么给安装命令）
dv scan                                       # 自动探测语言 → 候选 → 自包含材料包
dv judge --endpoint http://localhost:11434/v1 \
         --model qwen2.5-coder:7b             # 本地 Ollama（兼容 OpenAI 接口）
# 或云端 API：export OPENAI_API_KEY="sk-..." && dv judge --endpoint https://api.openai.com/v1 --model gpt-4o-mini
dv snapshot && dv report --format md          # 按提交冻结快照；用 dv diff 对比任意两期
```

PR 增量审计模式（保留全仓索引视野，只输出 PR 命中候选的紧凑评论）：

```sh
dv scan --repo .
dv judge --changed origin/main                # 可选
dv report --work --changed origin/main --format pr-md
```

可用 `--lang en` / `--lang zh`（或 `DV_LANG=en|zh`）切换输出语言。
暂未安装索引器？可直接用仓库内预置索引 [`examples/shop`](examples/shop) 离线体验（`dv scan --index index.scip`）。任意子命令均支持 `dv <命令> --help`。

## 局限

- **已支持语言**：默认 `auto` 自动探测 Rust（`rust-analyzer scip`）、Python（`scip-python`）与 TS/JS（`scip-typescript`）；其它语言可通过 `dv scan --index index.scip` 传入标准二进制索引。
- **候选是队列，不是事实**：`samename` 抓不到改名副本；`fieldset` 抓不到不共享字段/字面量信号的规则。6 个开源仓独立双标 top-10 精度为 13/60（21.67%），详见[实测评估与局限](docs/zh/benchmarks.md)。
- **AI 判断只是建议**：建议 PR review 保持 `shadow` 模式；人工结论（`dv verdict`）永远优先。
- **不自动修复 & 不做旧格式迁移**：格式带版本，结构或行为变化直接升版本，不迁移旧快照。

## 文档与参与

- 在线文档（中文）：<https://mosaice.github.io/divergence/zh/>
- 在线文档（English）：<https://mosaice.github.io/divergence/>
- [快速上手](docs/zh/getting-started.md) · [CLI 命令参考](docs/zh/reference/cli.md) · [PR 增量审计（CI）](docs/zh/guides/pr-audit.md)
- [架构与约束](docs/zh/contributing/architecture.md) · [算法、版本与参数](docs/zh/contributing/algorithms.md) · [数据与判断协议](docs/zh/reference/protocols.md)
- [质量门禁与协作](docs/zh/contributing/quality-gates.md) · [agent 规则](AGENTS.md)

背景长文：[《从源头约束到分叉追踪》](https://mosaice.github.io/Blog/posts/89/) · [《人负责许愿，机器负责成真：AI 时代的软件形态与 Harness》](https://mosaice.github.io/Blog/posts/90/)。

## 许可

[MIT](LICENSE) © 2026 mosaice
