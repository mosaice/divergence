# 快照与两期对比

## 快照：`snapshots/<YYYYMMDD>-<commit10>/`

```
meta.json       这期的身份（versions / algorithms / fingerprint）与计数
forks.json.gz   这期所有候选条目（含 AI 判断与人工结论）
```

命名取被测提交的日期 + sha 前 10 位；同一提交再存一次覆盖同名快照；`index.json`
按**存档顺序**记录快照（不按名字排序）。

存档前提：当前 HEAD == 工作目录 `meta.json` 里 `commit`；不一致拒绝（退出码 2），
`--force` 才写并把 `forced` 标成 `true`。

### `meta.json`

```json
{
 "versions": {"candidates": 2, "bundle": 3, "judge": 2, "snapshot": 3},
 "name": "20261220-933eaa169e",
 "commit": "<sha>", "commit_short": "933eaa169e",
 "branch": "main", "commit_date": "…", "commit_subject": "…",
 "scanned_commit": "<sha>", "forced": false,
 "adapter": "scip-typescript", "adapter_version": "…",  // 多适配器时规范排序，如 "scip-python+scip-rust"
 "algorithms": {
   "layers": [{"name": "samename", "version": 1, "params": {"min_files": 2}, "impl_sha": "…"},
              {"name": "fieldset", "version": 7, "params": {"top": 2000, "…": "…"}, "impl_sha": "…"}],
   "merge": {"name": "overlap", "version": 7,
             "params": {"cross_layer_overlap_min": 0.5, "max_members": 30}, "impl_sha": "…"}
 },
 "fingerprint": "61fefb81d13c",
 "bundle": {"context": 15, "member_lines": 120, "max_members": 16, "max_lines": 900,
            "types": true, "limit": 0},
 "index": {"include": ["src/"], "exclude": ["…"], "profile": "auto"},
 "counts": {"要处理": 1, "未判断": 2}, "total": 3, "stale": 0,
 "created_at": "…",
 "judge": {"prompt_sha": "…", "models": ["…"], "prompt_shas": ["…"], "judged": 1}
}
```

`fingerprint` 来自 `settings.resolve`（与 `work/meta.json` 同值）：候选协议版本、算法
（name/version/params/impl_sha，含 merge）、源码口径、bundle 影响内容的参数。
运营旋钮（adapter/judge/bundle.limit）不进。`judge` 是审计块（当前冻结 prompt_sha、
本期新鲜 AI 判断用过的 model/prompt_shas、judged 数）：**不进 fingerprint**（换 prompt/模型不影响
候选可比性），但 `diff.comparability` 会对两期 `judge.prompt_sha` 或 `models` 不同给出 warning：
候选仍可比，AI 判定来自不同 prompt/模型不可直接对比；旧 prompt 的判断在生成快照时已按
`prompt_sha` 判 stale。

### `forks.json.gz` 条目

```json
{
 "key": "933eaa169efe2ff0",
 "cid": "c001",
 "layers": ["fieldset", "samename"],
 "sources": [{"kind": "layer", "name": "fieldset", "version": 7,
              "score": 1.0, "evidence": "fields:heightTwips,heightRule"},
             {"kind": "layer", "name": "samename", "version": 1,
              "score": 0.6667, "evidence": "name:rowHeightPx;files:3"}],
 "score": 1.0, "evidence": "…",
 "members": ["src/rules.ts:3-7:rowHeightPx", "src/panel.ts:3-7:rowHeightPx"],
 "state": "要处理",
 "stale": false,
 "ai": {"verdict": "fork", "consistent": "no", "severity": "high", "title": "…",
        "impact": "…", "fact": "…", "diff_points": [...], "divergence": "…",
        "evidence": ["…", "…"], "confidence": "high", "canonical": "…",
        "model": "…", "prompt_sha": "…", "judged_at": "…"},
 "human": {"verdict": "fork", "consistent": "no", "severity": "high", "note": "…", "at": "…"}
}
```

- `state`：由 `state_of(ai, human)` 算出的五态（见 `30-judge.md`）；快照是事实，报告是渲染。
- `ai` / `human` 为空对象表示没有。
- `stale`：存在 `50-judge/<key>.json` 但 `key`/`bundle_sha`/`prompt_sha` 与当前不符
  （材料包变过、prompt 改过、未重判）时为 `true`，此时 `ai` 记空（旧判断不参与状态）。
  `meta.json` 的 `stale` 是计数。
