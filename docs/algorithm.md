# 候选算法：契约、版本、参数与基准

> **当前状态**：6 仓 top-10 独立双标（非 human double-blind）覆盖 60/60=100%，precision@10 = 13/60 = 21.67%（95% Wilson CI 13.12%–33.62%）；独立 50 条样本 1/50 inconsistent（`actual c075`，rank 75/1024）；历史基准 recall@10=0.10、median=55 未达标；judge 参照校准在 top-10 上 inconsistent P 75.0%/R 92.3%（kappa 0.649），负样本为主独立 50 上过度判 fork（fork P 29.6%/kappa 0.253），仅作一筛/待复核入口非终审。定位为候选队列 + 人工复核账本。详见 `examples/real/README.md`、`docs/eval.md`。

候选算法是「哪几处代码可能在算同一条规则」的唯一来源，它是纯函数模块：
读 `(data, params)`，返回同格式的 `groups` / `candidates`。本文是它的规格说明。

**只保留当前版本实现**：算法行为变了就升 `VERSION`（并替换旧实现与注册），
不注册旧版本、不写兼容/迁移代码。

## 1. 模块与边界

```
src/divergence/scipdesc.py        SCIP 符号描述符语法（纯函数，跨语言共享）
src/divergence/dataset.py         算法输入：Dataset(scip_path, kept, repo=None) / ListDataset(docs, kept, ...)
src/divergence/algorithms/
  __init__.py                     注册表 name@version、resolve、impl_sha
  contract.py                     输出格式校验：normalize_group / validate_candidate
  samename/v1.py                  同名顶层定义
  ast_engine.py                   纯内存跨语言 AST 引擎（Tree-sitter 可选 + Python stdlib ast 回退，统一 canonical IR）
  fieldset/core.py                extract / extract_literals / build_features / score_pairs / cluster
  fieldset/v7.py                  PARAMS（含 ast_gate）+ SCIP is_implementation + Rust 词法与常见 trait 过滤（当前版本 v7）
  ast_shape/v1.py                 归一化 AST 2-gram 骨架层（抗全改名副本，opt-in）
  merge/overlap_v7.py             cluster 级 complete-link 跨层合并（Jaccard）+ member_key 安全截断 + 分数归一化 + AST/SCIP 软信号排序 + cid/key
  name_sim/v2.py                  标识符 token containment 相似（含 max_token_df 上限，opt-in）
src/divergence/bundle.py          PARAMS（材料包参数）
src/divergence/diff.py            PARAMS（对比配对阈值）
src/divergence/protocol.py        VERSIONS（协议命名版本）
src/divergence/settings.py        配置 → 生效参数 + fingerprint（唯一聚合点）
```

约束（`tests/test_architecture.py` 强制）：

- 算法模块只允许依赖 `protocol / params / scipdesc / model` 和同层 `algorithms`；
  不得 import `config / layout / log / store / judge / bundle / diff / render / settings / cli / pipeline`；
- 不得 `open()` / import `os`/`shutil`/`glob`（不碰文件系统，需要产出附属文件就返回
  `artifacts` 文本，由编排层落盘）；需要源码行时只能用 `Dataset.lines(path)`；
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
        # data.lines(path) -> 源码行列表（只读；没有 repo/读不到返回 None）
        # params           -> dict，已由 PARAMS + 用户覆盖解析、校验完
        return {
            "groups": [{"members": ["文件:起-止:名字", ...], "score": 0..1,
                        "evidence": "证据短串", "extra"?: {…}}, ...],
            "diagnostics": {...},              # 进 20-layers/<name>@<版本>/diagnostics.json
            "artifacts": {},                   # 可选：{文件名: 文本}；进同目录
        }
