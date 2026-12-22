# Python 自检（dogfood）：`scripts/self_check.py`

`divergence` 自己也是 Python 代码：用 `scip-python` 索引本仓库 → 跑候选扫描 → 与基线
对比。它同时是**第二语言验证**（非 TS）与**可进 CI/hook 的自检门禁**。

## 1. 安装工具（pnpm）

```bash
pnpm add -g @sourcegraph/scip-python            # 索引器：提供 scip-python（本机验证 0.6.8）
# scip CLI（把 index.scip 导出成 JSON）：github.com/sourcegraph/scip releases 的二进制
# 例如 macOS arm64: scip-darwin-arm64.tar.gz，解压出 scip 放到 PATH（或 <toolchain>/bin/scip；本机验证 v0.10.0）
```

也可以把两者放进工具链目录：`adapter.toolchain` 指向 `<tc>`，约定
`<tc>/node/node_modules/.bin/scip-python` 与 `<tc>/bin/scip`（找不到时退回 PATH）。
`dv doctor --config examples/self-check/divergence.json` 会检查工具与配置。

## 2. 跑自检

```bash
python3 scripts/self_check.py                 # 建索引 → scan → 与基线对比
python3 scripts/self_check.py --json          # 机器可读输出
python3 scripts/self_check.py --index path/scip.json   # 用现成 SCIP JSON（不建索引/不要求工具）
python3 scripts/self_check.py --allow-missing # 缺 scip-python/scip 时跳过（exit 0；gate/CI 用）
python3 scripts/self_check.py --update-baseline        # 把当前候选接受为新基线
```

- 配置：`examples/self-check/divergence.json`（`adapter.name: scip-python`、`index.profile: py`、
  `include: ["src/", "scripts/"]`、`exclude` 追加 `/tests/` 避免把夹具算进来）。
- 退出码：`0` 通过（或 `--allow-missing` 跳过）/ `1` 出现基线之外的新候选 /
  `2` 用法或配置错 / `3` 缺工具。
- **基线**：`examples/self-check/baseline.json` = `{"accept": {"<key>": {"members": [...], "note": "…"}}}`。
  `key` 只由成员「文件:名字」集合决定（行号/顺序无关），所以改一行代码不会让基线失效；
  只有**成员集合变化**（新增/删除/改名）才触发「新候选 / 消失」。
- 规则：本次候选必须能配到基线——key 相同算同一候选；key 不同但成员「文件:名字」重叠
  ≥ `match_overlap_min`（默认 0.5，与 `dv diff` 同一口径）算「成员变化」并放行
  （避免不同平台/Python 版本/indexer 造成的假新候选）；剩下配不上的才是**新候选**。
  出现新候选时：先看是不是真问题（是就修代码）；确认是误报/可接受后
  `--update-baseline` 并在提交说明里写原因。消失的候选只报告，不失败。

## 3. 挂在门禁上

- **`scripts/gate.py` 的 `deep` 层**：自动跑 `scripts/self_check.py --quiet --allow-missing`
  （本机没装 scip-python/scip 时打印跳过，不影响其它检查）。
- **GitHub Actions `.github/workflows/ci.yml` 的 `self-check` job**：用 pnpm 安装
  `@sourcegraph/scip-python@0.6.8` + 下载 `scip` v0.10.0，然后执行
  `python3 scripts/self_check.py --quiet`（与 `gate` 矩阵分开，失败即红）。
- **本地手动**：改到 `src/`、`scripts/` 且本机有工具时，合并前跑一次
  `python3 scripts/self_check.py`（或直接 `python3 scripts/gate.py --force deep`）。
- `pre-commit` 仍只跑秒级确定性检查（不建 scip-python 索引），避免拖慢每次提交。

## 4. 本仓库自检做了什么（结果与处理）

初始扫描得到 22 个候选，其中**真的重复**在本次自检里已修掉：

| 自检发现 | 处理 |
|---|---|
| `_git` 在 `scripts/ai_review.py` 与 `src/divergence/demo.py` 各一份 | demo 改用 `store.git`（`_git_or_fail`） |
| `_read_lines` 在 `bundle.py` 与 `typedecl.py` 各一份 | 抽内核 `files.read_lines`（L0，新增模块） |
| `diff._state_counts` 与 `render._counts` 逻辑相同 | 抽 `protocol.count_states` |
| `EXIT_*` 常量在 `scripts/ai_review.py` 与 `protocol.py` 重复 | `ai_review` 直接 import `divergence.protocol` 常量别名 |
| `SEVERITIES` 同名异义（review 级别 vs judge 严重度） | 改名 `FINDING_SEVERITIES` |
| `_RANK` 在 `ai_review` 与 `gate` 重复 | 改名 `_SEVERITY_RANK` / `_TIER_RANK` |
| `ROOT`/`HERE`/`_SRC` 在多个脚本各算一份 | 抽 `scripts/_repo.py` 共用 |
| 两个适配器各有 `_Tool`、`_bins`、`_missing`、`_INDEXER/_REL/_HINT` | 抽 `find_tool` / `node_env` / `toolchain_bins`；常量带适配器前缀 |
| `self_check.py` 自己又定义 `EXIT_*`/`ROOT` | 复用 `protocol` 与 `_repo` |
| 测试夹具 `tests/fixtures/tiny_py` 的 `src/` 被当源码扫进来 | 自检配置 `exclude` 加 `/tests/` |

