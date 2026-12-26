# 接入其他语言（SCIP）

默认自动探测支持 **Rust**、**Python**、**TypeScript** 和 **JavaScript**。对于其他有 [SCIP](https://github.com/sourcegraph/scip) 索引器的语言（如 Go、Java、Kotlin、C++、C#、Ruby 等），只要先生成标准二进制 `index.scip`，再传给 `dv` 就能直接扫描。

## 接入步骤

1. 使用目标语言的 SCIP 索引器生成二进制 `index.scip`（例如 `scip-go`、`scip-java`）。
2. 把索引传给 `dv scan`：

```sh
dv scan --index path/to/index.scip
```

3. 在 `divergence.json` 里配置 `index.include` 和 `index.exclude`，只保留手写源码：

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

- **不需要额外装 protobuf 工具**：`dv` 可以直接读取二进制 `.scip` 文件。
- **内置语法解析范围**：`dv` 内置了 Python、JS、TS、TSX 和 Rust 的语法解析。对于其他语言，默认扫描依然能利用 SCIP 符号和代码里的常量、字符串来配对；只是依赖语法树的辅助检查（如可选的 `ast_shape`）会自动跳过不支持的文件后缀。
