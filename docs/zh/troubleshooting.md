# 常见问题排查

## macOS 提示“无法打开 / 无法验证开发者”

预编译 macOS 二进制当前未签名。如果通过浏览器手动下载被 Gatekeeper 拦截，可执行：

```sh
xattr -d com.apple.quarantine /path/to/dv
```

通过 `scripts/install.sh` 安装通常不会触发浏览器隔离属性。

## `dv scan` 退出码 3（缺少索引器）

运行 `dv doctor` 查看缺失项与对应安装命令：

```sh
dv doctor
```

常用安装命令：

- Rust：`rustup component add rust-analyzer`
- Python：`pnpm add -g @sourcegraph/scip-python`
- TypeScript / JS：`pnpm add -g @sourcegraph/scip-typescript`

如果已有现成的二进制 `.scip` 索引，可直接通过 `dv scan --index index.scip` 跳过索引构建。

## `dv` 退出码 2（配置字段未知）

`divergence.json` 所有结构体均启用严格校验（`deny_unknown_fields`），拼写错误的字段会直接报错。请对照[配置参考](reference/config.md)并用 `dv config show` 核对生效值。

## `dv judge` 在大材料包上超时

`judge.timeout_sec` 默认值为 `120`。约 40KB+ 的超大材料包在较慢端点上可能超时，可在 `divergence.json` 中调大：

```json
{
  "judge": {
    "timeout_sec": 600
  }
}
```

## `dv snapshot` 拒绝运行（HEAD 不一致）

快照绑定扫描时的提交记录。请在当前 `HEAD` 重跑 `dv scan`，或在确认需要覆盖时显式传递 `--force`。

## AI 判断显示为 `stale`

当 `bundle_sha` 或 `prompt_sha` 发生变化（源码变更、材料包参数变化或内置 prompt 更新）时，旧 AI 判断会自动标为 `stale`。重跑 `dv judge` 只会重新评估过期或缺失的候选。

## `dv diff` 提示快照不可比

请查看输出的具体不匹配项：跨协议版本、算法版本、语义实现修订号或配置指纹的快照不能混算。如需对比，请使用同一版本 `dv` 与同一份 `divergence.json` 重扫两期提交。
