# 材料包（bundle）

材料包是一个候选（**按稳定 `key` 命名**）的一份 Markdown：**判断方（模型或人）能看到的全部
内容**。硬约束：**只读材料包，不读仓库**；因此材料包必须自包含到「看完就能下判断」。

- 文件名：`40-bundles/<key>.md`；`40-bundles/bundles.json = {key: sha1(材料包全文)}`，
  用于判断缓存 / stale 检测 / 证据复核。
- **结构信号行（`VERSIONS["bundle"] == 3`）**：当候选含 `numeric_diff`、`ast_skel_sim` 或 `same_base_impl` 信号时，头部附加 `- signals: ...`（不含 `cid`）。
- **被省略成员可见（自 v2 起）**：成员超 `max_members`（默认 16）时，
  **列出被省略成员的 `文件:行:名字`**，不让判断方在不知情下下结论。
- **内容不含 `cid`**（`cid` 是每次扫描按排序位置分配的，会变）；材料包内容只由
  候选的稳定信息（`key`、`sources`、`members`、以及 `bundle` 参数）决定 ——
  换算法版本/重排 `cid` 只要材料没变，`bundle_sha` 就不变，旧判断继续有效。

## 结构

```markdown
# 分叉候选 933eaa169efe2ff0

- key: 933eaa169efe2ff0
- layers: fieldset@6, samename@1
- score: 1.0000
- size: 3
- evidence: fieldset:fields:heightTwips,heightRule | samename:name:rowHeightPx;files:3
- signals: numeric_diff(0.08, 0.13) · ast_skel=1.00 · same_base_impl(可能为多态并行) · producer_consumer(可能为写方→读方)   # 可选，存在对应信号时出现
- 片段行号：> 成员本体（标题 文件:起-止），| 本体前后各 15 行上下文

## 1/3 `src/panel.ts:3-7`:rowHeightPx
```ts
    1|import type { Row } from "./types";
    2|
    3>export function rowHeightPx(row: Row): number {
    4>  const twips = row.heightTwips;
    ...
    7>}
```

## 2/3 `src/rules.ts:3-7`:rowHeightPx
…

## 类型定义

### `src/types.ts:1-4` Row（interface，3 个成员引用）

```ts
export interface Row {
  heightTwips: number;
  heightRule: string;
}
```
```

## 头部字段

| 字段 | 含义 |
|---|---|
| `# 分叉候选 <key>` | 稳定身份（不含 cid） |
| `layers` | 贡献算法名@版本（来自 `sources`；多层同中比单层更可信） |
| `score` | 最高分 0~1 |
| `size` | 成员总数（可能大于下面列出的数） |
| `evidence` | 机器为什么把它们排到一起（各来源证据） |
| `片段行号` | 告诉判断方行首符号的约定 |

## 成员片段

- 标题：`## i/N \`文件:起-止\`:名字`；`i/N` 是「列出的第 i 个 / 成员总数」，起止行是**本体范围**。
- 每行：`%5d` 行号 + `>`（本体行）或 `|`（上下文行，本体前后各 `context` 行，夹到文件头尾）。
- 代码围栏语言按扩展名（`langs.fence_lang`）。
- 读不到源码 → `（读不到源码）`（文件可能已被删），不算错误。

## 参数（默认值唯一来源：`bundle.PARAMS`，`Config` 只存覆盖）

| 参数 | 默认 | 说明 |
|---|---|---|
| `context` | 15 | 成员本体前后各带几行上下文（**也是判断校验的证据行窗口**） |
| `member_lines` | 120 | 每个成员本体最多显示几行 |
| `max_members` | 16 | 最多列几个成员 |
| `max_lines` | 900 | 整包上限（不含类型定义一节） |
| `types` | true | 是否带「类型定义」一节 |
| `limit` | 0 | 只给前 N 个候选写材料包（0=全部）；**运营项**，不进 fingerprint |

截断都在正文里明示：`（共 M 个成员，下面只列前 K 个）`、
`…（片段截断，本体原行 a-b，名字 x）`、`（整包 N 行上限，后续 k 个成员未列出）`。

## 类型定义一节（`types: false` 可关）

口径：

- 类型定义 = 索引里本仓库内的 `interface / type / enum / class`：符号描述符以 `#` 结尾、
  位于文件第一层（`scipdesc.type_name`），且定义行源码能经语言档案认出声明种类与名字
  （`profiles.get(index.profile).type_decl`）。
- 「被成员引用」= 出现在成员**签名**（定义行到函数体 `{` / 箭头 `=>` / 声明 `;` 之前，
  由 profile 的 `scan_signature` 决定）里的类型；成员是 type alias 时取整个定义范围。
- 追一层：引用到的 type alias 定义范围内直接引用的本仓库类型。
- 成员读到的字段（`scipdesc.field_owners`）所属类型排最前。
- 每个类型定义最多 60 行、整节最多 400 行（超出有截断注记）；同一类型只出现一次；
  按「字段声明优先 → 被几个成员引用降序」排序。

## 不变量

- 材料包内只出现仓库内相对路径与行号；不出现工作目录/临时目录。
- 行号是源文件 1 基真实行号；判断输出里的「文件:行」必须落在材料包显示范围内
  （校验窗口 = 成员本体 ± `context`）。
- 源码片段含 ```` ``` ```` 时动态升级代码围栏长度，防止材料包围栏逃逸。
- 材料包内容变化 → `bundle_sha` 变化 → 该候选旧判断 stale，下次 `dv judge` 重判。