```

`groups` 会被 `contract.normalize_groups()` 校验：成员去重排序、至少
`protocol.GROUP_MIN_MEMBERS`（2）个、`score` 数字夹到 0~1、只允许
`members/score/evidence/extra` 四个字段。

当前各层的行为要点：

- `samename@1`：同名顶层定义（跨文件 ≥ `min_files`）。
- `fieldset@7`：跨单元共享**稀有符号特征 + 字面量特征**，按 df/IDF 过滤后配对（同文件
  两个单元也允许配对），再按 **complete-link** 聚类（组内任意两个成员都必须共享
  ≥ `min_shared` 个稀有特征，防止 A~B~C 链式混合）。字面量抽取（`literal_tokens`）支持
  数字（含 hex/下划线/科学计数、前导小数点 `.5`、保留负号）与字符串（准确解码常用转义）；
  跳过 Python 三引号 docstring、模板字符串与 `/.../` 正则字面量；Decimal 超大/超小指数不展开定点数；
  忽略 `0`/`1`/布尔/null；TS 私有成员 `#x` 不当注释（`#` 只在 Python 文件是注释）。
  配对/组分数（v6）：保留双边 `literal_diff` / `literal_diff_signal`；同时新增严格数值分歧
  `numeric_diff` / `diff_numbers`、SCIP `relationships.is_implementation` 零碰撞继承软信号
  `same_base_impl`（经 `scipdesc.method_owners`，不硬删），以及候选级按需 AST 规则门控
  （`ast_gate=True`，统一规范 IR，优先 `tree-sitter`、`.py` 可回退 `stdlib-ast`；当 `ast_parsed >= 2`
  且 `rule_members < 2` 时过滤纯 getter / CLI 接线壳，并输出 `ast_skel_sim` / `ast_dec_shared` /
  `ast_num_diff` / `rule_members`）。有符号并集时 `score = 0.45*symbol_sim + 0.35*literal_sim
  + 0.10*count_term + 0.10*literal_diff_signal`；纯字面量配对（`sym_union == 0`）使用
  `0.55*literal_sim + 0.15*count_term + 0.10*literal_diff_signal`。
- `ast_shape@1`（可选层，默认不进默认 `layers`）：归一化 AST 2-gram 结构骨架相似，专治
  变量/字段全改名副本；仅索引 `has_rule_logic=True` 且骨架 ≥ `min_shingles` 的单元，
  倒排索引 + `df_floor` + 长度剪枝 + `heapq` Top-K + complete-link 聚类。
- `name_sim@2`：顶层名字 token 集合的 containment 相似度（`|交|/min(两侧)`），增加
  `max_token_df`（默认 100）跳过高频通用词防 O(N²)；默认不进默认 `layers`。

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
   {"kind": "layer", "name": "fieldset", "version": 7,
    "score": 1.0, "evidence": "fields:heightTwips,heightRule;literals:num:12700,num:9525"},
   {"kind": "layer", "name": "samename", "version": 1,
    "score": 0.6667, "evidence": "name:rowHeightPx;files:3"}],
 "score": 1.0, "size": 3, "evidence": "fieldset:… | samename:…",
 "members": ["src/panel.ts:3-7:rowHeightPx", "…"],
 "extra": {"merged": {...}, "truncated": false, "norm_score": 0.75}}   // 可选
