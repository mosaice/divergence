# divergence

> **止损点状态（2026-12）**：`divergence` 的定位是**候选队列 + 人工复核账本**，不再标榜 top-N 自动发现器。
> 6 个真实仓库（`examples/real/`，`fieldset@4` + `overlap@5`）结果：saleor 854 候选 / 49.89s、
> oscar 605 / 7.76s、pandera 489 / 13.05s、actual 1024 / 12.64s、keystone 236 / 65.81s、
> refine 500 / 79.39s（含索引的全量扫描）。**正式 top-10 precision = 13/60 = 21.67%**
> （6 仓 top-10 共 60 条，两个互不通气 pi 会话独立双标 + 仲裁，标签覆盖率 **60/60 = 100%**；
> 95% Wilson CI 13.12%–33.62%，上界 33.62%；分仓：saleor 2/10、oscar 1/10、pandera 4/10、
> actual 4/10、keystone 1/10、refine 1/10）。独立双标 50 条样本发现 **1/50 inconsistent**
> （`actual c075 getSyncError`，rank **75/1024**，未进 top-10）。历史修复基准（N=20）：found 11/20，
> **recall@10 = 0.10**，recall@25/50 = 0.25，median rank 55（目标 ≥0.5 / ≤30 未达）。
> **judge 参照结论**（magpie `group/standard`，端点 `127.0.0.1:3425/v1`，冻结 prompt
> `prompt_sha=2c2b6a46…`，106/106 通过 validate）：在 top-10 区域可作**一筛 / 待复核入口**——
> inconsistent **precision 75.0% / recall 92.3%**，三分类一致 46/60=76.7%、kappa 0.649
> （fork 二分类 precision 73.3% / recall 97.1%）；在负样本为主的独立 50 样本上**过度判 fork**
> （fork precision **29.6%** / recall 100%，三分类 kappa 0.253，8 个 inconsistent FP）。
> c075 正确判 `fork/no/high` 且 3 条 `diff_points`。**不是终审**，高置信 fork 仍须人工复核；
> 不能宣称高精度。详见 `examples/real/consistency/judge_calib/`；旧单 agent 标签（0/720、
> top-50 0/300）已降级 legacy，不作可信基线。
>
> **未验证项**：(1) `fieldset` top-2000 配对截断未验证；(2) 独立双标是两个 agent 会话，
> **不是 human double-blind**；(3) c075 仍未进 top-10。（judge 参照结论是 agent-judge 对
> agent 仲裁标签，不是人工 ground truth。）`examples/edge` 只证明能力边界；
> `examples/real/` 是可复现评估数据；`dv demo`（examples/shop）是离线已确认分叉完整链路
> （scan → 材料包 → canned 判断 → 报告）。v1 兼容已按 owner 要求删除，无回退。
> **Round 1 排序实验 — 已止损（2026-12-22）**：数据/记录在
> `examples/real/historical/experiments/2026-12-22-r1/` + `split.json`；opt-in 实验代码
> **不在 main**，只保留在已关闭 PR #10 的分支 `exp/rank-r1`
> （https://github.com/mosaice/divergence/pull/10）作为代码存根。结果：**found_any 18/20**
> （P1 `name_sim@2` 把召回打上去）、**recall@10 0.10**、**median 241**、**c075 rank 135**；
> dev 上 `literal_sim_weight=0.10` 有效（R@10 0.20 / median 33）但 test 上 R@10=0 → 过拟合迹象；
> tier 弱惩罚与 name_mix 在 dev 上为负。最终诊断：**召回已基本解决，瓶颈在排序
> （name_sim-only 候选被 hard tier 压到 rank 200–1300；literal_sim / top 截断 / tier 三种消融
> 都没有可泛化收益：dev 有效、test 归零）。排序优化到此停止，定位保持「候选队列 + 人工复核账本」。**


**找出同一条业务规则被多处各写一份的地方——在副本已经分道之前。**

[English](README.md) · [MIT 许可](LICENSE)

## 它解决什么问题

一条业务规则很难只活在一个地方：会被复制、改名、重写——而现在其中一半还是 AI 生成的。
每一份单独看都对；只有同一个输入算出不同结果时，分道才暴露出来。
linter / 类型检查看不见它：每个文件都合法。让 AI 读单文件也看不见：一个文件里没有任何线索说明别处还有副本。
`divergence` 用确定性的方式找出候选重复，把**一份自包含的证据材料包**交给模型（或人）判断，
并把结论按提交存成快照，用来追踪漂移。

[`examples/shop`](examples/shop) 里的真实例子——同一条税额计算被写了三遍：

```ts
// src/rules/cart.ts                          // src/rules/checkout.ts
return Math.round(base * (region === "CN"    return Math.round(base * (region === "CN"
  ? 0.13 : 0.08));                             ? 0.13 : 0.13));   // ← 美国税率不一致
```

`subtotal=100, region=US` 时，cart/invoice 算出 **8**，checkout 算出 **13**。没有任何测试会红，但结账页多收 5 块。

## 三条命令

```bash
pip install -e .        # Python >= 3.9，零必需依赖
dv demo                 # 全程离线：不需要 Node / SCIP / 模型 API Key
dv demo --keep ./demo-out   # 保留演示仓库：cd demo-out && dv report --format md
```

## 输出长什么样

