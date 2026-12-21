# 候选算法：契约、版本、参数与基准

候选算法是「哪几处代码可能在算同一条规则」的唯一来源，它是纯函数模块：
读 `(data, params)`，返回同格式的 `groups` / `candidates`。本文是它的规格说明。

## 1. 模块与边界

```
src/divergence/scipdesc.py        SCIP 符号描述符语法（纯函数，跨语言共享）
src/divergence/dataset.py         算法输入：Dataset(scip_json, kept) / ListDataset(docs, kept)
src/divergence/algorithms/
  __init__.py                     注册表 name@version、resolve、impl_sha
  contract.py                     输出格式校验：normalize_group / validate_candidate
  samename/v1.py                  同名顶层定义
  fieldset/core.py                extract / score_pairs / cluster 三段纯函数
  fieldset/v1.py                  PARAMS + 调用 core
  merge/overlap_v1.py             跨层合并 + 截断 + 排序 + cid/key
src/divergence/bundle.py          PARAMS（材料包参数）
src/divergence/diff.py            PARAMS（对比配对阈值）
src/divergence/protocol.py        VERSIONS（协议命名版本）
src/divergence/settings.py        配置 → 生效参数 + fingerprint（唯一聚合点）
```

约束（`tests/test_architecture.py` 强制）：

- 算法模块只允许依赖 `protocol / params / scipdesc / model` 和同层 `algorithms`；
  不得 import `config / layout / log / store / judge / bundle / diff / render / settings / cli / pipeline`；
- 不得 `open()` / import `os`/`shutil`/`glob`（不碰文件系统，需要产出附属文件就返回
  `artifacts` 文本，由编排层落盘）；
- 不得 `print` / 不联网；不得对 `params` 用 `.get(key, 默认值)`（参数已完整解析）。

## 2. 契约

**定义单元**（`scipdesc.is_unit_desc`）：函数/方法（描述符以 `().` 结尾，含方法
`Class#m().`）或顶层 term（`.` 结尾且**不含 `#`** 的常量/箭头函数）。**类型成员字段
`Type#field.` 不是单元**，它只是被读的特征——早期把它们算进单元会污染单元计数/df 阈值，
也会让 bench 克隆出没有意义的“函数”。

### 层算法（`@register_layer`）

```python
class X:
    KIND = "layer"; NAME = "x"; VERSION = 1; TITLE = "一句话"
    PARAMS = {"k": Spec(int, 2, min=1, doc="…")}
    SOURCES = ()                     # 可选：同包内参与 impl_sha 的额外文件（如 "core.py"）
    def run(self, data, params):
        # data.documents() -> 每次调用返回新的文档迭代器（可重复读）
        # data.kept(path)  -> 该路径算不算手写源码（口径已解析好）
        # params           -> dict，已由 PARAMS + 用户覆盖解析、校验完
        return {
            "groups": [{"members": ["文件:起-止:名字", ...], "score": 0..1,
                        "evidence": "证据短串", "extra"?: {…}}, ...],
            "diagnostics": {...},              # 进 20-layers/<name>@<版本>/diagnostics.json
            "artifacts": {"pairs.tsv": "文本"}, # 可选；进同目录
        }
```

`groups` 会被 `contract.normalize_groups()` 校验：成员去重排序、至少
`protocol.GROUP_MIN_MEMBERS`（2）个、`score` 数字夹到 0~1、只允许
`members/score/evidence/extra` 四个字段。

### merge 算法（`@register_merge`）

```python
def run(self, groups, params):
    # groups: [{"source": {"name": ..., "version": ...}, "group": <规范化组>}, ...]
    # 返回 {"candidates": [...], "diagnostics": {...}, "artifacts"?: {...}}
```

候选（`candidates.jsonl` 一行，`VERSIONS["candidates"] == 2`）：

```jsonc
{"cid": "c001",                       // 本次扫描的位置号（c001 起）
 "key": "933eaa169efe2ff0",           // 稳定身份：成员「文件:名字」集合的 sha1 前 16 位
 "layers": ["fieldset", "samename"],  // sources 里 name 去重后的顺序
 "sources": [                         // 每个参与算法：名字+版本+层内分数+证据
   {"kind": "layer", "name": "fieldset", "version": 1,
    "score": 1.0, "evidence": "fields:heightTwips,heightRule"},
   {"kind": "layer", "name": "samename", "version": 1,
    "score": 0.6667, "evidence": "name:rowHeightPx;files:3"}],
 "score": 1.0, "size": 3, "evidence": "fieldset:… | samename:…",
 "members": ["src/panel.ts:3-7:rowHeightPx", "…"],
 "extra": {"merged": {...}, "truncated": false}}   // 可选
```

