# 用 `scip-python` 自检本仓库（Python dogfood）

`divergence` 自己也是 Python 代码：用 `scip-python` 索引本仓库，再用 `dv scan` 找
「同一条规则被多处各写一份」的候选——既是 dogfood，也是**第二语言**（非 TS）的验证。

## 1. 安装工具（pnpm）

```bash
pnpm add -g @sourcegraph/scip-python            # 索引器：提供 scip-python
# scip CLI（把 index.scip 导出成 JSON）：从 github.com/sourcegraph/scip releases 取
# 例如 macOS arm64：scip-darwin-arm64.tar.gz，解压出 scip 放到 PATH（或 <toolchain>/bin/scip）
```

`dv doctor --config examples/self-check/divergence.json` 会检查两个工具是否就绪；
也可以把两者放进工具链目录，用 `adapter.toolchain` 指定：
`<toolchain>/node/node_modules/.bin/scip-python` + `<toolchain>/bin/scip`。

## 2. 扫描

仓库根的 `examples/self-check/divergence.json` 已经写好口径：

```json
{
  "adapter": {"name": "scip-python"},
  "index": {"profile": "py"}
}
```

```bash
dv doctor --config examples/self-check/divergence.json    # 工具链检查
dv scan  --config examples/self-check/divergence.json     # 索引 → 候选 → 材料包
dv layers                                                 # 算法与默认参数
```

- `index.include` 默认 `["src/", "scripts/"]`，已覆盖本仓库的 `src/divergence/` 与 `scripts/`；
  `tests/` 不参与。
- `index.profile: "py"` 让 `typedecl` 的类型定义一节按 Python 语法识别（`class Row:` +
  签名止于深度 0 的 `:`）；没有 Python 档案时也可以 `bundle: {"types": false}` 关掉该节。
- 不想走适配器：把 `scip-python index --output index.scip` 与 `scip print --json index.scip > scip.json`
  手动跑完，用 `dv scan --index scip.json --config …`（`prebuilt` 适配器）一样能扫。

## 3. 预期看到什么

候选是两个确定性算法的并集（高召回，不是结论）：

- `samename`：跨文件同名的顶层定义（函数 / 类 / 模块级常量），例如本仓库里
  重复出现的工具函数（`_git`、`_read_lines`、`render_text`）或同名常量（`EXIT_OK`、`ROOT`、`PARAMS`）；
- `fieldset`：读同一批稀有字段/属性的跨文件函数（`Class#attr.` 这种属性访问），
  例如 `diff._state_counts` / `render._counts` 这类算同一件事的助手。

同名但语义不同的组（如 `describe`、`resolve`、`get`）会出现在候选里，交给 `dv judge`
（或人工 `dv verdict`）用 `shared-shape` / `unrelated` 过滤；想固化就去 `dv snapshot` / `dv report`。

## 4. 与 scip-python 的兼容性

- scip-python 的符号形如 `scip-python python <pkg> <ver> \`src.divergence.cli\`/die().`
  与 `.../Config#get().`、`.../Config#raw.`；`scipdesc` 的 SCIP 描述符规则直接适用：
  函数/方法（`().`）是定义单元、`Class#attr.` 是特征、`Class#` 是类型、模块符号
  `.../__init__:` 被跳过。
- `typedecl` 的 Python 档案识别 `class Name`，签名扫描止于深度 0 的 `:`（括号/方括号/
  花括号/字符串/注释里的 `:` 不算）。
- 已知边界：只按名字识别 `class`，没有 Python 的 type alias 特判；未安装项目依赖时
  scip-python 对外部包的解析可能不完整，但不影响本工具在仓库内代码上的候选算法；
  自检候选多数是重复工具函数/常量，是否需要处理由判断（judge / 人）决定。

## 5. 自动化测试覆盖（不依赖真装 scip-python）

- `tests/test_adapters.py`：`scip-python` 适配器的可用性 / 版本 / build / 失败路径（假工具链脚本）；
- `tests/test_py_fixture.py` + `tests/fixtures/tiny_py/`：scip-python 形状的 `prebuilt` 索引 +
  `index.profile: "py"` → 候选 + 类型定义一节；
- `tests/test_profiles.py`：`PyProfile` 的 `class` 识别与多行签名扫描。
