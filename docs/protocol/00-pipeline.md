# 阶段协议与目录约定

整条流水线是 **7 个阶段**。每个阶段在 `.divergence/` 下读写约定文件；**落盘的文件就是协议**。

执行方式（不是“每阶段独立进程”）：`dv scan` 在**一个进程里顺序**跑第 1～4 步
（适配器 → 候选算法 → merge → 材料包），中间在内存里传值，每步落盘检查点；
`dv judge` / `dv verdict` / `dv snapshot` / `dv diff` / `dv report` 只读落盘文件，
不依赖 scan 进程的内存。

## 阶段

| # | 阶段 | 命令 | 输入 | 输出 |
|---|---|---|---|---|
| 1 | 索引 | `dv scan` | 被测仓库 | `10-index/index.scip`（或多适配器 `<name>/index.scip`）+ `meta.json` |
| 2 | 候选算法 | `dv scan` | 索引 + 参数 | 各算法诊断/附件进 `20-layers/<name>@<版本>/`；内存里的组 |
| 3 | merge | `dv scan` | 各算法的组 | `30-candidates/candidates.jsonl` + `.tsv`；`20-layers/merge-<name>@<版本>/diagnostics.json` |
| 4 | 材料包 | `dv scan` | 候选 + 源码 | `40-bundles/<key>.md` + `bundles.json` |
| 5 | 判断 | `dv judge` / `dv verdict` | 材料包 | `50-judge/<key>.json`、`judged.jsonl`、`review.jsonl`、`states.json`、`feedback.jsonl` |
| 6 | 快照 | `dv snapshot` | 候选 + 判断 + 人工结论 | `snapshots/<YYYYMMDD>-<commit10>/`、`index.json` |
| 7 | 对比 / 报告 | `dv diff` / `dv report` | 快照 | 文本 / Markdown / JSON |

## 目录

```
<repo>/.divergence/
  work/
    10-index/                    index.scip (或 <adapter>/index.scip)  meta.json
    20-layers/<name>@<版本>/      diagnostics.json (+ 可选 artifacts 文本)
    20-layers/merge-<name>@<版本>/ diagnostics.json
    30-candidates/               candidates.jsonl  candidates.tsv
    40-bundles/                  <key>.md …  bundles.json
    50-judge/                    <key>.json …  judged.jsonl  review.jsonl  states.json  feedback.jsonl
    meta.json
  snapshots/
    <YYYYMMDD>-<commit10>/       meta.json  forks.json.gz
  index.json
```

`.divergence/` 是被测仓库的本地工作目录（加进 `.gitignore`）。工作目录可随时重建：
换算法/参数后重跑 `scan`；快照是里面唯一有长期价值的部分。

## `work/meta.json`

记本次扫描的身份与成本，全部字段来自 `settings.resolve` / `pipeline`：

```json
{
 "versions": {"candidates": 2, "bundle": 3, "judge": 2, "snapshot": 3},
 "repo": "...", "commit": "<sha>", "branch": "main",
 "adapter": "scip-typescript", "adapter_version": "…",  // 多适配器时规范排序，如 "scip-python+scip-rust"
 "algorithms": {
   "layers": [{"name": "samename", "version": 1, "params": {"min_files": 2}, "impl_sha": "…"},
              {"name": "fieldset", "version": 7, "params": {"top": 2000, "…": "…"}, "impl_sha": "…"}],
   "merge": {"name": "overlap", "version": 7, "params": {"cross_layer_overlap_min": 0.5,
                                                          "max_members": 30}, "impl_sha": "…"}
 },
 "fingerprint": "61fefb81d13c",
 "bundle": {"context": 15, "member_lines": 120, "max_members": 16, "max_lines": 900,
            "types": true, "limit": 0},
 "index": {"include": ["src/", "scripts/"], "exclude": ["…"], "profile": "auto"},
 "counts": {"candidates": 1, "bundles": 1},
 "timings": {"index_sec": 0.0, "layers_sec": {"samename@1": 0.0, "fieldset@7": 0.0},
             "merge_sec": 0.0, "bundles_sec": 0.0, "total_sec": 0.0},
 "peak_rss_mb": 27.8,
 "finished_at": "…"
}
```

`fingerprint` 由 `settings.resolve` 计算，只含影响结果身份的部分：`versions.candidates`、
算法（layers + merge）的 `name/version/params/impl_sha`、`index.{include,exclude,profile}`、
bundle 的 `context/member_lines/max_members/max_lines/types`。**不含** `adapter.*`、`judge.*`、
`bundle.limit`（运营旋钮）。judge 的冻结 `prompt_sha` 也不进扫描 fingerprint；它记录在
verdict / 快照 `meta.judge` 并绑定 AI 判断 stale 与 `diff` 的 judge 可比性 warning。

## 候选：`candidates.jsonl`（阶段 3 的输出，`VERSIONS["candidates"] == 2`）

一行一个候选，格式由 `algorithms/contract.py` 校验：

