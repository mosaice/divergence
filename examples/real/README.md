# 真实仓库验证（真实数据 + 负样本）

本目录是 `dv` v2 在 6 个真实开源仓库上的**试跑与诚实结果**。机器可读数据在每个
`<repo>/metrics.json`、`commits.json`、`labels.jsonl`；每个仓库有独立 `README.md`。

## 选样与淘汰

选样硬门槛：TS/JS 优先、Python 次之；源码 100–3000 文件 / 3 万–50 万行；
MIT / Apache-2.0 / BSD；近 6 月活跃、stars ≥1k；领域规则密度优先；
排除 awesome/教程/生成代码/纯 UI/纯 SDK 包装/>200 万行 monorepo。

| 仓库 | 语言/许可 | 源码规模 | AI 署名提交 | 结论 |
|---|---|---|---|---|
| saleor/saleor | Python / BSD-3 | 1147 文件 / 204.6k 行 | 79 (0.4%, 11 月, 可切期) | 试跑通过体积/活跃门槛；top-50 精度 0/50，按精度淘汰规则未通过 |
| actualbudget/actual | TS / MIT | 1906 / 278.7k | 482 (8.0%, 15 月, 可切期) | 同上；AI 密度最高，最适合做 AI/人类期对照 |
| pandera-dev/pandera | Python / MIT | 293 / 66.9k | 78 (5.8%, 13 月, 可切期) | 同上；validation 规则密集 |
| django-oscar/django-oscar | Python / BSD-3 | 339 / 40.5k | 1 (0.0%, 1 月) | 人类期对照；top-50 精度 0/50 |
| keystonejs/keystone | TS / MIT | 286 / 43.7k | 2 (0.0%, 1 月) | 人类期对照；top-50 精度 0/50 |
| refinedev/refine | TS / MIT | 1997 / 213.6k | 2 (0.0%, 2 月) | 人类期对照；top-50 精度 0/50 |

淘汰/未入选原因：
- `medusajs/medusa`：MIT + Enterprise Edition 混合许可（非纯 MIT/Apache/BSD），且源码规模超 500k 行；
- `n8n-io/n8n`：Sustainable Use License / fair-code，不是 MIT/Apache/BSD；monorepo 超 1M 行；
- `immich-app/immich`、`documenso/documenso`：AGPL-3.0；`directus/directus`：BUSL；
- `vendure-ecommerce/vendure`：GPLv3 + 商业双许可（虽 2639 文件/350k 行符合规模）；
- `payloadcms/payload`：MIT，但源码 4834 文件/490k 行（文件数超 3000）；`vercel/ai`：Apache-2.0，但 3295 文件/511k 行（双超）；`triggerdotdev/trigger.dev`：Apache-2.0，但 4338 文件/930k 行；`novuhq/novu`：9065 文件/1.05M 行且混合企业许可；
- `beancount/beancount`：107 文件/22k 行（行数 < 30k）；`pydantic/pydantic`：核心包 55 文件/29.9k 行（<100 文件；全仓含测试约 2900 文件/110k 行，边界未选）；`python-jsonschema/jsonschema`：28 文件/5.6k 行；`encode/django-rest-framework`：74 文件/15.8k 行；
- `great-expectations`：多次克隆网络失败，未评估；`firefly-iii`(PHP)/`maybe`(Ruby) 不在支持语言。

## 六个仓库的四个数（摘要）

