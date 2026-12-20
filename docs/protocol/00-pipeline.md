# 阶段协议与目录约定

整条流水线是 **7 个阶段**。每个阶段在 `.divergence/` 下读写约定文件；
**落盘的那些文件就是协议**——任何人可以用任何语言重写某个阶段，只要读写同一批文件。

执行方式（别和“每阶段独立进程”搞混）：`dv scan` 在**一个进程里顺序**跑第 1～4 步
（适配器 → 层 → merge → bundle），中间在内存里传值，每步都落盘检查点；
`dv judge` / `dv verdict` / `dv snapshot` / `dv diff` / `dv report` 只读落盘文件，
不依赖 scan 进程的内存。

## 阶段

| # | 阶段 | 命令 | 输入 | 输出 |
|---|---|---|---|---|
| 1 | 索引 | `dv scan` | 被测仓库 | `10-index/scip.json` + `meta.json` |
| 2 | 候选层 | `dv scan` | 索引 | 内存里的组（各层中间文件进 `20-layers/<层>/`） |
| 3 | 合并排序 | `dv scan` | 各层组 | `30-candidates/candidates.jsonl` + `.tsv` |
| 4 | 材料包 | `dv scan` | 候选 + 源码 | `40-bundles/<cid>.md` + `bundles.json` |
| 5 | 判断 | `dv judge` / `dv verdict` | 材料包 | `50-judge/<cid>.json`、`judged.jsonl`、`review.jsonl`、`states.json`、`feedback.jsonl` |
| 6 | 快照 | `dv snapshot` | 候选 + 判断 + 人工结论 | `snapshots/<YYYYMMDD>-<commit10>/`、`index.json` |
| 7 | 对比 / 报告 | `dv diff` / `dv report` | 快照 | 终端文本 / Markdown / JSON |

`dv scan` 一次跑完 1～4；后面各阶段只读前一步落盘的文件，可单独重跑。

`work/meta.json` 记本次扫描的提交、适配器/版本、层、口径指纹、计数，以及
`timings`（`index_sec` / `layers_sec`（{层名: 秒}）/ `merge_sec` / `bundles_sec` /
`total_sec`）与 `peak_rss_mb`；`dv scan --json` 原样输出这些字段（先量再优化）。

## 目录

```
<repo>/.divergence/
  work/
    10-index/     scip.json  meta.json
    20-layers/    <层名>/…
    30-candidates/candidates.jsonl  candidates.tsv
    40-bundles/   c001.md …  bundles.json
    50-judge/     c001.json …  judged.jsonl  review.jsonl  states.json  feedback.jsonl
    meta.json
  snapshots/
    <YYYYMMDD>-<commit10>/  meta.json  forks.json.gz
  index.json
```

`.divergence/` 是被测仓库的本地工作目录，应加进 `.gitignore`；它不进版本库，快照是它里面
唯一有长期价值的部分（可选把 `snapshots/` 归档到别处）。

## 文件格式约定

- `*.jsonl`：一行一个 JSON 对象，UTF-8，`sort_keys` 输出，**稳定排序**（同输入同输出）。
- `*.json`：UTF-8，缩进 1，`sort_keys`。
- 所有路径都是**被测仓库内相对路径**（正斜杠）；工作目录、临时目录的绝对路径不写进
  候选、材料包、快照。
- 报告/JSON 输出不写本机绝对路径（快照 meta 里的 `repo` 只有工作目录 `meta.json` 会写，
  不进报告）。

## 候选：`candidates.jsonl`（阶段 3 的输出）

```json
{"cid":"c001","key":"933eaa169efe2ff0","layers":["samename","fieldset"],
 "score":1.0,"size":3,"evidence":"fieldset:fields:heightTwips,heightRule | samename:name:rowHeightPx;files:3",
 "members":["src/panel.ts:3-7:rowHeightPx","src/rules.ts:3-7:rowHeightPx","src/extra.ts:4-6:rowHeightPx"]}
```

| 字段 | 含义 |
|---|---|
| `cid` | 本次扫描内的候选号 `c001` 起，按排序位置分配；**每次重扫可能变**，只用于本次工作目录内的文件名 |
| `key` | 稳定身份：成员「文件:名字」去重排序后的 sha1 前 16 位；行号、顺序不影响。跨期对比靠它 |
| `layers` | 命中层（按层顺序） |
| `score` | 继承整批的最高分（0~1） |
| `size` | 成员数 |
| `evidence` | 各层证据串，`层:证据` 用 ` \| ` 连接 |
| `members` | 成员串 `<相对路径>:<起>-<止>:<名字>`，1 基含首尾；排序去重 |

`candidates.tsv` 是同一内容的表格式（给人看、给表格工具用）：`cid / layers / score /
size / evidence / members(;分隔)`。

## 合并去重排序（阶段 3）规则

1. 成员按「文件:名字」比对（行号不参与）。
2. 不同层的组重叠 ≥50%（`|交| / min(|A|,|B|)`）视为同一批，并成一组（可传递）。
3. 组的成员 = 并集（按「文件:名字」去重，保留先出现的一处行号）；超过 30 个按
   「出现在几层」降序截断，并在 evidence 注明 `成员并集截断:N->30`。
4. 排序：命中层数降序 → 最高分降序 → 成员数降序 → 成员串。

## 判断落盘（阶段 5）

```
50-judge/<cid>.json      单次判断原文 + bundle_sha + model + judged_at
50-judge/judged.jsonl    汇总（cid,key,state,verdict,consistent,severity,confidence,title）
50-judge/review.jsonl    状态为 要处理/待复核 的组
50-judge/states.json     {"counts": {...}, "by_cid": {cid: state}, "by_key": {key: state}}
50-judge/feedback.jsonl  人工结论（追加式；同 key 取最新）
```

`judge` 会跳过「已有 `<cid>.json` 且 `bundle_sha` 等于当前材料包 hash」的候选；材料包变了
（源码、配置变化）自动重判；`--force` 全部重判。

判断通过 `bundle_sha` 绑定材料包：若材料包已变而没重判，这份判断在新汇总/快照里记
`stale: true`、`ai` 记空（不参与状态推导），不会拿旧结论套新代码。

## 退出码

| 码 | 含义 |
|---|---|
| 0 | 正常（无「要处理」） |
| 1 | 有「要处理」（`judge` / `report` / `diff`） |
| 2 | 用法/配置错误，或两期口径不可比 |
| 3 | 缺工具 / 环境不满足（`doctor` 不过、适配器不可用） |
| 4 | 判断调用或格式失败 |

## 幂等与边界

- 同输入同输出：候选、材料包、状态都是确定的；模型判断是唯一非确定部分（由 `bundle_sha`
  绑定，重判显式触发）。
- `dv scan` 每次重建索引并覆盖 `10-index/`；`--skip-index` 复用已有索引（调试用）。
- `dv snapshot` 要求当前 HEAD 等于工作目录 `meta.json` 里记录的提交；不一致拒绝存档
  （`--force` 才写，并在 meta 标 `forced: true`）。
- 同一提交重复存档覆盖同名快照；快照列表按**存档顺序**追加。
