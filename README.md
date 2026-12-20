# divergence

**找出「同一条业务规则被多处各写一份」的代码，并把判断结论按提交存档。**

命令叫 `dv`。

一个业务概念——一条换算规则、一个校验条件、一组字段的推导——在代码里被抄成好几份，
单独看每处都能跑，但改了一处忘了另一处，输入落到不同分支时结果就不一样。`divergence`
把这件事拆成一条确定的流水线：

```
索引(SCIP) → 候选算法(可多版本) → merge → 材料包 → 模型/人判断 → 状态 → 快照 → 两期对比
```

- **机器**只做确定的事：建索引、跑候选算法、合并排序、拼材料包、算状态、存快照、对比。
- **算法是独立模块**：按 `name@version` 注册，纯函数（输入 `Dataset + params`，输出
  `groups/candidates`），不读配置、不写文件、不联网；换版本、加算法不动流水线。
- **模型**只读一份自包含的材料包，只回一段固定字段的 JSON；**状态永远不由模型给**。
- **面向演进**：协议带命名版本（`protocol.VERSIONS`），算法带行为版本与实现指纹
  （`impl_sha`）；口径指纹决定两期快照能不能比；不写旧格式兼容代码。

## 名字

`divergence`：**已经分道**。同一规则写了几份叫 **fork**（`verdict=fork`）；这几份在
同一种输入下算出不同结果叫 **divergence**（`consistent=no`，差异写进 `diff_points`
与 `divergence` 字段）。

## 安装

Python ≥ 3.9，没有必需依赖（可选 `ijson` 流式读几 GB 的索引）：

```bash
git clone <本仓库> divergence && cd divergence
python3 -m venv .venv && . .venv/bin/activate
pip install -e .                 # 等价：PYTHONPATH=src python3 -m divergence
dv --help
```

## 最快上手（TS / JS 仓库）

```bash
# 1. 索引工具链（scip-typescript + scip；不想装就用 --index 喂现成 SCIP JSON）
dv doctor                         # 看缺什么
export DIVERGENCE_TOOLCHAIN=~/dv-tc
dv doctor                         # adapter 就绪

# 2. 在被测仓库里
cd ~/code/some-repo
dv scan                           # 索引 → 候选算法 → merge → 材料包
dv layers                         # 看有哪些算法/版本/默认参数
dv config show                    # 看生效参数（含来源）与口径指纹
dv judge --endpoint https://.../v1 --model <模型名>
dv verdict c001 --verdict fork --consistent no   # 人工结论（按 cid 或 key）
dv snapshot                       # 按当前提交存档
dv report --format md

# 3. 第二次扫描后对比
dv diff <旧快照> <新快照> [--match-overlap-min 0.9]

# 4. 基准（离线、固定 seed）：植入克隆召回 + 标签口径 + 成本
dv bench --index index.json --clones 24 [--out bench.json]
```

不想装工具链：任何语言只要产出 SCIP JSON，`dv scan --index path/to/scip.json`。

## 命令

| 命令 | 作用 |
|---|---|
| `dv scan [--adapter NAME] [--index PATH] [--layers name@ver,…] [--merge name@ver] [--bundles N] [--no-types] [--skip-index]` | 索引 → 候选算法 → merge → 材料包 |
| `dv judge [--only CID_OR_KEY,…] [--endpoint URL] [--model M] [--parallel N] [--dry-run] [--force]` | 调模型判断材料包，落 `50-judge/<key>.json` |
| `dv verdict <CID_OR_KEY> --verdict … --consistent … [--severity …] [--note …] [--clear]` | 记录人工结论（优先于 AI，按稳定 key 归属） |
| `dv snapshot [--force]` | 把当前结果按提交存成不可变快照 |
| `dv diff <A> <B> [--match-overlap-min F] [--format text\|md\|json]` | 两期对比：新增 / 消失 / 成员变化 / 状态变化 + 可比性 |
| `dv report [--snapshot NAME] [--format text\|md\|json]` | 从快照出报告 |
| `dv layers [--json]` | 列出算法（kind、`name@version`、默认参数、`impl_sha`） |
| `dv config show [--json]` | 打印生效参数、每项来源（`config`/`default`）与口径指纹 |
| `dv bench --index PATH [--layers …] [--clones N] [--seed S] [--out FILE]` | 候选算法基准 |
| `dv adapters [--json]` / `dv doctor [--json]` | 适配器列表 / 环境自检 |

公共参数：`--repo`（默认从当前目录往上找仓库）、`--config`（默认 `<repo>/divergence.json`
或 `$DIVERGENCE_CONFIG`）、`--quiet`（不打印进度）。进度走 **stderr**；`--json` 时 stdout 只有一份 JSON。

### 退出码（给 CI 用）

| 码 | 含义 |
|---|---|
| 0 | 正常，没有要处理的问题 |
| 1 | 有要处理的分叉（`judge` / `report` / `diff`） |
| 2 | 用法或配置错误（含两期口径不可比） |
| 3 | 缺工具 / 环境不满足（`doctor` 不过、适配器不可用） |
| 4 | 判断调用或格式失败 |

## 配置：`<repo>/divergence.json`

**默认值不在这里**：算法参数默认在各自 `PARAMS`（`dv layers` / `dv config show` 可看），
`config.DEFAULTS` 只含选择/口径/运营项。配置里只写要**覆盖**的东西：

