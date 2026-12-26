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

### 多仓 `v8` 盲评实测

在 **3 个真实开源仓库**（Rust 与 TypeScript）上对 `v8` 做了 3 族模型隔离盲评（客观静态差异记录，不作漏洞定性）：

- **`oven-sh/bun @ f4d77acea`（Rust，412 MB `.scip` / 109,223 单元）**：全量 `src/` 仅耗时 **3.97 s**（峰值 **570.1 MB**，倒排 `merge` 快 **5.6×** 至 `21 ms`），Top-10 命中 **7/10 真实重复**、**3/10 共识分叉**（**0 条纯误报**），`nDCG@10` **`0.4914 → 0.5573`**。
- **`honojs/hono @ v5.0.5`（TypeScript，591 单元）**：耗时 **0.11 s**，Top-10 命中 **7/10 真实重复**（**2/10** 分叉、**0** 纯误报），`nDCG@25` **`0.5545 → 0.6465`（+0.0920）**。
- **`facebook/react @ v19.3.1`（`babel-plugin-react-compiler`，1,049 单元）**：耗时 **0.22 s**，Top-10 命中 **2/10 共识分叉**，检出 `isManualMemoization` 与 `DropManualMemoization` 对别名/导入 hook 的语义差异。

完整表格、源码核对案例与大型 Rust 仓库复现命令见[实测评估与局限](docs/zh/benchmarks.md#bun-case-study)。

## 安装

`dv` 以静态编译的 **Rust 单二进制**分发：内置 `tree-sitter`（Python / JS / TS / TSX / Rust）与原生二进制 `.scip` 解码，零运行时依赖。

**macOS / Linux（推荐）**

```sh
curl -fsSL https://raw.githubusercontent.com/mosaice/divergence/main/scripts/install.sh | sh
dv --version
```

默认安装到 `~/.local/bin`（可用 `DV_INSTALL_DIR` 覆盖），如未在 `PATH` 中请自行加入。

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

在任意项目根目录跑通 **2 条命令本地闭环**（无需 Git、配置文件或 API Key）：

```sh
dv scan                                       # 自动探测语言 → 候选 → 40-bundles/<key>.md + REVIEW.md
dv report                                     # 默认读最新 work/ 清单（末尾附 Agent 路标）
```

正在使用 **Claude Code、Cursor、Codex 或 Antigravity**？直接让它读 `.divergence/work/REVIEW.md` 与 `40-bundles/<key>.md`（可复用 [`skills/divergence/SKILL.md`](skills/divergence/SKILL.md)），详见[配合 Coding Agent 使用](docs/zh/guides/coding-agents.md)。

**无人值守 CI / PR 增量审计**（保留全仓视野，只输出 PR 命中候选的紧凑评论）：

```sh
dv scan --repo .
dv judge --changed origin/main --endpoint https://api.openai.com/v1 --model gpt-4o-mini   # 可选（OPENAI_API_KEY）
dv report --changed origin/main --format pr-md
```

可用 `--lang en` / `--lang zh`（或 `DV_LANG=en|zh`）切换输出语言。
暂未安装索引器？可直接离线体验：`cd examples/shop && dv scan --index index.scip && dv report`（无需 `git init`）。运行 `dv --help` 查看分层命令。

## 局限

- **已支持语言**：默认 `auto` 自动探测 Rust（`rust-analyzer scip`）、Python（`scip-python`）与 TS/JS（`scip-typescript`）；其它语言可通过 `dv scan --index index.scip` 传入标准二进制索引。
- **候选是队列，不是事实**：`samename` 抓不到改名副本；`fieldset` 抓不到不共享字段/字面量信号的规则。6 个开源仓独立双标 top-10 精度为 13/60（21.67%），详见[实测评估与局限](docs/zh/benchmarks.md)。
- **AI 判断只是建议**：建议 PR review 保持 `shadow` 模式；人工结论（`dv verdict`）永远优先。
- **不自动修复 & 不做旧格式迁移**：格式带版本，结构或行为变化直接升版本，不迁移旧快照。

## 文档与参与

- 在线文档（中文）：<https://mosaice.github.io/divergence/zh/>
- 在线文档（English）：<https://mosaice.github.io/divergence/>
- [快速上手](docs/zh/getting-started.md) · [配合 Coding Agent 使用](docs/zh/guides/coding-agents.md) · [CLI 命令参考](docs/zh/reference/cli.md) · [PR 增量审计（CI）](docs/zh/guides/pr-audit.md)
- [架构与约束](docs/zh/contributing/architecture.md) · [算法、版本与参数](docs/zh/contributing/algorithms.md) · [数据与判断协议](docs/zh/reference/protocols.md)
- [质量门禁与协作](docs/zh/contributing/quality-gates.md) · [agent 规则](AGENTS.md)

背景长文：[《从源头约束到分叉追踪》](https://mosaice.github.io/Blog/posts/89/) · [《人负责许愿，机器负责成真：AI 时代的软件形态与 Harness》](https://mosaice.github.io/Blog/posts/90/)。

## 许可

[MIT](LICENSE) © 2026 mosaice