**当前基线（74 个候选）**：算法升级为「字面量特征 + complete-link + 同文件配对 +
Jaccard 合并 + 分层截断 + 分数归一化」，并加入 `dv eval` / `scripts/dataset_build.py` 后，
候选从 11 个涨到 **74 个**：除了同名异义/并行 API，还有大量「同文件函数共享字面量/字段形状」
与「脚本/入口共享形状」的候选（例如 `contract.normalize_group/validate_*`、
`scipdesc.desc_of/split_sym`、`gate.run_fast/run_full`、多个 `run` 入口）。
它们不是业务规则分叉，已逐条写入 `examples/self-check/baseline.json`（74 条，带 note）：

- 跨模块共享形状/同名：27 条（同名异义、并行 API、`REGISTRY`/`PARAMS`、`render_text` 等）；
- 同文件函数共享字面量/字段形状：8 条（如 `scipdesc`、`typedecl`、`cli` 内两个助手）；
- 脚本内部共享形状：7 条（`ai_review.py`、`gate.py`、`review_eval.py` 内部）；
- 算法实现内部共享形状：2 条（`contract.py` 校验函数、`fieldset/core.py` 内部阶段）；
- 本次新增（真实评估/数据集 + fieldset@4 字面量差异资格）：37 条（上一轮 10 条 + 本轮 27 条，多为同文件/跨模块「共享符号 + 字面量不同」组）——`eval.py` 的 `evaluate/render_text`、
  `_precision/_by_origin`、`_override_stats/_bucket`；`dataset_build.py` 的
  `build`/`main/_distribution`、`_last_touch/_parse_commits`（与 `store.commit_info`
  共享 git log 解析形状）、`build` 与 `typedecl.build` 同名入口；以及
  `judge.state_of`/`store.collect` 共享状态统计形状；本轮新增 `bench._pick_units`/`typedecl._index_occurrences`、`doctor.check`/`pipeline.run_scan`/`store` 入口、`dataset_build._labels_skeleton`/`eval_sample._skeleton_row`。

**这是精度换召回的代价**：字面量特征与同文件配对能抓到常量差异、也能发现同文件
复制的规则，但在工具仓库这类大量小函数的代码里噪声明显（自检 46 条全部是接受的
误报/共享形状）；真实仓库要靠 judge 与人工复核过滤。基线 key 随成员集合变化；
上面「已修」列表对应的是当时的候选，现在它们已不在基线上。

## 5. 语言差异与产物一致性

SCIP 统一的是**符号/引用语法**（描述符、range、roles），不是语言语义。差异被限制在两处，
产物 schema 完全一致（candidates / bundle / judge / snapshot 同一套 `protocol.VERSIONS`）：

| 差异点 | 归属 | 说明 |
|---|---|---|
| 索引器 | `adapters/*` | `scip-typescript`（TS/JS）与 `scip-python`（Python）都产出同一 SCIP JSON；`prebuilt` 喂任何现成 JSON |
| 类型声明识别 + 成员签名扫描 | `profiles.py` | `ts`（`interface/type/enum/class`，签名止于 `{`/`=>`/`;`）与 `py`（`class Name`，签名止于深度 0 的 `:`）；未知语言可 `bundle.types: false` |
| 索引内容差异 | 上游 indexer | Python 类型节只在成员签名引用仓库类、或读到的字段能归属到类时出现；本仓库多数函数没有类型注解 → 类型节常为空是正常的（`tests/fixtures/tiny_py` 验证了 `class Row` 会被带入） |

所以「Python 和 TS 产物差异」只在类型节内容的多少（取决于源码注解与 indexer 覆盖），
候选/材料包/判断/快照的格式与算法完全相同；`tests/test_py_fixture.py` 用 scip-python 形状的
夹具断言了同 schema 产物 + 类型节。

## 6. 兼容性与边界

- scip-python 描述符：`.../die().`、`.../Class#method().`、`.../Class#attr.`、`.../__init__:`
  与 `scipdesc` 兼容（模块符号被跳过；字段不算定义单元、只作特征）。
- Python 档案只按名字识别 `class`，没有 type alias 特判；签名扫描按行处理单/双引号与 `#`
  注释，签名里的三引号字符串属极端未支持情况。
- 未安装项目依赖时 scip-python 对外部包的解析可能不全，不影响仓库内代码的候选算法。
- CI 的 `self-check` job 依赖下载 `scip` release；与 `gate` 矩阵 job 分开，下载失败只红该 job。

## 7. 自动化测试覆盖（不依赖真装 scip-python）

- `tests/test_adapters.py`：`scip-python` 适配器（假工具链脚本：可用性/版本/build/失败/空索引）；
- `tests/test_profiles.py`：`PyProfile`（`class` 识别、多行签名、括号/字符串/注释内冒号）；
- `tests/test_py_fixture.py` + `tests/fixtures/tiny_py/`：scip-python 形状 `prebuilt` 索引 +
  `index.profile: "py"` → 候选 + `class Row` 类型节；
- `tests/test_self_check.py`：基线更新/通过/新增失败、消失报告、缺工具跳过、坏配置。


噪声逐条归类见 `examples/self-check/classification.md`（74 条均为算法/脚本/工具/并行 API 共享形状，无确认同规则不同行为；若继续增长建议 exclude `src/divergence/algorithms/` 与 `scripts/` 助手）。
