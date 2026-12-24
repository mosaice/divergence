# 快速上手

本页带你在几分钟内安装 `dv`、跑通离线示例，并把 `dv` 接到真实仓库与 PR 审查流程中。

## 1. 安装 `dv`

=== "macOS / Linux（推荐）"

    安装脚本自动识别系统与 CPU 架构，从 GitHub Releases 下载预编译二进制并校验 SHA256，默认安装到 `~/.local/bin/dv`：

    ```sh
    curl -fsSL https://raw.githubusercontent.com/mosaice/divergence/main/scripts/install.sh | sh
    ```

    如需自定义安装目录或指定版本，可通过环境变量控制：

    ```sh
    curl -fsSL https://raw.githubusercontent.com/mosaice/divergence/main/scripts/install.sh | DV_INSTALL_DIR=/usr/local/bin sh
    ```

=== "手动下载 Releases"

    直接前往 [GitHub Releases 最新版本](https://github.com/mosaice/divergence/releases/latest) 下载对应平台的压缩包与 `SHA256SUMS`：

    - `aarch64-apple-darwin`（Apple Silicon macOS）
    - `x86_64-apple-darwin`（Intel macOS）
    - `x86_64-unknown-linux-gnu`（Linux x86_64）
    - `aarch64-unknown-linux-gnu`（Linux ARM64）
    - `x86_64-pc-windows-msvc`（Windows x86_64，`.zip` 内含 `dv.exe`）

    !!! warning "macOS 浏览器手动下载提示"
        预编译二进制当前未购买 Apple 开发者签名/公证。通过浏览器手动下载后若被 Gatekeeper 拦截，可执行：

        ```sh
        xattr -d com.apple.quarantine /path/to/dv
        ```

=== "从源码编译"

    需要 Rust 1.80+：

    ```sh
    git clone https://github.com/mosaice/divergence.git
    cd divergence
    cargo build --release --manifest-path rust/Cargo.toml --locked
    ./rust/target/release/dv --version
    ```

## 2. 安装语言对应的 SCIP 索引器

`dv` 与外部 SCIP 索引器解耦：**你只需要为你仓库里用到的语言安装对应索引器**。静态 `tree-sitter`（Python / JS / TS / TSX / Rust）已内置编译在 `dv` 二进制中，无需额外安装。

=== "Rust"

    ```sh
    rustup component add rust-analyzer
    ```

=== "Python"

    ```sh
    pnpm add -g @sourcegraph/scip-python
    # 或：npm install -g @sourcegraph/scip-python
    ```

=== "TypeScript / JS"

    ```sh
    pnpm add -g @sourcegraph/scip-typescript
    # 或：npm install -g @sourcegraph/scip-typescript
    ```

=== "其它语言（通用 SCIP）"

    任意能够输出标准二进制 `index.scip` 的索引器都可以直接接入：

    ```sh
    dv scan --index /path/to/index.scip
    ```

装完后运行一次自检：

```sh
dv doctor
```

如果当前仓库所需的索引器未安装或不在 `PATH`，`dv doctor` 会直接标出 `[FAIL]` 并给出对应的安装命令（退出码 `3`）。

## 3. 三分钟离线体验（`examples/shop`）

克隆本仓库后，无需安装任何 Node/SCIP 索引器，直接用预置的 `examples/shop/index.scip` 跑完完整闭环：

```sh
cp -r examples/shop /tmp/dv-shop && cd /tmp/dv-shop
git init && git add . && git commit -m "init"   # 快照需绑定 git HEAD

dv scan --index index.scip                      # 生成 1 组候选与 1 份自包含材料包
ls .divergence/work/40-bundles/                 # 查看材料包 *.md（不含展示 cid）
# 模拟人工复核结论（按稳定 key 存储）
dv verdict c001 --verdict fork --consistent no --note "US 税率 cart/invoice=8, checkout=13"
dv snapshot                                     # 冻结为不可变快照
dv report --format md                           # 生成 Markdown 报告
```

!!! tip "关于 `examples/shop`"
    `examples/shop` 里同一条税额计算写了三遍，`cart.ts` 与 `invoice.ts` 对非 `CN` 地区取 `0.08`，而 `checkout.ts` 取 `0.13`。你也可以运行 `dv bench --repo examples/shop --index examples/shop/index.scip` 查看候选算法在 5 族合成变异上的离线召回率。

## 4. 接入真实仓库

在你的仓库根目录直接运行：

```sh
dv scan                                         # 自动探测语言 → 建索引 → 候选 → 材料包
# 兼容任何 OpenAI /chat/completions 接口
dv judge --endpoint http://localhost:11434/v1 --model qwen2.5-coder:7b
dv snapshot && dv report --format md
```

### PR 增量审计模式

PR 场景下依然跑全仓 `dv scan`（保留跨文件视野），再只对本次 PR 改动行命中的候选做判断和输出紧凑评论：

```sh
dv scan --repo .
dv judge --changed origin/main                  # 可选：有模型时仅判 PR 命中候选
dv report --work --changed origin/main --format pr-md
```

### 可选配置文件（`divergence.json`）

`dv` 默认零配置即可工作。当你想排除特定目录、或把人工复核账本 `feedback.jsonl` 纳入 git 跟踪时，可以在仓库根目录放一个最小 `divergence.json`：

```json
{
  "adapter": { "name": "auto" },
  "index": {
    "profile": "auto",
    "include": ["src/"],
    "exclude": ["/tests/", "/node_modules/", "/target/"]
  },
  "ledger": {
    "feedback_path": ".divergence/feedback.jsonl"
  }
}
```

## 命令速查

| 命令 | 用途 | 常用示例 |
|---|---|---|
| `dv scan` | 建/读 `.scip` 索引并生成候选与材料包 | `dv scan --index index.scip` |
| `dv judge` | 读取材料包调用模型接口做结构化判断 | `dv judge --changed origin/main --dry-run` |
| `dv verdict` | 写入或清除人工复核结论（优先于 AI） | `dv verdict c001 --verdict shared-shape` |
| `dv snapshot` | 按当前 git HEAD 冻结不可变快照 | `dv snapshot` |
| `dv diff` | 对比两期快照（先检查口径可比性） | `dv diff prev latest --format md` |
| `dv report` | 输出报告或 PR 评论（只读） | `dv report --work --format pr-md` |
| `dv config show` | 查看生效配置与口径指纹（只读） | `dv config show --json` |
| `dv layers` | 查看内置算法与参数定义（只读） | `dv layers` |
| `dv adapters` | 查看 SCIP 适配器状态（只读） | `dv adapters` |
| `dv doctor` | 自检工具链与缺失索引器提示（只读） | `dv doctor` |
| `dv eval` | 用真实标注评估精度与双标一致性（只读） | `dv eval --labels labels.jsonl` |
| `dv bench` | 在既有索引上跑 5 族变异离线召回基准 | `dv bench --index index.scip` |

任意子命令都支持 `dv <命令> --help` 查看完整参数与示例。