```json
{
  "adapter": {"name": "scip-typescript", "toolchain": "~/dv-tc", "node_heap_mb": 8192},
  "index": {
    "include": ["src/", "scripts/"],
    "exclude": ["\\.test\\.", "\\.spec\\.", "/__tests__/", "/node_modules/", "/dist/", "\\.d\\.ts$"],
    "profile": "ts"
  },
  "layers": [
    {"name": "samename"},
    {"name": "fieldset", "version": 1, "params": {"top": 5000}}
  ],
  "merge": {"name": "overlap", "params": {"cross_layer_overlap_min": 0.6, "max_members": 30}},
  "bundle": {"context": 20},
  "judge": {"endpoint": "https://.../v1", "model": "",
            "api_key_env": "OPENAI_API_KEY", "parallel": 4, "timeout_sec": 120, "retries": 1}
}
```

- `layers`: 每项 `{"name": …, "version"?: N, "params"?: {…}}`；不写 `version` 取该 name 最高版本；
  同一 name 可以同时写两个版本（对比算法版本）。
- `merge`: 同上结构（当前内置 `overlap`）。
- **未知键/类型错/越界直接报错**（不会静默忽略）。`bundle.limit`（只写前 N 份材料包）是运营项；
  `adapter.node_heap_mb`、`judge.*` 也是运营项，**不进**口径指纹。
- 优先级：CLI 参数 > 环境变量（`DIVERGENCE_CONFIG` / `DIVERGENCE_TOOLCHAIN` / `DV_TOOLCHAIN`）
  > `--config` > `<repo>/divergence.json` > 内置默认。
- **密钥不写配置**：`judge.api_key_env` 是环境变量名。

## 工作目录：`<repo>/.divergence/`（加进 `.gitignore`）

```
.divergence/
  work/
    10-index/                 scip.json + meta.json
    20-layers/<name>@<版本>/   diagnostics.json (+ 算法 artifacts，如 pairs.tsv…)
    20-layers/merge-<name>@<版本>/ diagnostics.json
    30-candidates/            candidates.jsonl（含 sources）+ candidates.tsv
    40-bundles/<key>.md …     + bundles.json {key: sha1}   ← 判断方唯一输入（按稳定 key）
    50-judge/<key>.json …     + judged.jsonl + review.jsonl + states.json + feedback.jsonl
    meta.json                 versions / algorithms / fingerprint / bundle / index /
                              counts / timings / peak_rss_mb
  snapshots/<YYYYMMDD>-<commit10>/  meta.json + forks.json.gz
  index.json                  快照清单（按存档顺序）
```

## 文档

| 文档 | 讲什么 |
|---|---|
| [`AGENTS.md`](AGENTS.md) | 给接手 agent 的硬规则、入口速查、禁区 |
| [`docs/architecture.md`](docs/architecture.md) | 分层、依赖边界、常量/版本/参数归属、硬不变量、性能位置 |
| [`docs/workflow.md`](docs/workflow.md) | 免费质量门禁流程：hook / CI / AI review / 护栏自测 / reviewer 回归集 |
| [`docs/algorithm.md`](docs/algorithm.md) | 候选算法契约、版本/impl_sha、参数表、`dv bench` 口径与加算法指南 |
| [`docs/protocol/00-pipeline.md`](docs/protocol/00-pipeline.md) | 阶段契约：目录、文件格式、退出码 |
| [`docs/protocol/10-index.md`](docs/protocol/10-index.md) | 索引协议（SCIP JSON）、适配器接口、语言档案 |
| [`docs/protocol/20-bundle.md`](docs/protocol/20-bundle.md) | 材料包格式（按 key 命名、模型看到的全部） |
| [`docs/protocol/30-judge.md`](docs/protocol/30-judge.md) | 判断字段口径、校验、状态推导、stale、人工覆盖 |
| [`docs/protocol/40-snapshot.md`](docs/protocol/40-snapshot.md) | 快照、可比性（版本/实现指纹/参数）、两期对比语义 |

## 质量门禁（免费、零依赖）

详见 [`docs/workflow.md`](docs/workflow.md)。启用一次即可：

```bash
git config core.hooksPath .githooks   # L0 拦截：pre-commit（架构 fitness + 护栏自测）+ pre-push 禁推 main
sh scripts/ci.sh                      # L1 本地/CI 同一入口（scripts/gate.py 按改动风险分 fast/full/deep）
python3 scripts/gate.py --force deep  # 手动跑满：全部单测 + bench smoke（+ reviewer 回归集）
python3 scripts/ai_review.py --dry-run # L2 预览 AI review 的 prompt（不联网）
```

- AI review 只接本地 Ollama 或任何免费额度的 OpenAI 兼容端点（环境变量
  `AI_REVIEW_BASE_URL` / `AI_REVIEW_MODEL` / `AI_REVIEW_API_KEY`），不依赖收费 SaaS；
  默认 shadow（只评论不拦），`--block` 才拦阻断级发现。
- reviewer 自身回归：`python3 scripts/review_eval.py`（`scripts/review_eval_cases.jsonl`，
  量 recall / false positives / 延迟）。
- 规则唯一来源：`AGENTS.md` + `docs/architecture.md` + `tests/test_architecture.py`；
  `tests/test_guardrails.py` 对每条 fitness 规则注入违规证明护栏会红；
  `AGENTS.md` 的不变量带 `INV-n` 编号与执行点（`[hook]/[ci]/[review]/[human]`），
  由 `tests/test_invariants.py` 校验。

## 范围

做：候选算法扫描（可多版本）、材料包、AI/人工判断、按提交存档、两期对比、报告、bench。

不做（刻意）：lint / 重复块检测 / 类型覆盖率等质量指标；旧格式兼容与数据迁移（结构变了
就升 `protocol.VERSIONS`，旧快照不混算）。

**架构约束不是口号**：分层方向、算法隔离、单一来源、输出/网络/路径限制由
`tests/test_architecture.py` 检查，改坏就红。

## 许可

[MIT](LICENSE) © 2026 mosaice
