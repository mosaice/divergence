# 快速上手

两分钟跑通跨文件规则分叉扫描——**本地使用不需要 Git 仓库、不需要 `divergence.json`，也不需要 API Key**。

## 1. 安装 `dv`

=== "macOS / Linux"

    ```sh
    curl -fsSL https://raw.githubusercontent.com/mosaice/divergence/main/scripts/install.sh | sh
    dv --version
    ```

    `install.sh` 会对照 [GitHub Releases](https://github.com/mosaice/divergence/releases/latest) 的 `SHA256SUMS` 校验 SHA-256，默认安装至 `~/.local/bin`（可通过 `DV_INSTALL_DIR` 覆盖）。

=== "Windows"

    前往 [GitHub Releases 最新版本](https://github.com/mosaice/divergence/releases/latest) 下载 `x86_64-pc-windows-msvc` `.zip` 压缩包，校验 `SHA256SUMS` 后解压 `dv.exe` 并加入 `PATH`。

=== "从源码编译"

    ```sh
    cargo build --release --manifest-path rust/Cargo.toml --locked
    ./rust/target/release/dv --version
    ```

!!! tip "macOS Gatekeeper 提示"
    预编译的 macOS 二进制当前未签名。如果通过浏览器手动下载后被拦截，可执行以下命令移除隔离属性：
    ```sh
    xattr -d com.apple.quarantine /path/to/dv
    ```

## 2. 用自带的离线示例试跑（`examples/shop`）

不需要装 SCIP 索引器，也**不需要 `git init`**。直接用自带的 `examples/shop/index.scip`：

```sh
git clone https://github.com/mosaice/divergence.git
cd divergence/examples/shop

dv scan --index index.scip
dv report
```

你会看到：

```console
dv scan: adapter=prebuilt docs=5 units=4 candidates=1 bundles=1 total=6ms (index=0ms dataset=0ms layers=3ms merge=0ms bundles=0ms)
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

直接打开 `.divergence/work/40-bundles/66e3d6b2744b15fd.md`（或连同 `.divergence/work/REVIEW.md` 交给你的 Coding Agent），一眼就能看到 `cartTax`/`invoiceTax` 的 `0.08` 与 `checkoutTax` 的 `0.13` 分歧。

## 3. 扫描你自己的项目

只安装你仓库所用语言对应的 SCIP 索引器：

```sh
rustup component add rust-analyzer            # Rust
pnpm add -g @sourcegraph/scip-python          # Python
pnpm add -g @sourcegraph/scip-typescript      # TypeScript / JavaScript
```

用 `dv doctor` 检查环境（未装 `git` 或非 Git 目录仅报 `WARN`，只影响 `dv snapshot` 与 `--changed`）：

```sh
dv doctor
dv scan
dv report
```

默认 `index.include` 为 `[]`（扫描全部非排除源码文件），常见测试、构建和依赖目录已自动排除。

!!! tip "将 `.divergence/` 加入 `.gitignore`"
    `dv scan` 会在项目根目录生成 `.divergence/work/`（含二进制 `index.scip`）。建议将 `.divergence/` 加入 `.gitignore`，避免本地扫描弄脏 `git status`。

## 4. 选择评审方式

- **本地配合 Coding Agent（推荐）**：让 Claude Code、Cursor、Codex 或 Antigravity 读取 `.divergence/work/REVIEW.md` 与 `40-bundles/<key>.md`。详见[配合 Coding Agent 使用](guides/coding-agents.md)。
- **无人值守 CI / 调用 HTTP 接口**（`--endpoint` 会自动拼接 `/chat/completions`）：

=== "本地 Ollama"

    本地 Ollama 无需设置 `OPENAI_API_KEY`：

    ```sh
    dv judge \
      --endpoint http://localhost:11434/v1 \
      --model qwen2.5-coder:7b
    ```

=== "OpenAI / 云端 API"

    ```sh
    export OPENAI_API_KEY="sk-..."
    dv judge \
      --endpoint https://api.openai.com/v1 \
      --model gpt-4o-mini
    ```

- **可选长期账本**：用 `dv verdict <key> --verdict unrelated` 静音已知误报，或用 `dv snapshot` + `dv diff` 存档对比 Git 提交。详见[复核账本与快照对比](guides/workflow.md)。

## 5. 切换输出语言

```sh
dv --lang en --help    # English
dv --lang zh --help    # 简体中文
export DV_LANG=zh      # 持久设置
```
