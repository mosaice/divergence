# Custom Languages (SCIP)

Built-in auto detection covers **Rust**, **Python**, **TypeScript**, and **JavaScript**. For any other language with a [SCIP](https://github.com/sourcegraph/scip) indexer (Go, Java, Kotlin, C++, C#, Ruby, etc.), generate a standard binary `index.scip` and pass it straight to `dv`.

## Workflow

1. Generate a binary `index.scip` using your language's SCIP indexer (for example, `scip-go` or `scip-java`).
2. Pass it to `dv scan`:

```sh
dv scan --index path/to/index.scip
```

3. Adjust `index.include` and `index.exclude` in `divergence.json` so `dv` scans only handwritten source code:

```json
{
  "index": {
    "include": ["internal/", "pkg/"],
    "exclude": ["_test\\.go$", "/vendor/", "\\.pb\\.go$"],
    "profile": "auto"
  }
}
```

## Notes

- **No external protobuf tools needed**: `dv` reads binary `.scip` files directly.
- **Built-in syntax support**: `dv` includes built-in parsers for Python, JS, TS, TSX, and Rust. For other languages, default scanning still matches SCIP symbols and line-based constants/strings; only syntax-tree-specific checks (such as opt-in `ast_shape`) are skipped automatically for unsupported extensions.
