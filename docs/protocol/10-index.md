# 索引协议与适配器

## 索引 = 原生二进制 SCIP（`index.scip`）

单适配器场景产出 `10-index/index.scip` 与 `meta.json`；多适配器（如默认 `auto` 同时探测到 Python + Rust）按规范排序写入 `10-index/<name>/index.scip`，并在 `10-index/meta.json` 记录 `adapter: "scip-python+scip-rust"`、`scip_files: [...]` 与 `adapters: [...]`（由 Rust `indexfile::resolve_scip_paths` 与 Python `indexfile.resolve_scip_paths()` 统一校验不越界出 `10-index/`）。格式是 **[SCIP](https://github.com/sourcegraph/scip)** 原生二进制 Protobuf。Rust（`rust/src/indexfile.rs`）与 Python（`src/divergence/indexfile.py`）均直接流式解码 `.scip` 二进制文件——**无需安装外部 Go `scip` 二进制，不再转储 JSON**。SCIP 是跨语言标准：`scip-typescript`、`scip-python`、`rust-analyzer scip`、`scip-java`、`scip-clang` 等产出同一个 schema，所以候选层只需要写一份。

只用到 SCIP 的两样东西：

- `documents[].relative_path`：仓库内相对路径；
- `documents[].occurrences[]`：`{symbol, symbol_roles, range, enclosing_range}`
  - `symbol_roles & 1` 表示**定义**（否则是引用）；
  - `range` / `enclosing_range` 是 `[起行, 起列, 止行, 止列]`（0 基）；
  - `symbol` 是 SCIP 符号字符串，描述符在最后一个空格之后，如
    `scip-typescript npm pkg 1.0.0 src/`a.ts`/rowHeightPx().` 的描述符是 `rowHeightPx().`。

`meta.json`（同目录）：谁产出的、版本、耗时：

```json
{"adapter": "scip-typescript", "adapter_version": "scip-typescript=0.6.2", "elapsed_sec": 42.1}
```

`adapter_version` 会进快照 meta；两期版本不同时 `diff` 会提示（但不阻断对比）。

## 「手写源码」口径是配置，不是代码

候选层不硬编码语言/目录规则。哪些路径算手写源码由配置决定：

```json
"index": {"include": ["src/", "scripts/"], "exclude": ["\\.test\\.", "/node_modules/", "/target/", "\\.d\\.ts$"]}
```

`kept(path)`：先过 exclude 正则；再看 include（路径以此开头，或以 `/<前缀>` 出现在路径中）。
`include` 为空表示所有未被 exclude 的路径都算。

**换语言改这两项即可**，不是改候选层。

## 语言档案（`index.profile`）

SCIP 的符号描述符语法（`/` 命名空间、`#` 类型成员、`.` term、`().` 方法）是 SCIP 规范，
跨语言统一；实现集中在 `scipdesc.py`，候选算法（`algorithms/`，见 `docs/algorithm.md`）
只 import 它，不再各写一份。

随语言变的是两件小事：

1. **类型声明识别**（`typedecl` 用：某行是不是 interface/class/enum/type alias 声明）；
2. **成员签名的结束位置**（`{` / `=>` / `;` 之前的扫描，C 系语言近似；Python 需要另写）。

它们放在 `profiles.py`（核心唯一允许出现语言语法的地方），配置选：

```json
"index": {"profile": "auto"}
```

内置 `ts`（TS/JS）、`py`（Python）、`rs`（Rust）与 **`auto`**（默认，按每个文件扩展名自动路由；混合仓库可同时识别 Python `class` 与 Rust `struct`/`enum`/`trait`/`type`）。换到没有档案的语言时：`bundle.types: false` 关掉类型定义一节
（其余候选层照常）；或在 `profiles.py` 加一个档案（`type_decl(text)` 与
`scan_signature(lines, start, end)` 两个方法），**不要改 `typedecl.py` 的核心算法**。

## 适配器接口

```python
class Adapter:
    name: str                      # dv adapters 里看到的名字
    help: str
    extensions: tuple[str, ...]    # 负责的源码扩展名（auto 探测依据）
    def detect(repo, kept_files) -> bool
    def available(cfg) -> (bool, 原因)
    def version(cfg) -> str
    def build(repo, out_dir, cfg, log) -> meta dict
```

`build()` 必须在 `out_dir` 里写出 `index.scip` 和 `meta.json`，失败抛
`AdapterError`（CLI 映射成退出码 3）。默认 `adapter.name = "auto"`：仅扫描 `index.include/exclude`
口径内文件并剪枝大目录（`.git` / `.divergence` / `node_modules` / `target` 等），自动驱动全部命中的适配器；
混合仓若某个语言缺工具，默认显式报错（退出码 3）并提示 `--adapter <名称>`，绝不静默漏扫。
注册方式：Python 侧在 `adapters/__init__.py` 里 `from . import your_adapter`（模块里 `@register`）；Rust 侧在 `rust/src/adapters/` 注册。

### 内置适配器

| 名字 | 用途 |
|---|---|
| `scip-typescript` | TS/JS：`scip-typescript index --output index.scip`（有 `pnpm-workspace.yaml` 自动带 `--pnpm-workspaces`）；工具从 `<toolchain>/node/node_modules/.bin/scip-typescript` 或 PATH 取。建索引默认带 `--max-old-space-size=8192`（可用已有 `NODE_OPTIONS` 覆盖） |
| `scip-python` | Python：`scip-python index --project-name <repo名> --output index.scip`；`scip-python` 用 `pnpm add -g @sourcegraph/scip-python` 装；查找顺序 `<toolchain>/node/node_modules/.bin/scip-python` → 退回 PATH；自检配方见 `docs/self-check.md` |
| `scip-rust` | Rust：`rust-analyzer scip . --output index.scip`；支持根目录与子目录 `Cargo.toml`（通过 `merge_scip_files` 原生流式合并并归一化子 crate 的 `relative_path`）；查找顺序 `<toolchain>/bin/rust-analyzer` → 退回 PATH |
| `prebuilt` | 直接复用现成的二进制 `.scip` 文件：`adapter.path`，或仓库根 `index.scip`。别的语言自己跑完 indexer 从这里喂进来；测试与复现也用它 |

```bash
dv scan --index path/to/index.scip         # 等价于 adapter.name=prebuilt + adapter.path=…
```

## 加一门语言

1. 找一个产出二进制 `.scip` 的 indexer（没有就自己写一个把 LSP/编译器符号导出成上述 Protobuf schema）。
2. 写一个适配器（或者先手动跑 indexer，用 `prebuilt`）：`build()` 调 indexer、写 `meta.json`。
3. 在 `divergence.json` 里改 `index.include` / `index.exclude`、`adapter.name` 和
   `index.profile`（没有对应语言档案就先 `bundle: {"types": false}`）。
4. 跑 `dv layers` 看已有层在该语言上产出什么。**候选层的算法只依赖 SCIP 符号字符串**：
   - `samename`：符号描述符里只有一层名字（无 `# . : /`）的定义（`scipdesc.top_name`）；
   - `fieldset`：描述符以 `().` 结尾（函数/方法）或 `.` 结尾且不含 `#` 的顶层 term 是
     定义单元；类型成员字段（`Type#field.`）不算单元，只作被读的特征；特征 = 描述符以 `.`
     结尾且不含 `:` 的仓库内符号（`scipdesc.is_*`）。
   算法契约/版本/参数/新增方式见 `docs/algorithm.md`；算法只拿 `Dataset + params`，
   不读配置、不写文件。
5. 若某语言的符号形状与约定不同（例如描述符不按 `Type#member` 分层），
   就加一层新的候选层；不要改已有层去特判语言（那就把接口毁了）。

## 已知边界

- `fieldset` 的稀有度阈值默认按「常见特征」算（`df > min(max_df_abs, max(max_df*units, df_floor))`）；
  小仓库 units 少时阈值落到 `df_floor=8`，此时 `df ≤ 8` 的特征算稀有。
- 索引只覆盖 indexer 支持的文件类型；其它语言文件不参与候选层。
- Rust 与 Python 均直接流式解码原生二进制 `.scip` Protobuf，单个 `Document` 设 `MAX_DOCUMENT_BYTES = 128 MiB` 安全上限以防畸形输入导致内存暴涨。