`contract.validate_candidates()` 检查：字段白名单、key 长度 16、sources 非空且合法、
`layers` 与 sources 一致、`size == len(members)`、`cid` 顺序编号、key 不重复。

## 3. 版本（`name@version`）与实现指纹

- 注册表 key = `(kind, name, version)`；同一 name 可同时注册多个 version。
- 选择：配置/CLI 写 `{"name": "fieldset", "version": 2}`；**不写 version 取该 name 最高版本**。
  未知 name / 未知 version / 非对象、带未知字段 → `AlgorithmError`（列出可用项）。
- `impl_sha = sha1(模块源码 + SOURCES 声明的同目录文件)[:12]`，随注册计算，写进：
  `work/meta.json`、快照 `meta.json`、候选指纹 payload、`dv layers` 输出。
- **升级规则**：
  - 行为变了（输出可能不同）→ `VERSION += 1`（不兼容旧版本快照的对比）；
  - 只是重构、输出逐字节不变 → 不必升版本，`impl_sha` 会变，`dv diff` 会提示
    「同版本实现已变」并判不可比（防静默）；
  - 改了 schema（字段增删）→ 升 `protocol.VERSIONS["candidates"]`，并改 `contract.py`。
- 版本是**算法行为版本**，不是 semver；不写兼容旧版本代码。

## 4. 参数（`Spec`）与默认值的唯一来源

```python
Spec(type, default, min=None, max=None, choices=None, doc="")   # params.py（L0）
```

- 默认值只写在拥有者里：算法 `PARAMS`、`bundle.PARAMS`、`diff.PARAMS`；
  `config.DEFAULTS` **不含**算法参数（`bundle` 段默认是 `{}`，只接受覆盖项）。
- `params.resolve(specs, overrides, where)`：填默认 → 校验未知键/类型/越界/可选取值；
  任何错误抛 `ParamError`（带 where 与可用键）。
- 生效参数（`settings.resolve` 汇总）：
  - 进 `fingerprint`（改变结果身份）：算法 `name/version/params/impl_sha`、merge 同构、
    `index.include/exclude/profile`、bundle 的 `context/member_lines/max_members/max_lines/types`、
    `VERSIONS["candidates"]`；
  - **不进** fingerprint（运营旋钮）：`adapter.*`（含 `node_heap_mb`）、`judge.*`
    （endpoint/model/api_key_env/parallel/timeout_sec/retries）、`bundle.limit`。
- `dv config show [--json]` 打印生效值 + 每项来源（`default` / `config`）+ fingerprint。

当前默认参数：

| 拥有者 | 参数 | 默认 | 约束 |
|---|---|---|---|
| `samename@1` | `min_files` | 2 | ≥2 |
| `fieldset@1` / `fieldset@2` | `min_shared` | 2 | ≥1 |
| | `max_df` | 0.0002 | ≥0 |
| | `max_df_abs` | 500 | ≥1 |
| | `df_floor` | 8 | ≥1 |
| | `top` | 2000 | ≥1 |
| | `max_group` | 30 | ≥2（v2：合并后上限，超过不再合） |
| `fieldset@2` | `use_literals` | true | 数值/字符串字面量也做特征（`0`/`1`/布尔/null 忽略） |
| | `pair_same_file` | false | 允许同文件两单元配对 |
| `overlap@1`/`@2`（merge） | `cross_layer_overlap_min` | 0.5 | 0~1 |
| | `max_members` | 30 | ≥2 |
| `overlap@2` | `overlap_mode` | `jaccard` | `jaccard`=\|交\|/\|并\|；`min`=\|交\|/min(两侧)，v1 口径 |
| | `truncate_policy` | `balanced` | `balanced`=按来源轮转保覆盖；`layer_hits`=v1 口径 |
| `name_sim@1` | `min_score` / `min_shared_tokens` / `min_name_len` / `max_group` / `top_pairs` | 0.5 / 1 / 4 / 10 / 500 | containment=`|交|/min(两侧)`；默认**不进默认 layers**；改名线索，误报偏多 |
| `bundle.PARAMS` | `context` / `member_lines` / `max_members` / `max_lines` / `types` / `limit` | 15 / 120 / 16 / 900 / true / 0 | v2：截断时列出被省略成员 |
| `diff.PARAMS` | `match_overlap_min` | 0.5 | 0~1（对比时参数，不进候选指纹） |