```

`contract.validate_candidates()` 检查：字段白名单、key 长度 16、sources 非空且合法、
`layers` 与 sources 一致、`size == len(members)`、`cid` 顺序编号、key 不重复。

当前 merge（`overlap@7`）：

- 不同来源（`name@version` 不同）的组用 **Jaccard**（`|交|/|并|`）重叠 ≥
  `cross_layer_overlap_min` 并采用 **cluster 级 complete-link** 合并（两 cluster 内任意
  两条来源组两两重叠 ≥ 阈值才合并，防止链式污染；同来源不合并）。
- 成员并集按 `文件:名字` 去重；超过 `max_members` 时按来源分层轮转保留并**严格按 `member_key` 去重**，
  被省略成员写入 `extra.omitted` 与 `evidence`（`省略:文件:行:名字,…`，超过 50 个
  末尾写 `…共N个`）。
- 分数归一化：来源内组数 ≥5 用百分位；组数 <5 用 `0.5*百分位 + 0.5*绝对分`；
  单组来源直接用绝对分（避免单组恒为 1.0 误排到高分候选前）。原始分保留在
  `sources[].score` / `score`，归一化分在 `extra.norm_score`。
- **证据强度与 AST/SCIP 信号排序（v7）**：evidence tier（含 `fieldset` 或 `ast_shape` 0 > 其它 1；
  仅 `samename` 的组降后）→ 跨文件优先（同文件组降权）→ `rank_strength = strength - 0.005*(size-2)
  + 0.04*(多层印证) + 0.08*(numeric_diff) + 0.10*ast_skel_sim - 0.12*(ast_dec_shared==0, 仅非 None)
  - 0.08*(same_base_impl)` → `numeric_diff` → 是否含字面量 → 是否 `literal_diff` →
  来源内归一化分 → `size` 升序 → 成员串。候选 `score` 仍保持 `[0, 1]` 夹紧的证据强度；
  `extra` 透传 `numeric_diff` / `diff_numbers` / `same_base_impl` / `ast_skel_sim` / `ast_dec_shared`。
- 排序后按稳定 `key` 去重（真实仓库里同一文件可能有多个同名定义，`member_key`
  只看「文件:名字」会把它们归成同一个 key）：保留排序最靠前的一条，其余丢弃并记
  `diagnostics.duplicate_keys_dropped`，保证候选 key 唯一。

## 3. 版本（`name@version`）与实现指纹

- 注册表 key = `(kind, name, version)`；选择：配置/CLI 写
  `{"name": "fieldset", "version": 7}`；**不写 version 取该 name 的当前版本**。
  未知 name / 未知 version / 非对象、带未知字段 → `AlgorithmError`（列出可用项）。
- **内置算法只注册当前版本**：不保留旧版本文件/注册/兼容开关；`version` 字段仍写进
  fingerprint、快照与 `diff` 可比性，用来识别「行为版本不同 → 不可比」。
- `impl_sha = sha1(模块源码 + SOURCES 声明的同目录文件)[:12]`，随注册计算，写进：
  `work/meta.json`、快照 `meta.json`、候选指纹 payload、`dv layers` 输出。
- **升级规则**：
  - 行为变了（输出可能不同）→ `VERSION += 1`，用新 `v<N>.py` 替换旧版本实现并从注册表
    删除旧版本（不共存、不兼容）；
  - 只是重构、输出逐字节不变 → 不必升版本，`impl_sha` 会变，`dv diff` 会提示
    「同版本实现已变」并判不可比（防静默）；
  - 改了 schema（字段增删）→ 升 `protocol.VERSIONS["candidates"]`，并改 `contract.py`。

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
  - **judge prompt_sha 不进扫描 fingerprint**（换 prompt/模型不改变候选身份与可比性）；
    但它写进 verdict `prompt_sha`、快照 `meta.judge` / `forks[].ai.prompt_sha`，
    是 AI 层的绑定：prompt 变了旧判断 `stale`；`diff.comparability` 对 prompt_sha/model
    不同给 warning（候选仍可比，但 AI 判定不可直接对比）。
  - **`ast_backends` 不进扫描 fingerprint**，写进 `work/meta.json` / 快照 `meta`；
    `diff.comparability` 对 AST 后端不一致给软提示（warning）。
- `dv config show [--json]` 打印生效值 + 每项来源（`default` / `config`）+ fingerprint。

当前默认参数：

| 拥有者 | 参数 | 默认 | 约束 / 说明 |
|---|---|---|---|
| `samename@1` | `min_files` | 2 | ≥2 |
| `fieldset@7` | `min_shared` | 2 | ≥1（符号特征 + 字面量特征合计；区分 Py/TS/Rust 词法） |
| | `max_df` | 0.0002 | ≥0（仅当单元数 > 40,000 时高于 `df_floor=8`） |
| | `max_df_abs` | 500 | ≥1 |
| | `df_floor` | 8 | ≥1 |
| | `top` | 2000 | ≥1 |
| | `max_group` | 30 | ≥2（合并后组大小上限，超过不再合并） |
| | `ast_gate` | true | 对已聚类候选按需跑 AST 规则门控（过滤纯 getter/CLI 样板） |
| `ast_shape@1` | `min_shingles` / `min_sim` / `max_df` / `max_df_abs` / `df_floor` / `top` / `max_group` | 8 / 0.65 / 0.05 / 200 / 8 / 500 / 20 | 归一化 AST 2-gram 骨架（抗全改名）；默认**不进默认 layers** |
| `overlap@7`（merge） | `cross_layer_overlap_min` | 0.5 | 0~1（Jaccard） |
| | `max_members` | 30 | ≥2（超出按来源分层保留并按 `member_key` 去重） |
| `name_sim@2` | `min_score` / `min_shared_tokens` / `min_name_len` / `max_token_df` / `max_group` / `top_pairs` | 0.5 / 1 / 4 / 100 / 10 / 500 | containment=`\|交\|/min(两侧)`；默认**不进默认 layers** |
| `bundle.PARAMS` | `context` / `member_lines` / `max_members` / `max_lines` / `types` / `limit` | 15 / 120 / 16 / 900 / true / 0 | 成员超上限时列出被省略成员 |
| `diff.PARAMS` | `match_overlap_min` | 0.5 | 0~1（对比时参数，不进候选指纹） |

## 5. 配置选择与示例（`<repo>/divergence.json`）

```json
{
  "layers": [
    {"name": "samename"},
    {"name": "fieldset", "version": 7, "params": {"top": 5000}}
  ],
  "merge": {"name": "overlap", "params": {"cross_layer_overlap_min": 0.6}},
  "bundle": {"context": 20},
  "index": {"include": ["src/"], "exclude": ["\\.test\\."], "profile": "ts"},
  "adapter": {"name": "scip-typescript", "toolchain": "~/dv-tc", "node_heap_mb": 8192},
  "judge": {"endpoint": "https://…/v1", "model": "", "api_key_env": "OPENAI_API_KEY",
            "parallel": 4, "timeout_sec": 120, "retries": 1}
}
```

CLI 覆盖（不走配置文件也方便试）：`dv scan --layers fieldset@7,samename --merge overlap@7`；
`dv diff A B --match-overlap-min 0.9`。CLI 覆盖的 `--layers`/`--merge` 只改选择
（name/version）：配置里**同名算法**的 `params` 会保留并合并进来（`dv bench --layers`
同理）。

## 6. 改一个算法 / 加一个算法

**算法行为变了（升版本，替换旧实现）**：

1. 在 `algorithms/<name>/v<N>.py` 实现新行为（core 逻辑放同目录 `core.py`，由
   `SOURCES` 列进 `impl_sha`），类写 `NAME`、`VERSION`、`TITLE`、`PARAMS`、`SOURCES`；
2. **删除旧版本文件**，把 `algorithms/__init__.py` 末尾的 import 换成新版本（只注册当前版本）；
3. 更新 `docs/algorithm.md` 参数表、协议文档（若 `bundle`/schema 结构变化则同时升
   `protocol.VERSIONS[...]`）、以及测试/自检基线；
4. 跑 `tests/test_algorithms.py`、`tests/test_architecture.py`、`dv bench` 与
   `python3 scripts/self_check.py`。

**新算法（新层 / 新 merge）**：

1. 建 `algorithms/<name>/v1.py`（merge 用 `algorithms/merge/<name>_v1.py`），实现契约；
   只 import L0（`protocol/params/scipdesc/model`）与 `..`（注册装饰器）；
2. 在 `algorithms/__init__.py` 末尾显式 import；
3. 加进本文件参数表；不需要改 `pipeline / settings / contract / bundle / store`；
4. 若输出用到新的语义（如新的 `extra` 字段解释）→ 同步协议文档与 `VERSIONS`。

**禁止**：在算法里读 `cfg` / 环境变量 / 写文件；把默认值写死在 `run()` 里；跳过 `contract`
直接产出未校验的候选；保留旧版本算法/兼容开关；改行为却不升 `VERSION`。

## 7. 基准 `dv bench`

```bash
dv bench --repo R --index path/to/index.scip [--layers samename@1,fieldset@7] \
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
| `tests/fixtures/tiny` | `fieldset@7` | 0.6667 / 0.6667 / 0.6667 / 0.6667 / 0.6667 |
| `examples/shop`（4 个函数单元） | `samename@1` | 1.0 / 0.0 / 0.0 / 0.0 / 0.0 |
| `examples/shop` | `fieldset@7` | 1.0 / 1.0 / 1.0 / 1.0 / 1.0 |
| `examples/shop`（Tree-sitter） | `ast_shape@1` | 1.0 / 1.0 / 1.0 / 1.0 / 1.0 |