| 仓库 | 候选数（分层） | 总耗时 / 最大 RSS | top-50 精度 | AI 期 vs 人类期正样本 |
|---|---|---|---|---|
| saleor | 665（fieldset 467 / samename 197 / 多层 1） | 49.9s / 4290 MB | 0/50 (0%) | 0/27 vs 0/23（提交归因候选 278 AI / 387 human） |
| actual | 839（fieldset 328 / samename 486 / 多层 25） | 12.4s / 1053 MB | 0/50 (0%) | 0/20 vs 0/30（候选 440 AI / 399 human） |
| pandera | 384（fieldset 186 / samename 179 / 多层 19） | 13.0s / 1424 MB | 0/50 (0%) | 0/42 vs 0/8（候选 270 AI / 114 human） |
| oscar | 451（fieldset 170 / samename 281） | 7.7s / 1004 MB | 0/50 (0%) | 0/50（候选 5 AI / 446 human） |
| keystone | 180（fieldset 68 / samename 110 / 多层 2） | 65.8s / 909 MB | 0/50 (0%) | 0/50（候选 0 AI / 180 human） |
| refine | 407（fieldset 125 / samename 255 / 多层 27） | 79.8s / 1457 MB | 0/50 (0%) | 0/1 vs 0/49（候选 5 AI / 402 human） |

所有仓库都在 15 分钟 / 12GB 门槛内，候选数在 30–3000 之间；但 **top-50「要处理」
全部为 0（<5 条 / <10%）**，按试跑淘汰规则六个仓库都没有通过精度门槛。这个结果说明：
默认 v2 在大仓库的 top-N 主要被同名类/函数、跨后端/跨 UI 包并行实现、共享形状占据，
不是「高精度可交付」状态。

## 发现并修复的真实缺陷

- **`overlap@2` 候选 key 冲突（真实仓库阻断）**：`member_key` 只按「文件:名字」不看行号，
  真实仓库里同一文件多个同名定义（如多个类的 `__post_init__` / `__init__` / `__get__`）
  会生成相同 key，`contract.validate_candidates` 直接报错（pandera 首次 scan 失败）；
  随后去重又出现成员数 <2 的非法候选。已在 **`overlap@3`** 修复：排序后按 key 去重
  （保留最靠前，`diagnostics.duplicate_keys_dropped`），按 `member_key` 去重后不足 2
  个成员的组丢弃（`diagnostics.dropped_small`），并补测试。
- 之前评审列出的 6 条算法缺陷（TS 私有字段 `#`、正则引号、hex/科学计数/下划线、
  400 行截断诊断、单组 norm、name_sim docstring 例子）已在 main（`2fd025c`）修复并带测试；
  本轮真实仓库没有再发现同类字面量漏抓。注：派单描述里的「保持 v1 可回退」与 owner
  后续「删除 v1 兼容、只留最新版本」的指令冲突，当前 main 已无 v1（按最新指令执行）。

## 方法局限（必须一起读）

1. **top-50 标注是 agent 辅助的保守 triage，不是独立人工双盲标注**；只从材料包/源码确认
   同规则且行为不一致才记 `inconsistent`，相同实现记 `consistent`，其余记 `not_fork`。
   真实 precision 可能被低估，但按当前口径没有任何仓库过 <10% 精度门槛。
2. **AI 归因只做提交级**（trailer / bot 作者 / 成员文件最后提交），不做行级 blame；
   署名 AI 提交是**下界**，会漏未署名 AI 辅助与 squash 丢 trailer。
3. **未运行真实模型 judge**：本轮没有配置模型端点（遵循 owner 不做真模型端到端），
   所以 `AI fork 被改判率` 无数据（`ai_fork=0`, override `null`），快照全部 `未判断`；
   `dv eval` 已能读快照 + labels 输出该指标，接上模型后可复跑。
4. **参数建议**：真实仓库候选数对 `fieldset.min_shared` 敏感（`min_shared=2→3` 约降
   25–40% 候选，`→4` 约降 35–50%）；`samename` 在大仓库贡献大量同名异义候选。
   建议大仓库起步：`fieldset.min_shared=3`、按需关闭/替换 `samename`、`bundle.limit`
   控制人工复核量；尚未在更大标注集上验证 precision 提升，先作为配置建议而非默认改值。
5. 分支前缀信号在这些浅克隆/未拉远端分支的仓库里为空；规则文件信号以 HEAD 为准。
6. 仓库本身无 `divergence.json` 提交（配置仅用于本地试跑）；复跑需按各 README 的
   include/exclude 配置。