## 5. 配置选择与示例（`<repo>/divergence.json`）

```json
{
  "layers": [
    {"name": "samename"},
    {"name": "fieldset", "version": 1, "params": {"top": 5000}}
  ],
  "merge": {"name": "overlap", "params": {"cross_layer_overlap_min": 0.6}},
  "bundle": {"context": 20},
  "index": {"include": ["src/"], "exclude": ["\\.test\\."], "profile": "ts"},
  "adapter": {"name": "scip-typescript", "toolchain": "~/dv-tc", "node_heap_mb": 8192},
  "judge": {"endpoint": "https://…/v1", "model": "", "api_key_env": "OPENAI_API_KEY",
            "parallel": 4, "timeout_sec": 120, "retries": 1}
}
```

CLI 覆盖（不走配置文件也方便试）：`dv scan --layers fieldset@1,samename --merge overlap@1`；
`dv diff A B --match-overlap-min 0.9`。CLI 覆盖的 `--layers`/`--merge` 只改选择
（name/version）：配置里**同名算法**的 `params` 会保留并合并进来（`dv bench --layers`
同理）。

## 6. 加一个版本 / 加一个算法

**同一算法新版本**：

1. 新建 `algorithms/fieldset/v2.py`（或先在 `core.py` 改算法并由 v2 传新参数）；
2. `@register_layer` 的类写 `NAME = "fieldset"`、`VERSION = 2`、`TITLE`、`PARAMS`（含新增/改动的
   `Spec`），`SOURCES` 列出同目录依赖文件（`core.py`）；
3. 在 `algorithms/__init__.py` 末尾显式 `from .fieldset import v2`；
4. 跑 `tests/test_algorithms.py`（契约：确定性、格式、参数）与 `tests/test_architecture.py`；
5. 更新本文的参数表；需要对比：配置里两个版本同时写即可（`layers` 里两条 `fieldset`）。

**新算法（新层 / 新 merge）**：

1. 建 `algorithms/<name>/v1.py`（或 `merge/<name>_v1.py`），实现契约；只 import L0
   （`protocol/params/scipdesc/model`）与 `..`（注册装饰器）；
2. 在 `algorithms/__init__.py` 末尾显式 import；
3. 加进本文件参数表；不需要改 `pipeline / settings / contract / bundle / store`；
4. 若输出用到新的语义（如新的 `extra` 字段解释）→ 同步协议文档与 `VERSIONS`。

**禁止**：在算法里读 `cfg` / 环境变量 / 写文件；把默认值写死在 `run()` 里；跳过 `contract`
直接产出未校验的候选；改旧版本行为却不升 `VERSION`。

## 7. 基准 `dv bench`

```bash
dv bench --repo R --index path/to/scip.json [--layers samename@1,fieldset@2] \
         [--clones 24] [--seed 0] [--out bench.json] [--json]
```

只读输入（SCIP 索引 + 可选读工作目录里的候选/判断用于标签）；固定 seed；无网络；
唯一写盘是 `--out`。报告字段：

- `recall.<算法@版本>`：植入克隆的召回。
  - 从 kept 路径抽 `--clones` 个定义单元，各造五种克隆文档（同时合成对应源码行，
    让字面量特征也被公平评估）：
    `copy`（原名）、`rename`（只改函数名）、`rename_fields`（函数名+字段符号都改）、
    `const_change`（改名+改一个数字字面量）、`rename_fields_const`（三者一起改）；
  - **逐克隆评估**：每次只把单个克隆文档加入原始语料跑指定算法（不把全部克隆一起塞进去，
    避免克隆单元把 df 阈值抬高、把真重复特征“刷成常见”而虚低召回）；
  - **同一个组里同时出现原成员与克隆成员**记命中；
  - `overall` / `by_variant` / `hits` / `total`。含义：`copy` 测“同源重复”，
    `rename` 测“改名/重写后形状仍相同”（同名类算法天然抓不到 rename）。
- `cost.<算法@版本>`：`seconds`（全部评估累计耗时）、`baseline_seconds`（基线一次）、
  `runs`（基线 + 每个克隆各一次）、`groups`/`diagnostics`（基线原始语料上的组数与诊断）。