字面量特征让 `rename_fields` / `const_change` 从「完全抓不到」变成「可抓」，
但最难一档仍低——这是当前算法的天花板，不要拿 copy/rename 数字代表真实召回。

真实仓库基线需要在大仓库上跑一次并把 `bench.json` 存进仓库/文档。

## 8. 与协议版本的关系

| 变化 | 动作 |
|---|---|
| 算法行为变 | 升算法 `VERSION`（替换旧实现，不保留旧版本） |
| 候选/材料包/判断/快照**字段结构**变 | 升 `protocol.VERSIONS[...]` 对应项 + 改 `contract.py`/文档 |
| 协议标准常量变（组成员下限、证据条数、标题长度…） | 改 `protocol.py`，属破坏性变化，按需升 `VERSIONS` |
| 只调运营旋钮（并发/超时/重试/堆） | 不动任何版本 |

## 9. 当前行为、升级影响与已知局限

- **不兼容旧版本**：旧 v1 算法实现已删除，配置里写 `"version": 1` 会报「没有版本 1」；
  `bundle` 协议为 v3（新增 AST/SCIP 信号头行 `- signals:`），旧 `.divergence` 下的判断会因
  `bundle_sha` 变化变为 stale，需要重跑 `scan` / `judge`；`dv diff` 对跨行为版本或
  `impl_sha` 变化/不同 `bundle` 协议的快照直接标不可比。
