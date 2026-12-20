# divergence

**找出「同一条业务规则被多处各写一份」的代码，并把判断结论按提交存档。**

命令叫 `dv`。

一个业务概念——一条换算规则、一个校验条件、一组字段的推导——在代码里被抄成好几份，
单独看每处都能跑，但改了一处忘了另一处，输入落到不同分支时结果就不一样。`divergence`
把这件事拆成一条确定的流水线：

```
机器出候选  →  材料包  →  模型（或人）只读材料给判断  →  脚本算状态  →  按提交存档  →  两期对比
```

- **机器**只做确定的事：建索引、按口径出候选、合并排序、拼材料包、算状态、存快照、对比。
- **模型**只读一份自包含的材料包，只回一段固定字段的 JSON；**状态永远不由模型给**。
- 换语言 = 换索引适配器；加候选来源 = 加一个层。材料包、判断协议、快照、对比都不用动。

## 名字

`divergence`：**已经分道**。同一个规则写了几份叫 **fork**（`verdict=fork`）；这几份在
同一种输入下算出不同结果叫 **divergence**（`consistent=no`，具体差异写进 `diff_points`
和 `divergence` 字段）。机器只负责把候选排出来，有没有分道由判断决定，状态由脚本算。

## 安装

Python ≥ 3.9，没有必需依赖（可选 `ijson` 用于流式读几 GB 的索引）：

```bash
git clone <本仓库> divergence && cd divergence
python3 -m venv .venv && . .venv/bin/activate
pip install -e .                 # 等价：PYTHONPATH=src python3 -m divergence
dv --help
```

## 最快上手（TS / JS 仓库）

```bash
# 1. 装索引工具链（scip-typescript + scip）
dv doctor                        # 先看缺什么
# 把 scip-typescript 装到 <toolchain>/node/node_modules/.bin/，scip 二进制放 <toolchain>/bin/
export DIVERGENCE_TOOLCHAIN=~/dv-tc
dv doctor                        # adapter 就绪

# 2. 扫描被测仓库（在仓库目录里跑）
cd ~/code/some-repo
dv scan                          # 索引 → 候选层 → 合并排序 → 材料包
dv judge --endpoint https://.../v1 --model <模型名>
dv snapshot                      # 按当前提交存档
dv report --format md            # 出报告

# 3. 第二次扫描后对比
dv diff <旧快照> <新快照>
```

不想装工具链也能跑：任何语言只要产出 SCIP JSON，就用 `prebuilt` 适配器喂进来：

```bash
dv scan --index path/to/scip.json
```

## 命令

| 命令 | 作用 |
|---|---|
| `dv scan [--adapter NAME] [--index PATH] [--layers a,b] [--bundles N] [--no-types]` | 索引 → 候选层 → 合并排序 → 材料包 |
| `dv judge [--only c1,c2] [--endpoint URL] [--model M] [--parallel N] [--dry-run] [--force]` | 调模型判断材料包，落盘判断结果 |
| `dv verdict <cid> --verdict fork --consistent no [--severity high] [--note ...]` | 记录人工结论（优先于 AI） |
| `dv snapshot [--force]` | 把当前结果按提交存成不可变快照 |
| `dv diff <A> <B> [--format text\|md\|json]` | 两期快照对比：新增 / 消失 / 成员变化 / 状态变化 |
| `dv report [--snapshot NAME] [--format text\|md\|json]` | 从快照出报告 |
| `dv layers` / `dv adapters` | 列出候选层 / 索引适配器 |
| `dv doctor [--json]` | 环境自检 |

公共参数：`--repo`（默认从当前目录往上找仓库）、`--config`（默认 `<repo>/divergence.json`）、
`--quiet`（不打印进度）。进度和日志只走 **stderr**；`--json` 时 stdout 只有一份 JSON。

### 退出码（给 CI 用）

| 码 | 含义 |
|---|---|
| 0 | 正常，没有要处理的问题 |
| 1 | 有要处理的分叉（`judge` / `report` / `diff`） |
| 2 | 用法或配置错误（含两期口径不可比） |
| 3 | 缺工具 / 环境不满足（`doctor` 不过、适配器不可用） |
| 4 | 判断调用失败 |

