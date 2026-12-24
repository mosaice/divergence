# Custom Languages (SCIP)

Built-in `auto` detection covers **Rust**, **Python**, **TypeScript**, and **JavaScript**. For any other language with a [SCIP](https://github.com/sourcegraph/scip) indexer (Go, Java, Kotlin, C++, C#, Ruby, etc.), generate a standard binary `index.scip` and pass it directly to `dv`.

## Workflow

1. Generate a binary `index.scip` using your language's SCIP indexer (for example, `scip-go` or `scip-java`).
2. Pass it to `dv scan`:

```sh
dv scan --index path/to/index.scip
```

3. Adjust `index.include` and `index.exclude` in `divergence.json` so `dv` filters to handwritten source code:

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

- **Zero external protobuf tools required**: `dv` decodes binary `.scip` files natively in Rust.
- **Built-in AST support**: `tree-sitter` grammars are compiled in for Python, JS, TS, TSX, and Rust. For other languages, `fieldset` still extracts SCIP symbols and line-based literal tokens cleanly; AST-only features (`ast_gate`, `ast_shape`, `producer_consumer`) gracefully skip unsupported extensions.