- **字面量特征**：evidence 里带类型前缀（`num:0.13` / `str:CN`）；模板字符串（含跨行）
  整体跳过；TS 私有成员 `this.#x` 不当注释；`/.../` 正则字面量跳过；数字支持 `0xFF` /
  `1_000` / `1e3`，保留负号（`-0.13` ≠ `0.13`）。
- **诊断**：`fieldset@7` 的 `diagnostics` 有 `literal_features`、
  `literals_missing_files`（`Dataset.lines` 取不到源码的文件，不会静默当成「没字面量」）、
  `literals_truncated_units`（单元超过 400 行被截断的个数）、`ast_gate_dropped`
  （AST 规则门控过滤掉的纯 getter/CLI 样板组数）、`ast_parsed_groups`（成功解析 AST 的候选组数）、
  `producer_consumer_groups`（AST 读写角色分析标记为「写方→读方」反向互补的组数，不硬删，
  在 `overlap@7` 中抑制 `numeric_diff` 加分并软降权 `-0.14`，在 `pr-md` 中自动折叠标注「写→读」）。
  看到前两者非空时先查 `repo`/fixture 是否带源码，再判断算法召回。
- **已知局限**：开启 opt-in `ast_shape@1` 后可捕获函数体足够长（≥ `min_shingles=8` 个归一化
  2-gram）的全改名副本，但极短单行表达式（如 `x*0.13` vs `x*0.15`）仍低于骨架下限；
  `literal_tokens` 是基于行的轻量扫描，不解析跨行字符串拼接/正则边界；
  负号只在表达式开头语境保留（`return -0.13` 保留，`a-7` 不误判为 -7）。