```json
{"cid":"c001","key":"933eaa169efe2ff0",
 "layers":["fieldset","samename"],
 "sources":[{"kind":"layer","name":"fieldset","version":7,"score":1.0,
             "evidence":"fields:heightTwips,heightRule"},
            {"kind":"layer","name":"samename","version":1,"score":0.6667,
             "evidence":"name:rowHeightPx;files:3"}],
 "score":1.0,"size":3,
 "evidence":"fieldset:fields:heightTwips,heightRule | samename:name:rowHeightPx;files:3",
 "members":["src/panel.ts:3-7:rowHeightPx","src/rules.ts:3-7:rowHeightPx",
            "src/extra.ts:4-6:rowHeightPx"]}
```

| 字段 | 含义 |
|---|---|
| `cid` | 本次扫描的位置号 `c001` 起（按排序位置）；**每次重扫/换算法可能变**，只用于展示与 `--only` 定位 |
| `key` | 稳定身份：成员「文件:名字」去重排序后的 sha1 前 16 位；行号、顺序不影响。跨期对比、材料包/判断文件命名都用它 |
| `layers` | `sources` 里 `name` 去重后的顺序 |
| `sources` | 贡献这个候选的每个算法：`kind/name/version/score/evidence`（+ 可选 `extra`） |
| `score` | `sources` 里最高分（0~1） |
| `size` | 成员数（= `len(members)`） |
| `evidence` | 各来源证据串，`名字:证据` 用 ` \| ` 连接 |
| `members` | 成员串 `<相对路径>:<起>-<止>:<名字>`，1 基含首尾；排序去重 |
| `extra` | 可选；merge 写的 `{"merged": {层: {...}}, "truncated": bool, "norm_score": float, "omitted": [...]?}` |

`candidates.tsv` 同内容的表格式：`cid / key / layers(含版本) / score / size / evidence / members(;分隔)`。

## merge（阶段 3）语义（`overlap@7`；参数见 `docs/algorithm.md`）

1. 成员按「文件:名字」比对（行号不参与）。
2. 不同来源（name@version 不同）的组用 **Jaccard**（`|交|/|并|`）重叠 ≥
   `cross_layer_overlap_min`（默认 0.5）并按 **cluster 级 complete-link** 合并（任意两来源组都须满足阈值）；同来源不合并。
3. 成员取并集（按「文件:名字」去重，保留先出现的一处行号）；超过 `max_members`（默认 30）
   时按来源分层轮转并严格按 `member_key` 去重，`evidence` 写 `成员并集截断:N->M;省略:…`，被省略成员写入
   `extra.omitted`，`extra.truncated=true`。
4. 排序：evidence tier（含 fieldset 0 > 其它 1）→ 跨文件优先 → `rank_strength`
   （`strength - 0.005*(size-2) + 0.03*(fieldset∩samename)`）→ `has_literals` → `literal_diff`
   → 来源内归一化分 → 成员数升序 → 成员串；按稳定 `key` 去重（保留最靠前一条，
   `diagnostics.duplicate_keys_dropped` 记丢弃数）；依次编号 `cid`。

## 判断落盘（阶段 5）

```
50-judge/<key>.json      单次判断原文 + key + cid + bundle_sha + model + prompt_sha + versions + judged_at
50-judge/judged.jsonl    汇总（cid,key,state,verdict,consistent,severity,confidence,title）
50-judge/review.jsonl    状态为 要处理/待复核 的组
50-judge/states.json     {"counts": {...}, "by_cid": {cid: state}, "by_key": {key: state}}
50-judge/feedback.jsonl  人工结论（追加式；只按 key 取最新）
```

`judge` 跳过「`50-judge/<key>.json` 存在且 `key`、`bundle_sha`、`prompt_sha`、`versions.judge`
都等于当前值」的候选；材料包或 prompt 变化自动重判；`--force` 全部重判。未重判时，
汇总/快照里该判断记 `stale: true`、`ai` 记空（不参与状态）。

**没有材料包的候选**（`scan` 时 `bundle.limit` 限制了）不参与判断：批量时跳过并在进度里报
「跳过 N 个没有材料包的候选」，`--dry-run` 报「无材料包 N 组」；`--only` 指向这类候选会报
用法错（退出码 2，提示重跑 `dv scan`）。

## 退出码

| 码 | 含义 |
|---|---|
| 0 | 正常（无「要处理」） |
| 1 | 有「要处理」（`judge` / `report` / `diff`） |
| 2 | 用法/配置错误，或两期口径不可比 |
| 3 | 缺工具 / 环境不满足（`doctor` 不过、适配器不可用） |
| 4 | 判断调用或格式失败 |

所有常量定义在 `protocol.py`（`EXIT_*` / `VERSIONS` / 五态 / 判断枚举）。

## 幂等与边界

- 同输入同输出：候选、材料包、状态都是确定的（算法纯函数、排序稳定、`key` 稳定）；
  模型判断是唯一的非确定性受限槽位（只读封闭材料包，由 `bundle_sha` 绑定，重判显式触发），外壳协议不随模型变化而改变。
- `dv scan` 每次重建索引并覆盖 `10-index/`；`--skip-index` 复用已有索引（调试用）。
- `dv snapshot` 要求当前 HEAD 等于工作目录 `meta.json` 记录的提交；不一致拒绝
  （`--force` 才写，并在 meta 标 `forced: true`）。
- 同一提交重复存档覆盖同名快照；快照列表按**存档顺序**追加。
- `dv scan` 在重跑时会清掉 `20-layers/` 下本次未选中的旧算法目录；每个算法目录重写前先清空
  （旧 artifacts 不残留）。