- `ai` 保留 `model` / `prompt_sha` / `judged_at` 审计字段（不再被剔除），便于追踪判定来源；
  它们不参与 `state_of`。
- `human` 只按稳定 `key` 归属；`ai` 按 key + `bundle_sha` 绑定。
- `extra`：候选若带 `extra` 也保留。
- 没有「质量指标」字段：本工具只记录分叉。

## 稳定身份（`key`）

`key = sha1(sorted({"<文件>:<名字>" for 成员}))[:16]`

- 行号、成员顺序、层/算法、分数都不参与。
- 成员增加/减少会变 key → 两期配对时靠**重叠率**认出它是同一组的「成员变化」。
- 材料包/判断文件都按 `key` 命名；跨期对比不看 `cid`（每次扫描重排）。

## 两期对比：`dv diff <A> <B>`

快照参数可以是完整名或提交前缀（`dv diff 933eaa169e` 也行）。**A 是旧、B 是新**。

### 配对

1. `key` 相同 → 同一组（`unchanged` 或 `transitioned`，取决于 `state` 是否变化）。
2. 剩下没配上的：成员「文件:名字」集合重叠率 ≥ `match_overlap_min`（默认 0.5，`diff.PARAMS`）
   → 配成 `changed`（成员变化），按重叠率降序贪心配对，记 `overlap`。
   可用 `--match-overlap-min` 覆盖；**用了哪个值记进输出**。
3. 还没配上的：只在 B → `new`；只在 A → `vanished`。

### 可比性（`diff.comparability`）

| 不同项 | 结果 |
|---|---|
| 快照缺少 `versions`（格式不兼容） | 不可比（列原因） |
| `versions.candidates` 或 `versions.snapshot` | 不可比（列原因） |
| `adapter` | 不可比（列原因） |
| `fingerprint` | 不可比（列原因：算法版本/参数/实现、源码口径或 bundle 参数变过） |
| 算法组合不同 / 某算法版本不同 | 不可比（列具体算法：`fieldset 1 → 2`） |
| 同版本但 `impl_sha` 不同 | 不可比（明确写「同版本实现已变（忘了升 VERSION？）」） |
| 同版本同实现但 `params` 不同 | 不可比（列出参数差异：`top: 2000 → 10`） |
| `adapter_version` 不同 | 可比，只提示 |
| `judge.prompt_sha` / `judge.models` 不同 | 候选可比，只提示（AI 判定 prompt/模型不同，不可直接比较） |

不可比时 `dv diff` 仍输出差异，但**退出码 2**。

### 输出（`--format json`）

```json
{"a": "20261220-aaaa", "b": "20261220-bbbb", "comparable": true, "warnings": [],
 "match_overlap_min": 0.5,
 "diff": {
   "match_overlap_min": 0.5,
   "counts_a": {"要处理": 1}, "counts_b": {"要处理": 2, "一致": 1},
   "unchanged":   [{"key": "...", "state": "一致", "title": "...", "members": [...]}],
   "transitioned":[{"key": "...", "from_state": "待复核", "state": "要处理", ...}],
   "changed":     [{"key": "...", "from_state": "一致", "state": "一致", "overlap": 0.67, ...}],
   "new":         [{"key": "...", "state": "要处理", ...}],
   "vanished":    [{"key": "...", "state": "一致", ...}],
   "transitions": {"一致→要处理": 1}
 }}
```

`text` / `md` 是同一结果的两种渲染。退出码：`1` 当 `new` / `changed` / `transitioned`
里出现「要处理」；否则 `0`（不可比为 `2`，并打印不可比原因）。

## 对比语义上的取舍

- 「消失」不等于修好：可能是删了代码、改了名、也可能只是扫描口径变了（后者会被
  comparability 拦住）。报告只陈述事实，不替你下结论。
- 「成员变化」只说明这组还是同一组（重叠 ≥ 阈值），不是新增分叉；严重程度以 B 期为准。
- 「状态变化」只看五态；AI 结论内容变了但状态没变（如 `impact` 措辞）不算。
- 算法版本/参数/实现变了 → 不对比、报不可比；换版本后的「趋势」请先用新版本重扫历史提交。
