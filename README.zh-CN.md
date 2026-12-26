# divergence

**找出同一条业务规则被多处各写一份的地方——在副本已经分道之前。**

[在线文档](https://mosaice.github.io/divergence/zh/) · [English](README.md) · [快速上手](docs/zh/getting-started.md) · [MIT 许可](LICENSE)

> **定位**：`divergence`（命令行工具 `dv`）是**候选队列 + 人工复核账本**，不是全自动找 bug 工具。
> 本地扫描先找出疑似重复的业务规则，把每组代码整理成一页审阅文档交给 AI 或人判断，并按提交持续记录复核结论。
> 在真实开源项目上的实测表现与局限见[实测评估与局限](docs/zh/benchmarks.md)。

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

### 真实开源项目实测

在几个真实开源项目上直接跑了一遍（静态代码对比结果，是否属于刻意设计需由原项目维护者判断）：

- **[oven-sh/bun](https://github.com/oven-sh/bun/tree/f4d77acea0cafb126149762d7b155707ac7d99ec) `@ f4d77acea`（Rust，10 万+ 函数）**：4 秒扫完全仓；排名前 10 里 7 处是真实重复、3 处已经写岔（如 `__proto__` 守卫遗漏、HTML 标签表漂移）、0 条纯误报。
- **[honojs/hono](https://github.com/honojs/hono/tree/v5.0.5) `@ v5.0.5`（TypeScript Web 框架）**：0.1 秒扫完；排名前 10 里 7 处真实重复、2 处写岔（服务端与浏览器端 `<title>`/`<script>` 处理不一致）、0 条纯误报。
- **[facebook/react](https://github.com/facebook/react/tree/v19.3.1/compiler/packages/babel-plugin-react-compiler) `@ v19.3.1`（React Compiler，TypeScript）**：0.2 秒扫完；排名前 10 找出 2 处不一致，包括两处对 `useMemo`/`useCallback` 别名识别的语义差异。

完整表格、具体案例与大型 Rust 仓库复现命令见[实测评估与局限](docs/zh/benchmarks.md#bun-case-study)。

## 安装

`dv` 是一个开箱即用的单文件命令行工具：内置 Python / JS / TS / TSX / Rust 语法支持，直接读取二进制 `.scip` 文件，零运行时依赖。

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

**无人值守 CI / PR 增量审计**（全仓扫描找跨文件重复，但只评论本次 PR 改到的部分）：

```sh
dv scan --repo .
dv judge --changed origin/main --endpoint https://api.openai.com/v1 --model gpt-4o-mini   # 可选（OPENAI_API_KEY）
dv report --changed origin/main --format pr-md
```

可用 `--lang en` / `--lang zh`（或 `DV_LANG=en|zh`）切换输出语言。
暂未安装索引器？可直接用自带的离线示例体验：`cd examples/shop && dv scan --index index.scip && dv report`（无需 `git init`）。运行 `dv --help` 查看分组命令。

## 局限

- **已支持语言**：默认 `auto` 自动探测 Rust（`rust-analyzer scip`）、Python（`scip-python`）与 TS/JS（`scip-typescript`）；其它语言可通过 `dv scan --index index.scip` 传入标准二进制索引。
- **候选只是待查队列，不是定论**：按函数名匹配找不到改名副本，按字段和常量匹配也找不到没有共同字段或数值特征的规则。在 6 个开源仓库实测中，前 10 条里约有 1/5（13/60）是确诊分叉，详见[实测评估与局限](docs/zh/benchmarks.md)。
- **AI 判断只是建议**：建议 PR 评审先保持只提示、不拦截；人工结论（`dv verdict`）永远优先。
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
