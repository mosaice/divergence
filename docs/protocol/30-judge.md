# 判断协议（judge）

一句话：**模型只给判断，状态由脚本算；格式不合规按重试次数重问，人永远能覆盖 AI。**

## 调用方式

- `dv judge` 对每个待判候选发一次请求：
  - `system`：`src/divergence/judge/prompt.md` 全文（判断口径）；
  - `user`：`候选号：<cid>（key=<key>）\n\n<材料包全文>`。
- `POST {judge.endpoint}/chat/completions`（OpenAI 兼容），`temperature: 0`；
  回复里取一个 JSON 对象（允许包在 ```` ```json ```` 代码块里）。
- 不合规或调用失败 → 把问题附在 user 后重问，最多重试 `judge.retries` 次（默认 1）；
  仍失败记失败（`judge` 退出码 4）。
- 已有 `50-judge/<key>.json` 且 `key`、`bundle_sha`、`prompt_sha`、`versions.judge` 都等于当前值 → 跳过；`--force` 重判。
- 支持 PR/本地小范围过滤：`dv judge --changed <git-ref>`（按 `git diff -U0` 改动行区间与候选成员区间求交）或 `--files a,b`；人工在 `feedback.jsonl` 已标 `非分叉` 的候选在非 `--force` 时自动跳过。
- `feedback.jsonl` 默认位于工作目录 `50-judge/` 下；可通过配置 `ledger.feedback_path`（仓库内相对路径）或 `--feedback <path>` 指向受 git 跟踪的文件。`dv verdict <16-hex-key>` 在尚无 `candidates.jsonl` 时也可直接记录人工结论。
- **没有材料包的候选**（`scan` 的 `bundle.limit` 限制，`bundles.json` 里没有这个 key）不进
  待判：批量时跳过并报数；`--only` 指向它会报用法错（退出码 2）。
- 落盘：`50-judge/<key>.json`，在模型回复基础上加：
  `key`、`cid`（展示用）、`bundle_sha`（当前 `bundles.json[key]`）、`model`、
  `prompt_sha`（冻结 `prompt.md` 的 sha1 40 hex）、
  `versions: {"judge": VERSIONS["judge"]}`（v2）、`judged_at`。**按稳定 `key` 命名，不按 `cid`。**

配置（全部是运营旋钮，不进口径指纹）：`judge.endpoint`（或 `--endpoint`）、
`judge.model`（或 `--model`）、`judge.api_key_env`（默认 `OPENAI_API_KEY`；密钥只从环境变量读）、
`judge.parallel`、`judge.timeout_sec`、`judge.retries`。

**运维：大材料包超时**：`timeout_sec` 默认 120s。真实运行中 refine 的 ~40KB 大材料包
按默认 120s 会请求超时，改为 **600s** 后成功。建议对大仓/大 bundle 设 `judge.timeout_sec: 600`
（或 300–600），并发按端点能力设 `judge.parallel`；后续可考虑按 bundle 字节数自适应超时
（当前未实现，先以配置建议记录）。
证据校验窗口的 `context` 来自生效的 `bundle` 参数（与生成材料包时同一个值）。

> 模型只读材料包：`extra_reads` 必须为 `0`。材料包里没有的事实不要猜。

## 冻结 prompt 与 R-A/R-B/R-C

`src/divergence/judge/prompt.md` 全文是 system prompt；其 sha1 记作 `prompt_sha`。
prompt 已冻结，改动必须同步 `VERSIONS["judge"]` / `VERSIONS["snapshot"]` 与文档，并让旧判断失效：
- prompt 内含与 eval 同口径的三条仲裁规则：
  - **R-A 组边界**：≥2 成员实现同规则即可对子集判 fork；无关多出的成员是组污染 mixed；
  - **R-B inconsistent 边界**：同输入结果/分支/条件/错误码不同 = inconsistent；仅错误文案/日志不同 = consistent；
  - **R-C 同规则 vs 并行实现**：per-type/per-provider 同类实现规则相同 = 同规则；按类型本就不同 = not_fork。

## 输出字段与口径

| 字段 | 取值 | 何时必填 | 口径 |
|---|---|---|---|
| `verdict` | `fork` / `shared-shape` / `unrelated` / `unsure` | 总是 | 同一规则各写一份 = `fork`；只是搬运/比较/序列化同一批字段 = `shared-shape`；不同东西 = `unrelated`；看不出来 = `unsure` |
| `consistent` | `yes` / `no` / `unknown` | 总是（缺省当 `unknown`） | 同一种输入下各处结果是否一致。`no` 必须给 `diff_points` |
| `confidence` | `high` / `medium` / `low` | 总是 | 模型自评把握 |
| `fact` | 非空字符串 | 总是 | 这组在算什么；非分叉写为什么不算同一规则 |
| `title` | ≤ `MAX_TITLE`（25）字 | `fork` | 给人当标题看 |
| `impact` | 非空字符串 | `fork` | 一句话：什么情况会不同、可能什么后果 |
| `severity` | `high` / `medium` / `low` | `fork` | `high`=用户可见结果会不同；`medium`=内部状态/边界不同；`low`=只是重复、目前一致 |
| `diff_points` | 数组 | `fork` 且 `consistent=no` | 每项 `{when, a:{ref,result}, b:{ref,result}}`：同一个输入下两边各算出什么 |
| `divergence` | 非空字符串 | `fork` 且 `consistent=no` | 哪两处、什么输入下结果不同，带 `文件:行` |
| `evidence` | 字符串数组，≥ `MIN_EVIDENCE`（2）项 | 总是 | 每项 `"文件:行 说明"` |
| `canonical` | `文件:行` | 可空 | 建议作正本的成员 |
| `extra_reads` | 固定 `0` | 总是 | 不允许再读文件 |

硬规则：`consistent=no` 只能基于**同一种输入**下结果不同（入参类型不同导致走不同分支
不算）；算不出具体值就写"抛错"/"返回 undefined"，不写推测。

## 校验（`divergence.judge.validate`）

不合规抛 `Invalid`，把**全部问题**一次列出（用于重问）：

- 枚举取值不在上表；`verdict` / `consistent` / `confidence` 等非法；
- `fact` / `title` / `impact` / `divergence` 缺失或空；`title` 超 `MAX_TITLE`；
- `evidence` 少于 `MIN_EVIDENCE` 项，或某项为空；
- 文本里出现的 `文件:行` 落在成员文件上、但**不在材料包显示窗口**
  （成员本体 ± `bundle.context`）内 → 这条证据无效；
  注：只校验落在成员文件上的引用，其它路径不校验；
- `fork` 且 `consistent=no` 时 `diff_points` 为空或缺少 `when` / `a.ref` / `a.result` /
  `b.ref` / `b.result`；
- `extra_reads != 0`。

校验只看格式与引用位置，**不判断内容对不对**。

## 状态（不由模型给）

`state_of(ai, human)` → 五态之一：

| 情形 | 状态 |
|---|---|
| 人工（或 AI）`verdict=fork` 且 `consistent=no` | **要处理** |
| 人工（或 AI）`verdict=fork` 且 `consistent=yes` | **一致** |
| `verdict=fork`，`consistent=unknown`/缺失 | **待复核** |
| 人工或 AI 判 `shared-shape` / `unrelated` | **非分叉** |
| 没判断过，或只有 `unsure` | **未判断** |

**人工优先，并且只听人的：** 人一旦给了 `verdict`，一致性也取人的 `consistent`
（人只确认是 `fork`、没确认一致性 → 待复核，不回退到 AI 的 `consistent`）。
人工判成别的，说明 AI 判错；快照里 `ai` 与 `human` 都保留。

## 判断与材料包 / prompt 的绑定（stale）

`50-judge/<key>.json` 带 `key`、`bundle_sha`（生成时材料包的 sha1）与 `prompt_sha`
（生成时冻结 prompt 的 sha1）。生成 `states.json`、`judged.jsonl` 与快照时，若 `key`、
`bundle_sha` 或 `prompt_sha` 任一不等于当前值（源码/参数/材料包变过，或 prompt 改过），
这份 AI 判断视为**过期**：条目记 `stale: true`、`ai` 记空，
`state` 退回人工结论或「未判断」。重跑 `dv judge` 即重新判断。
判断按 `key` 归属，所以换算法版本 / 重排 `cid` 不影响仍新鲜（`bundle_sha` + `prompt_sha` 相同）的判断。

## 人工结论：`feedback.jsonl`

```json
{"cid":"c001","key":"933eaa169efe2ff0","verdict":"unrelated","consistent":"unknown",
 "severity":"","note":"人工核对：不是同一条规则","author":"","source":"human",
 "at":"2026-12-19T13:00:00Z"}