- `labels`：读 `.divergence/work/50-judge/` 已有结论：`ai_verdicts` 分布、`ai_fork_rate`、
  人工标注数、AI-人工一致率。**只统计当前候选集里、且 `bundle_sha` 与当前材料包一致的
  判断**；候选已不在的孤儿文件与过期判断不计入，分别记在 `orphan_ignored` /
  `stale_ignored`（`verdict_files_total` 是读到的判断文件总数）。
  **注意**：这是已被人看过的候选，不是随机抽样，只能当参考，不是总体 precision。

局限：植入克隆只覆盖程序能写的变异族，不替代真实仓库的人工标注；
克隆源是 `scipdesc.is_unit_desc` 认可的定义单元（字段/类型成员不在内）；逐克隆评估的
运行次数 = `(1 + 5×clones) × 算法数`，大语料上请调小 `--clones`。
**这个 bench 是回归基准，不是召回证明**：`rename_fields_const` 仍然大量抓不到
（`x*0.13` vs `x*0.15` 这类没有共享字段/共享字面量的改写完全无信号）。

当前基线（仅验证基准可用，见 `tests/test_bench.py` / `tests/test_demo.py`）：

| 语料 | 层 | copy / rename / rename_fields / const_change / rename_fields_const |
|---|---|---|
| `tests/fixtures/tiny`（3 个函数单元） | `samename@1` | 1.0 / 0.0 / 0.0 / 0.0 / 0.0 |
| `tests/fixtures/tiny` | `fieldset@2` | 0.6667 / 0.6667 / 0.6667 / 0.6667 / 0.0 |
| `examples/shop`（4 个函数单元） | `samename@1` | 1.0 / 0.0 / 0.0 / 0.0 / 0.0 |
| `examples/shop` | `fieldset@2` | 1.0 / 1.0 / 1.0 / 1.0 / 0.25 |

字面量特征让 `rename_fields` / `const_change` 从「完全抓不到」变成「可抓」，
但最难一档仍低——这正是 v2 的天花板，不要拿 copy/rename 数字代表真实召回。

真实仓库基线需要在大仓库上跑一次并把 `bench.json` 存进仓库/文档。

## 8. 与协议版本的关系

| 变化 | 动作 |
|---|---|
| 算法行为变 | 升算法 `VERSION` |
| 候选/材料包/判断/快照**字段结构**变 | 升 `protocol.VERSIONS[...]` 对应项 + 改 `contract.py`/文档 |
| 协议标准常量变（组成员下限、证据条数、标题长度…） | 改 `protocol.py`，属破坏性变化，按需升 `VERSIONS` |
| 只调运营旋钮（并发/超时/重试/堆） | 不动任何版本 |


## 9. 升级到 v2 的迁移说明与已知局限

- **默认层自动升到最高版本**：`divergence.json` 里不写 `version` 的层会解析到
  `fieldset@2` / `overlap@2`，这是静默行为变化。想保持旧行为请显式写
  `{"name": "fieldset", "version": 1}` / `overlap@1`。
- **旧判断会 stale**：`protocol.VERSIONS["bundle"]` 1→2（截断时列出被省略成员），
  升级后第一次 `scan`/`judge` 的 `bundle_sha` 会变，已有 AI/人工判断需重新判断；
  `dv diff` 对跨算法版本或 `impl_sha` 变化的快照会标不可比。
- **字面量特征**：evidence 里带类型前缀（`num:0.13` / `str:CN`），不再是裸值；
  模板字符串（含跨行）整体跳过；TS 私有成员 `this.#x` 不当注释；`/.../` 正则字面量
  跳过；数字支持 `0xFF` / `1_000` / `1e3`，保留负号（`-0.13` ≠ `0.13`）。
- **诊断**：`fieldset@2` 的 `diagnostics` 有 `literal_features`、
  `literals_missing_files`（`Dataset.lines` 取不到源码的文件，不会静默当成「没字面量」）、
  `literals_truncated_units`（单元超过 400 行被截断的个数）。看到两者非空时先查
  `repo`/fixture 是否带源码，再判断算法召回。
- **已知局限**：`x*0.13` vs `x*0.15` 这类「字段改名+常量改名」无共享信号仍抓不到；
  `literal_tokens` 是基于行的轻量扫描，不解析跨行字符串拼接/正则边界；
  负号只在表达式开头语境保留（`return -0.13` 保留，`a-7` 不误判为 -7）。
