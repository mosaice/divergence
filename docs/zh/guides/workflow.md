# 复核账本与快照对比

`divergence` 把一次性的 review 结论沉淀下来，绑定到具体提交，方便团队持续追踪。

## 五种状态

每条候选的状态由固定规则自动算出，AI 模型不直接决定状态：

| 情形 | 状态 | 含义 |
|---|---|---|
| `verdict=fork` 且 `consistent=no` | `要处理` | 同一规则且行为不一致 |
| `verdict=fork` 且 `consistent=yes` | `一致` | 重复实现但目前结果一致 |
| `verdict=fork` 且 `consistent=unknown` / 缺失 | `待复核` | 确认或怀疑是重复规则，还需核实是否一致 |
| `verdict=shared-shape` 或 `unrelated` | `非分叉` | 不是同一条规则（误报或各自独立的实现） |
| 无结论，或仅 `unsure` | `未判断` | 尚未评审 |

**人工永远优先**：人一旦给了 `verdict`，一致性也只听人的（比如人只标了 `fork`、没填 `consistent`，状态就是 `待复核`，不会退回采用 AI 的 `consistent`）。

## 稳定 `key` 与展示号 `cid`

- **`cid`**（`c001`、`c002`…）只是这次扫描的排序编号，下次重扫可能会变。
- **`key`**（成员 `file:name` 集合排序后的 SHA-1 前 16 位十六进制）是候选的固定身份。

审阅文档（`40-bundles/<key>.md`）、AI 判断（`50-judge/<key>.json`）和人工结论都按 `key` 关联。

## 录入人工结论

`feedback.jsonl` 采用追加写入，同一个 `key` 以最后一条为准：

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

每份 AI 判断都记下了 `key`、`bundle_sha` 和 `prompt_sha`。只要代码内容或评审提示词变了导致校验值对不上：

- 这条 AI 判断会自动标成 `stale: true` 并忽略；
- 状态退回人工结论或 `未判断`；
- 重跑 `dv judge` 时，只会重新判断过期或缺失的候选。

人工结论按稳定 `key` 关联，不会因为重扫或提示词更新而失效。

## 快照与两期对比

把当前工作状态存档到 `.divergence/snapshots/<YYYYMMDD>-<sha10>/`：

```console
$ dv snapshot
已存档快照 20261224-a1b2c3d4e5（候选 1，stale 0，forced=false）
```

如果扫描时的提交和当前 `HEAD` 不一致，`dv snapshot` 会拒绝写入（除非显式传 `--force`）。

用**实际快照名或提交前缀**对比任意两期快照：

```sh
dv diff 20261224-a1b2c3d4e5 20261224-0f9e8d7c6b --format md
```

对比前，`dv diff` 会先核对两期快照能不能直接比：

- 数据格式版本（`candidates`、`bundle`、`judge`、`snapshot`）
- 算法名称、版本与实现修订
- 扫描配置（`index.*`、`layers`、`merge`、`bundle.*`）是否一致

口径对不上时会直接列出具体差异，拒绝硬比；如果只是 `prompt_sha` 或模型换了，只会对 AI 判断给个提醒，候选清单本身依然可以对比。
