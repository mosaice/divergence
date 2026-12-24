# 快速上手

五分钟完成安装、扫描、录入结论与存档快照。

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

## 2. 按需安装 SCIP 索引器

SCIP 索引器与 `dv` 解耦，只需为你仓库使用的语言安装对应索引器：

```sh
rustup component add rust-analyzer            # Rust
pnpm add -g @sourcegraph/scip-python          # Python
pnpm add -g @sourcegraph/scip-typescript      # TypeScript / JavaScript
```

用 `dv doctor` 检查环境：

```console
$ dv --lang en doctor
[OK  ] config                   fingerprint=b73c78736a38
[OK  ] git                      git version 2.54.0 (Apple Git-157)
[OK  ] tree-sitter              statically compiled (py/js/ts/tsx/rs)
[OK  ] repo                     .
[OK  ] repo.git                 HEAD=17bcfd1 (main)
[OK  ] adapter.scip-typescript  scip-typescript=0.6.2
[OK  ] adapter.scip-python      scip-python=0.6.8
[OK  ] adapter.scip-rust        rust-analyzer=rust-analyzer 1.100.1 (20ddd0171 2026-11-25)
```

若缺少任意索引器，`dv doctor` 会直接打印对应的安装命令。

## 3. 离线体验（`examples/shop`）

暂未安装索引器？可以直接用仓库内置的 `examples/shop/index.scip` 跑通完整流程：

```sh
git clone https://github.com/mosaice/divergence.git
cd divergence/examples/shop
git init && git add . && git commit -m "init"

dv scan --index index.scip
dv report --work
```

你会看到：

```console
dv scan: adapter=prebuilt docs=5 units=4 candidates=1 bundles=1 total=6ms (index=0ms dataset=0ms layers=3ms merge=0ms bundles=0ms)
快照 work
提交 6bd349f36d
候选 1：未判断 1

## 未判断（1）
  - [未判断] fieldset:fields:Order#region.,Order#subtotal.;literals:num:0.13,str:CN  66e3d6b2744b15fd
      src/rules/cart.ts:3-7:cartTax
      src/rules/checkout.ts:3-7:checkoutTax
      src/rules/invoice.ts:3-7:invoiceTax
```

用稳定 `key`（或展示号 `c001`）录入人工结论并存档快照：

```sh
dv verdict 66e3d6b2744b15fd --verdict fork --consistent no --note "US tax rate 0.08 vs 0.13"
dv report --work
dv snapshot
```

此时 `dv report --work` 会显示 `要处理 1`，并返回退出码 `1`。

## 4. 扫描你自己的仓库

在任意包含 Rust、Python、TypeScript 或 JavaScript 的 Git 仓库根目录执行：

```sh
dv scan
dv report --work
```

默认的 `adapter.name = "auto"` 与 `index.profile = "auto"` 会根据 `index.include` / `index.exclude` 口径内的源码文件自动探测语言，并在多语言混合仓里自动合并多个子索引。

## 5. 可选 AI 判断（`dv judge`）

`dv judge` 只将封闭材料包（而非整个仓库）发送给任意兼容 OpenAI `/chat/completions` 的接口。

=== "本地 Ollama"

    ```sh
    dv judge \
      --endpoint http://localhost:11434/v1 \
      --model qwen2.5-coder:7b
    ```

=== "OpenAI / 云端 API"

    密钥只从 `judge.api_key_env` 指定的环境变量读取（默认 `OPENAI_API_KEY`，不写入配置文件）：

    ```sh
    export OPENAI_API_KEY="sk-..."
    dv judge \
      --endpoint https://api.openai.com/v1 \
      --model gpt-4o-mini
    ```

大仓库或超大材料包建议在 `divergence.json` 中将 `judge.timeout_sec` 调至 `600`。

## 6. 切换输出语言

`dv` 支持英文与简体中文 CLI 输出：

```sh
dv --lang en --help    # English
dv --lang zh --help    # 简体中文
export DV_LANG=zh      # 持久设置
```

未设置 `--lang` 与 `DV_LANG` 时，自动从 `LC_ALL`、`LC_MESSAGES`、`LANG` 推断。