```

- 追加式写入；**只按稳定 `key`** 取最后一条生效。`cid` 只作展示/追溯，不参与归属
  （`cid` 是每次扫描的位置号，重扫会换组，按它归属会贴错）。
- `dv verdict <cid 或 key> --verdict … --consistent … [--severity …] [--note …]` 写一条；
  `--clear` 写一条空 verdict 的记录把人工结论撤销。
- `dv judge` / `dv verdict` 结束后刷新 `judged.jsonl`、`review.jsonl`、`states.json`。

## 退出码

| 情形 | 码 |
|---|---|
| 全部成功且没有「要处理」 | 0 |
| 有「要处理」 | 1 |
| 缺 endpoint/model、用法错 | 2 |
| 调模型失败，或重试后仍不合规（至少一组） | 4 |

## 校准脚本与参照结论（`group/standard`）

- `scripts/judge_calib.py`：在独立双标 50 + c075 + 6 仓 top-10 上核对 judge，输出
  `model` / `prompt_sha` / token / 耗时 / `validate` 通过率 / 混淆矩阵 / 一致率 / 各 split
  指标 / c075 判定 / disagreement；也支持 `--judgments-root` 对已保存 50-judge JSON 汇总。
- **已跑参照结论**（`examples/real/consistency/judge_calib/`）：model=`group/standard`
  （路由组；保存响应未含上游模型名；端点已脱敏），prompt_sha=`2c2b6a46d7615a024ce3af66b75393b36278a127`，
  106/106 validate 通过。映射：fork+no=inconsistent，其余 fork=consistent，shared-shape/unrelated=not_fork。
  - top-10（60 条）：三分类一致 46/60=76.7%，kappa 0.649；inconsistent ref 13 / judge 16 /
    TP 12 / FP 4 / FN 1 → **precision 75.0%、recall 92.3%**；fork binary 一致 47/60=78.3%，
    precision 73.3%、recall 97.1%。
  - 独立 50（负样本为主）：三分类一致 29/50=58.0%，kappa 0.253；judge inconsistent 10 vs ref 1
    （FP 9）→ 二元 fork **precision 29.6%、recall 100%**，过度判 fork（R-C 并行实现不稳定）。
  - 全部 106 条：三分类一致 73/106=68.9%，kappa 0.521；inconsistent precision 54.2% / recall 92.9%。
  - c075：`fork/no/high`，标题「两条 getSyncError 分支覆盖不一致」，3 条 diff_points；与仲裁一致。
  - **定位：top-10 区域一筛 / 待复核入口，不是终审**；高置信 fork 仍须人工复核；两组数字必须同时报告。
- 无端点时脚本仍可生成占位报告（`verified: false`，reason 缺端点），不假装跑过。
- 判断模型的选择（bench）：多模型在同一批材料上的对比不在当前范围内；用配置/`--model` 指定。
