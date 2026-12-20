# 快照与两期对比

## 快照：`snapshots/<YYYYMMDD>-<commit10>/`

```
meta.json       这期的口径与计数
forks.json.gz   这期所有候选条目（含 AI 判断与人工结论）
```

命名取被测提交的日期 + sha 前 10 位；同一提交再存一次覆盖同名快照；`index.json`
按**存档顺序**记录快照（不按名字排序）。

存档前提：当前 HEAD == 工作目录 `meta.json` 里 `commit`；不一致拒绝（退出码 2），
`--force` 才写并把 `forced` 标成 `true`。

### `meta.json`

```json
{
 "schema_version": 1,
 "name": "20261219-933eaa169e",
 "commit": "<sha>", "commit_short": "933eaa169e",
 "branch": "main", "commit_date": "2026-12-19T00:00:00Z", "commit_subject": "…",
 "scanned_commit": "<sha>", "forced": false,
 "adapter": "scip-typescript", "adapter_version": "scip-typescript=0.6.2; scip=v0.10.0",
 "layers": ["samename", "fieldset"],
 "fingerprint": "a3f2ad99c376",
 "counts": {"要处理": 1, "一致": 2, "未判断": 5},
 "total": 8, "stale": 0,
 "created_at": "…"
}
```

`fingerprint` 是口径指纹 = sha1(`layers` + `index` 源码口径 + `fieldset` 参数 + `bundle`
参数) 前 12 位。换层、换 include/exclude、调稀有度参数都会变。

### `forks.json.gz` 条目

```json
{
 "key": "933eaa169efe2ff0",
 "cid": "c001",
 "layers": ["samename", "fieldset"],
 "score": 1.0,
 "evidence": "…",
 "members": ["src/rules.ts:3-7:rowHeightPx", "src/panel.ts:3-7:rowHeightPx"],
 "state": "要处理",
 "stale": false,
 "ai": {"verdict": "fork", "consistent": "no", "severity": "high", "title": "…",
        "impact": "…", "fact": "…", "diff_points": [...], "divergence": "…",
        "evidence": ["…", "…"], "confidence": "high", "canonical": "…"},
 "human": {"verdict": "fork", "consistent": "no", "severity": "high", "note": "…", "at": "…"}
}
```

- `state`：由 `state_of(ai, human)` 算出的五态（见 `30-judge.md`）；快照是事实，
  报告是渲染。
- `ai` / `human` 为空对象表示没有。
- `stale`：存在 `judge/<cid>.json` 但 `bundle_sha` 与当前材料包不符（材料包变过、未重判）时为
  `true`，此时 `ai` 记空（旧判断不参与状态）。`meta.json` 的 `stale` 是这类条目的计数。
- `human` 只按稳定 `key` 归属（`cid` 不参与）；`ai` 绑定 `bundle_sha`。
- 没有「质量指标」字段：本工具只记录分叉。旧版（guard-platform）里挂在同一快照上的
  lint/重复/依赖/类型覆盖率条目已刻意移除。

## 稳定身份（`key`）

`key = sha1(sorted({"<文件>:<名字>" for 成员}))[:16]`

- 行号、成员顺序、层、分数都不参与。
- 成员增加/减少会变 key → 两期配对时靠**重叠率**认出它是同一组的「成员变化」。
- 跨期对比不看 `cid`（每次扫描重排）。

## 两期对比：`dv diff <A> <B>`

快照参数可以是完整名或提交前缀（`dv diff 933eaa169e` 也行）。**A 是旧、B 是新**。

### 配对

1. `key` 相同 → 同一组（`unchanged` 或 `transitioned`，取决于 `state` 是否变化）。
2. 剩下没配上的：成员「文件:名字」集合重叠率 ≥50% → 配成 `changed`（成员变化），
   按重叠率降序贪心配对，记 `overlap`。
3. 还没配上的：只在 B → `new`；只在 A → `vanished`。

### 可比性

`comparability(meta_a, meta_b)` → `(comparable, notes)`：

| 不同项 | 结果 |
|---|---|
| `schema_version` | 不可比，列原因 |
| `adapter` | 不可比，列原因 |
| `fingerprint`（层 / 源码口径 / 层参数 / 材料包参数） | 不可比，列原因 |
| `adapter_version` | 可比，只提示（分叉身份与工具版本无关） |

不可比时 `dv diff` 仍输出差异，但**退出码 2**（CI 不应把口径不同的两期当趋势）。

### 输出（`--format json`）

```json
{"a": "20261219-aaaa", "b": "20261219-bbbb", "comparable": true, "warnings": [],
 "diff": {
   "counts_a": {"要处理": 1}, "counts_b": {"要处理": 2, "一致": 1},
   "unchanged":   [{"key": "...", "state": "一致", "title": "...", "members": [...]}],
   "transitioned":[{"key": "...", "from_state": "待复核", "state": "要处理", ...}],
   "changed":     [{"key": "...", "from_state": "一致", "state": "一致", "overlap": 0.67, ...}],
   "new":         [{"key": "...", "state": "要处理", ...}],
   "vanished":    [{"key": "...", "state": "一致", ...}],
   "transitions": {"一致→要处理": 1}
 }}
```

`text` / `md` 是同一结果的两种渲染。退出码：`1` 当 `new` 或 `changed` 里出现
「要处理」；否则 `0`（不可比为 `2`）。

## 对比语义上的取舍

- 「消失」不等于修好：可能是删了代码、改了名、也可能只是扫描口径变了（后者会被
  comparable 拦住）。报告只陈述事实，不替你下结论。
- 「成员变化」只说明这组还是同一组（重叠 ≥50%），不是新增分叉；严重程度以 B 期为准。
- 「状态变化」只看五态；AI 结论内容变了但状态没变（如 `impact` 措辞）不算。
