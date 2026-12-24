# 复核账本与快照对比

`divergence` 把一次性的 review 意见沉淀为可追溯、绑定提交的长期账本。

## 五态模型

候选状态由脚本 `state_of(ai, human)` 确定性算出，模型本身不直接给出状态。

| 情形 | 状态 | 含义 |
|---|---|---|
| `verdict=fork` 且 `consistent=no` | `要处理` | 同一规则且行为不一致 |
| `verdict=fork` 且 `consistent=yes` | `一致` | 重复实现但目前结果一致 |
| `verdict=fork` 且 `consistent=unknown` / 缺失 | `待复核` | 确认/怀疑分叉，待核实一致性 |
| `verdict=shared-shape` 或 `unrelated` | `非分叉` | 不是同一条规则（误报或并行实现） |
| 无结论，或仅 `unsure` | `未判断` | 尚未评审 |

**人工永远优先**：人一旦给了 `verdict`，一致性也只听人的（人只标 `fork` 没给 `consistent` 时状态为 `待复核`，不会回退到 AI 的 `consistent`）。

## 稳定 `key` 与展示号 `cid`

- **`cid`**（`c001`、`c002`…）只是本次扫描的位置号，重扫可能漂移。
- **`key`**（成员 `file:name` 集合排序后的 SHA-1 前 16 位十六进制）是候选的稳定身份。

材料包（`40-bundles/<key>.md`）、AI 判断（`50-judge/<key>.json`）和人工结论都按 `key` 归属。

## 录入人工结论

`feedback.jsonl` 采用追加写入，同一 `key` 取最后一条生效：

```sh
dv verdict 66e3d6b2744b15fd \
  --verdict fork \
  --consistent no \
  --severity high \
  --note "US tax rate 0.08 vs 0.13"

# 撤销结论
dv verdict 66e3d6b2744b15fd --clear
```

## `stale` 过期机制

每份 AI 判断都绑定 `key`、`bundle_sha` 与 `prompt_sha`。若任意一项与当前扫描不一致：

- 该判断标记为 `stale: true` 并置空 `ai`；
- 状态退回人工结论或 `未判断`；
- 重跑 `dv judge` 只会重判过期或缺失的候选。

人工结论按稳定 `key` 归属，不会因重扫或 prompt 更新而失效。

## 快照与两期对比

把当前工作状态冻结到 `.divergence/snapshots/<YYYYMMDD>-<sha10>/`：

```console
$ dv snapshot
已存档快照 20261224-a1b2c3d4e5（候选 1，stale 0，forced=false）
```

如果扫描时的提交与当前 `HEAD` 不一致，`dv snapshot` 会拒绝写入（除非显式传 `--force`）。

用**实际快照名或提交前缀**对比任意两期快照：

```sh
dv diff 20261224-a1b2c3d4e5 20261224-0f9e8d7c6b --format md
```

对比前，`dv diff` 会先检查可比性：

- 协议版本（`candidates`、`bundle`、`judge`、`snapshot`）
- 算法名称、版本与语义实现修订号
- 配置指纹（`index.*`、`layers`、`merge`、`bundle.*`）

不可比时会直接报告具体差异，拒绝硬比；仅 `prompt_sha` 或模型变化时对 AI 判断给出软警告，候选本身仍可比。