```text
examples/shop：同一条「税额计算」写在 3 个文件里
  src/rules/cart.ts:6      非 CN 地区 -> 8%
  src/rules/invoice.ts:6   与 cart 一致
  src/rules/checkout.ts:6  非 CN 地区 -> 13%   <- 已经分道

1) scan（prebuilt 索引，不走 Node/SCIP）  -> 候选 1 组、材料包 1 份
2) judge（canned 回复，仍过同一套 validate）-> 状态：要处理
3) snapshot -> 20261220-xxxxxxxx
4) report ->
快照 20261220-xxxxxxxx
提交 xxxxxxxx  demo: shop example
候选 1：要处理 1

## 要处理（1）
  - [要处理] US 税率在三处实现里不一致  66e3d6b2744b15fd
      impact: subtotal=100、region=US 时 cart/invoice 算出 8，checkout 算出 13
      差异: subtotal=100, region=US → src/rules/cart.ts:6=8 / src/rules/checkout.ts:6=13
      src/rules/cart.ts:3-7:cartTax
      src/rules/checkout.ts:3-7:checkoutTax
      src/rules/invoice.ts:3-7:invoiceTax

5) v2 能力边界（examples/edge，离线）
   同文件配对=True  字面量差异=True  hex/科学计数=True  私有字段=True  正则不吞行=True
   complete-link 不串链=True  merge 分层截断=True（省略 1 个成员）  name_sim 线索=2 组
```

在真实仓库里流程一样，只是判断步骤换成真的模型：

```bash
dv scan                                  # SCIP 索引 → 版本化候选算法 → 材料包
dv judge --endpoint http://localhost:11434/v1 --model qwen2.5-coder:7b
dv snapshot && dv report --format md     # 按提交冻结；用 dv diff 对比任意两期
```

（`dv doctor` 检查工具链；任何 SCIP JSON 都能用 `dv scan --index file.json` 喂进来，非 TS 语言只需换 indexer；`dv bench` 离线度量候选算法召回；`dv eval --labels file.jsonl` 用真实标注度量快照精度。）

## 为什么这样设计

AI 生成代码的速度已经超过人能逐行审核的速度。它带来的主要失败模式不是语法错误，而是**看起来合理的分裂**：
同一条规则被实现五遍，每一份局部都说得通，却已经在边界上互相矛盾。

- **机器只做确定的事**：SCIP 建索引、版本化的纯函数候选算法（`samename`、`fieldset`）出候选、merge、拼材料包、算状态、存快照、对比。
- **模型只判断，且只读材料包**：一个候选 = 一份 Markdown（带行号的源码片段、类型定义、为什么被标出）；不让它读仓库，输出固定 JSON，格式与证据行号由脚本校验——**状态永远不由模型给**。
- **每个结论都可追溯**：候选身份是稳定 `key`（成员「文件:名字」集合）；判断绑定材料包 hash（`bundle_sha`），代码一变旧判断自动失效而不是静默复用；快照按提交不可变。
- **人永远能覆盖**：`dv verdict <cid|key>` 按稳定 `key` 归属，进入下一期快照，优先于 AI。
- **为演进设计**：算法与 merge 按 `name@version` 注册并带 `impl_sha` 指纹；版本/参数一变，`dv diff` 的可比性检查就会明说——不会悄悄混用两套标准。

更多：[架构与约束](docs/architecture.md) · [算法契约/版本/bench](docs/algorithm.md) · [判断协议](docs/protocol/30-judge.md) · [agent 规则](AGENTS.md) · [质量门禁](docs/workflow.md) · [Python 自检](docs/self-check.md)

## 局限

- **TS/JS 优先**：目前只实测了 `scip-typescript`；其它 SCIP indexer 走 `prebuilt` 理论上可用，但尚未验证。
- **候选是高召回，不是事实**：`samename` 抓不到改名副本；`fieldset` 抓不到不读字段的规则；阈值（`top`、`max_group`、`cross_layer_overlap_min` 等）会截掉低分候选。误报由判断层用 `shared-shape` / `unrelated` 过滤。
- **AI 判断只是建议**：可能判错；`待复核` / `要处理` 是待你确认的状态，不是 bug 的证明。真实 PR 统计出来之前，AI review 保持 shadow。
- **基准还小**：`dv bench` 用植入的 `copy`/`rename` 克隆，reviewer 回归集只有 6 条合成用例——用于回归，不代表真实世界召回。
- **不自动修复**：它只报告分道；修复仍由人/agent 完成。
- **不做旧格式兼容**：格式带版本（`protocol.VERSIONS`），结构变了直接升版本，不迁移旧数据。

## 质量门禁（全部免费、零依赖）

- **pre-commit hook**：暂存 `.py` 编译 + 架构 fitness + 护栏 mutation + 不变量编号校验（约 1 秒）。
- **`sh scripts/ci.sh`**：按改动路径自动分级（`fast` / `full` / `deep`）；`deep` 跑全部单测、CLI smoke、bench smoke，工具可用时还会跑 Python 自检。
- **Python 自检**（`python3 scripts/self_check.py`）：用 `scip-python` 索引本仓库→找候选→与基线对比；由 CI 的 `self-check` job 与 `deep` 层执行，见 [`docs/self-check.md`](docs/self-check.md)。
- **CI（GitHub Actions）**：Python 3.9 / 3.12 / 3.13 跑同一入口；PR 可选 AI review（shadow）。
- **规则唯一来源**：`AGENTS.md` + `docs/architecture.md` + `tests/test_architecture.py`（有 mutation 测试证明每条规则真会红）。

详见 [`docs/workflow.md`](docs/workflow.md)。

## 许可

[MIT](LICENSE) © 2026 mosaice
