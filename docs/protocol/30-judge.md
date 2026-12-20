# 判断协议（judge）

一句话：**模型只给判断，状态由脚本算；格式不合规打回重问，人永远能覆盖 AI。**

## 调用方式

- `dv judge` 对每个 `40-bundles/<cid>.md` 发一次请求：
  - `system`：`src/divergence/judge/prompt.md` 全文（判断口径）；
  - `user`：`候选号：<cid>\n\n<材料包全文>`。
- `POST {judge.endpoint}/chat/completions`（OpenAI 兼容），`temperature: 0`，
  回复里取一个 JSON 对象（允许包在 ```` ```json ```` 代码块里）。
- 返回不合规 → 把问题附在 user 里**重问一次**；仍不合规记失败。
- 已有 `<cid>.json` 且 `bundle_sha` 等于当前 `bundles.json` 里的 hash → 跳过。
- 判断文件落盘：`50-judge/<cid>.json`，在模型回复基础上加 `bundle_sha`、`model`、`judged_at`。

配置：`judge.endpoint`（或 `--endpoint`）、`judge.model`（或 `--model`）、
`judge.api_key_env`（默认 `OPENAI_API_KEY`；密钥只从环境变量读）、
`judge.parallel`、`judge.timeout_sec`。

> 模型只读材料包：`extra_reads` 必须为 `0`。材料包里没有的事实不要猜。

## 输出字段与口径

| 字段 | 取值 | 何时必填 | 口径 |
|---|---|---|---|
| `verdict` | `fork` / `shared-shape` / `unrelated` / `unsure` | 总是 | 同一规则各写一份 = `fork`；只是搬运/比较/序列化同一批字段 = `shared-shape`；不同东西 = `unrelated`；看不出来 = `unsure` |
| `consistent` | `yes` / `no` / `unknown` | 总是（缺省当 `unknown`） | 同一种输入下各处结果是否一致。`no` 必须给 `diff_points` |
| `confidence` | `high` / `medium` / `low` | 总是 | 模型自评把握 |
| `fact` | 非空字符串 | 总是 | 这组在算什么；非分叉写为什么不算同一规则 |
| `title` | ≤25 字 | `fork` | 给人当标题看 |
| `impact` | 非空字符串 | `fork` | 一句话：什么情况会不同、可能什么后果 |
| `severity` | `high` / `medium` / `low` | `fork` | `high`=用户可见结果会不同；`medium`=内部状态/边界不同；`low`=只是重复、目前一致 |
| `diff_points` | 数组 | `fork` 且 `consistent=no` | 每项 `{when, a:{ref,result}, b:{ref,result}}`：同一个输入下两边各算出什么 |
| `divergence` | 非空字符串 | `fork` 且 `consistent=no` | 哪两处、什么输入下结果不同，带 `文件:行` |
| `evidence` | 字符串数组，**≥2 项** | 总是 | 每项 `"文件:行 说明"` |
| `canonical` | `文件:行` | 可空 | 建议作正本的成员 |
| `extra_reads` | 固定 `0` | 总是 | 不允许再读文件 |

硬规则：`consistent=no` 只能基于**同一种输入**下结果不同（入参类型不同导致走不同分支
不算）；算不出具体值就写"抛错"/"返回 undefined"，不写推测。

## 校验（`divergence.judge.validate`）

不合规抛 `Invalid`，把**全部问题**一次列出（用于重问）：

- 枚举取值不在上表；
- `fact` / `title` / `impact` / `divergence` 缺失或空；
- `title` 超过 25 字；
- `evidence` 少于 2 项，或某项为空；
- 文本里出现的 `文件:行` 落在成员文件上、但**不在材料包显示窗口**
  （成员本体 ± `bundle.context`）内 → 这条证据无效；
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

## 人工结论：`feedback.jsonl`

```json
{"cid":"c001","key":"933eaa169efe2ff0","verdict":"unrelated","consistent":"unknown",
 "severity":"","note":"人工核对：不是同一条规则","author":"","source":"human",
 "at":"2026-12-19T13:00:00Z"}
```

- 追加式写入；**只按稳定 `key`** 取最后一条生效。`cid` 只作展示/追溯，不参与归属
  （`cid` 是每次扫描的位置号，重扫会换组，按它归属会贴错）。
- `dv verdict <cid> --verdict … --consistent … [--severity …] [--note …]` 写一条；
  `--clear` 写一条空 verdict 的记录把人工结论撤销。
- `dv judge` / `dv verdict` 结束后刷新 `judged.jsonl`、`review.jsonl`、`states.json`。

## 与材料包的绑定（stale）

`judge/<cid>.json` 带 `bundle_sha`（= 生成它时材料包的 hash）。生成 `states.json`、
`judged.jsonl` 与快照时，若它不等于当前 `40-bundles/bundles.json[<cid>]`（源码、配置或
材料包参数变过），这份 AI 判断视为**过期**：条目记 `stale: true`、`ai` 记空，
`state` 退回人工结论或「未判断」。重跑 `dv judge` 即重新判断。
人工结论按稳定 `key` 归属，不受材料包变化影响。

## 退出码

| 情形 | 码 |
|---|---|
| 全部成功且没有「要处理」 | 0 |
| 有「要处理」 | 1 |
| 缺 endpoint/model、用法错 | 2 |
| 调模型失败，或重问后仍不合规（至少一组） | 4 |

## 还没做的

- 判断模型的选择（bench）：多模型在同一批材料上跑、按格式合规率与人工一致率选，
  不在 v0.1 范围内；当前用配置/`--model` 指定。
