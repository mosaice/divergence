# 数据与判断协议

所有协议版本与常量单一定义于 [`spec/protocol.json`](https://github.com/mosaice/divergence/blob/main/spec/protocol.json)，编译期直接内嵌至 Rust 二进制。

| 协议 | 当前版本 | 用途 |
|---|---|---|
| `candidates` | `2` | 候选结构（`30-candidates/candidates.jsonl`） |
| `bundle` | `3` | 自包含材料包（`40-bundles/<key>.md`） |
| `judge` | `2` | AI 判断记录（`50-judge/<key>.json`，含 `prompt_sha`） |
| `snapshot` | `3` | 绑定提交的快照元数据与可比性规则 |

## 工作目录布局（`.divergence/`）

```text
.divergence/
├── index.json                       # 快照存档索引（由 dv snapshot 写入）
├── eval/
│   └── labels.jsonl                 # 可选的评估标注文件
├── snapshots/
│   └── <YYYYMMDD>-<sha10>/          # 不可变的已存档快照
└── work/
    ├── meta.json                    # 扫描提交、版本、口径指纹、AST 后端
    ├── REVIEW.md                    # 派生的只读裁定口径（源自 spec/judge-prompt.md）
    ├── 10-index/
    │   ├── index.scip               # 原生二进制 SCIP protobuf 索引
    │   └── meta.json
    ├── 20-layers/
    │   └── <name>@<version>/        # 各层分组与诊断信息
    ├── 30-candidates/
    │   ├── candidates.jsonl         # 合并排序后的候选（key 不随 cid 漂移）
    │   └── candidates.tsv
    ├── 40-bundles/
    │   ├── bundles.json             # key -> bundle_sha 映射
    │   └── <key>.md                 # 自包含材料包（不含 cid）
    └── 50-judge/
        ├── <key>.json               # 绑定 key / bundle_sha / prompt_sha 的 AI 判断
        ├── feedback.jsonl           # 追加式人工结论（按 key 归属）
        ├── judged.jsonl
        ├── review.jsonl
        └── states.json
```

## 材料包协议（v3）

每份材料包 `<key>.md` 严格自包含，且不包含展示号 `cid`：

- 列出成员位置（`file:start-end:name`）以及上下 `±bundle.context` 行的源码片段；
- 按需内联相关类型声明（`bundle.types`）；
- 头部 `- signals:` 行透传确定性信号：`numeric_diff`、`same_base_impl`、`ast_skel_sim`、`producer_consumer`；
- 成员数超过 `bundle.max_members` 时显式列出被省略成员；
- 计算哈希生成 `bundle_sha`。

## 判断协议（v2）

`dv judge` 将编译内嵌的 `spec/judge-prompt.md` 作为 `system` prompt（哈希为 `prompt_sha`），连同材料包正文发给模型；`dv judge` 绝不读取磁盘上的 `.divergence/work/REVIEW.md`。

### 三条仲裁规则（内嵌于 `spec/judge-prompt.md`）

- **R-A（组边界）**：组内存在 ≥2 个成员实现同一规则即可判 `fork`，允许存在无关的多余成员。
- **R-B（`inconsistent` 边界）**：同输入下结果、分支、条件或错误码不同 = `inconsistent`；仅日志/错误文案不同 = `consistent`。
- **R-C（同规则 vs 并行实现）**：按类型/适配器实现的规则逻辑本身相同 = 同规则；规则参数按类型本就不同 = `not_fork`。

### 校验规则

模型回复必须是合法 JSON 对象并满足以下约束（违规触发重试，仍失败则返回退出码 `4`）：

- `verdict` ∈ `fork | shared-shape | unrelated | unsure`
- `consistent` ∈ `yes | no | unknown`
- `confidence` ∈ `high | medium | low`
- `extra_reads` 必须为 `0`
- `evidence` 至少 `2` 条非空字符串
- `verdict=fork` 时 `title` ≤ `25` 字
- `verdict=fork` 且 `consistent=no` 时，`diff_points` 必须非空，每项含 `{when, a: {ref, result}, b: {ref, result}}`
- 任何指向成员文件的 `file:line` 引用必须落在材料包显示窗口（成员本体 ± `bundle.context`）内

## 五态真值表

| 生效 verdict | 生效 consistent | 状态 |
|---|---|---|
| `fork` | `no` | `要处理` |
| `fork` | `yes` | `一致` |
| `fork` | `unknown` / 缺失 | `待复核` |
| `shared-shape` / `unrelated` | 任意 | `非分叉` |
| 无 / `unsure` | 任意 | `未判断` |

人工结论（`feedback.jsonl`）永远优先于 AI 的 verdict 与 consistent。

## 快照协议（v3）

快照记录 `versions`、`algorithms`（名称、版本、修订号/哈希）、`fingerprint`、`commit` 与 `meta.judge`（`prompt_sha`、模型、已判数）。`dv diff` 在协议版本、算法版本/修订号或指纹不同时判定不可比；仅 `prompt_sha` 或模型不同则对 AI 判断发出软警告。
