# 接入其他语言（SCIP）

内置 `auto` 探测默认支持 **Rust**、**Python**、**TypeScript** 与 **JavaScript**。对于任意提供 [SCIP](https://github.com/sourcegraph/scip) 索引器的语言（如 Go、Java、Kotlin、C++、C#、Ruby 等），只需生成标准二进制 `index.scip` 并传给 `dv` 即可。

## 接入步骤

1. 使用目标语言的 SCIP 索引器生成二进制 `index.scip`（例如 `scip-go`、`scip-java`）。
2. 将索引传给 `dv scan`：

```sh
dv scan --index path/to/index.scip
```

3. 在 `divergence.json` 中配置 `index.include` 与 `index.exclude`，限定手写源码范围：

```json
{
  "index": {
    "include": ["internal/", "pkg/"],
    "exclude": ["_test\\.go$", "/vendor/", "\\.pb\\.go$"],
    "profile": "auto"
  }
}
```

## 说明

- **无需外部 protobuf 工具**：`dv` 在 Rust 内原生流式解码二进制 `.scip` 文件。
- **内置 AST 支持**：`dv` 静态编译了 Python、JS、TS、TSX 与 Rust 的 `tree-sitter` 语法。对于其他语言，`fieldset` 仍可正常提取 SCIP 符号与基于行的字面量特征；仅 AST 专属能力（`ast_gate`、`ast_shape`、`producer_consumer`）会优雅跳过不支持的扩展名。