## 配置：`<repo>/divergence.json`

全部有默认值，零配置可跑。只写要改的项：

```json
{
  "adapter": {"name": "scip-typescript", "toolchain": "~/dv-tc"},
  "index": {
    "include": ["src/", "scripts/"],
    "exclude": ["\\.test\\.", "\\.spec\\.", "/__tests__/", "/node_modules/", "/dist/", "\\.d\\.ts$"],
    "profile": "ts"
  },
  "layers": ["samename", "fieldset"],
  "fieldset": {"min_shared": 2, "max_df": 0.0002, "max_df_abs": 500, "df_floor": 8, "top": 2000, "max_group": 30},
  "bundle": {"context": 15, "member_lines": 120, "max_members": 8, "max_lines": 900, "types": true, "limit": 0},
  "judge": {"endpoint": "https://.../v1", "model": "", "api_key_env": "OPENAI_API_KEY", "parallel": 4, "timeout_sec": 120}
}
```

- `index.include` / `index.exclude` 就是「手写源码」口径；换语言只改这两项，不改代码。
- `index.profile` 是语言档案（类型声明识别 + 签名扫描，`profiles.py`）；没有档案时
  `bundle.types: false` 关掉类型定义一节即可。
- **密钥不写配置**：`judge.api_key_env` 是**环境变量名**，密钥本身只从环境变量读。
- `adapter.toolchain` 也可以用环境变量 `DIVERGENCE_TOOLCHAIN` / `DV_TOOLCHAIN`。

## 工作目录：`<repo>/.divergence/`（加进 `.gitignore`）

```
.divergence/
  work/
    10-index/       scip.json + meta.json          ← 适配器产出
    20-layers/<层>/  该层中间文件（可复现用）
    30-candidates/  candidates.jsonl + candidates.tsv
    40-bundles/     c001.md … + bundles.json       ← 判断方的唯一输入
    50-judge/       c001.json … + judged.jsonl + review.jsonl + states.json + feedback.jsonl
    meta.json       本次扫描的提交、适配器、层、口径指纹、timings、peak_rss_mb
  snapshots/
    <YYYYMMDD>-<commit10>/  meta.json + forks.json.gz
  index.json        快照清单（按存档顺序）
```

## 文档

| 文档 | 讲什么 |
|---|---|
| [`AGENTS.md`](AGENTS.md) | 给接手 agent 的硬规则、入口速查、禁区 |
| [`docs/architecture.md`](docs/architecture.md) | 分层、依赖方向、硬不变量、新能力入口、性能位置 |
| [`docs/protocol/00-pipeline.md`](docs/protocol/00-pipeline.md) | 阶段契约：每步的输入输出、目录、退出码 |
| [`docs/protocol/10-index.md`](docs/protocol/10-index.md) | 索引协议（SCIP JSON）与适配器接口；怎么换语言 |
| [`docs/protocol/20-bundle.md`](docs/protocol/20-bundle.md) | 材料包格式（模型看到的全部内容） |
| [`docs/protocol/30-judge.md`](docs/protocol/30-judge.md) | 判断字段口径、格式校验、状态推导、人工覆盖 |
| [`docs/protocol/40-snapshot.md`](docs/protocol/40-snapshot.md) | 稳定身份、快照、可比性、两期对比语义 |

## 范围

做：分叉候选扫描、材料包、AI/人工判断、按提交存档、两期对比、报告。

不做（刻意）：lint / 重复块检测 / 类型覆盖率等质量指标——那是另一类工具的事。
它们的结果不参与本工具的判断与对比；**候选层注册表是开放的**（比如以后想加"重复代码块"
作为一层候选）——加层只需写一个模块。

**架构约束不是口号**：分层方向、边界、单一来源、输出/网络/路径限制由
`tests/test_architecture.py` 检查，改坏就红。

## 许可

待定（源代码尚未附许可文件）。
