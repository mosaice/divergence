# 质量门禁流程（workflow）

一份**本地免费运行**的分层门禁说明：编辑期拦截 → CI 静态门禁 → AI 语义层评审 →
执行验证 → 人工门禁，外加贯穿的规则编号追溯、护栏自测与 reviewer 回归集。

原则：**确定性规则左移并做成硬阻断；LLM 只做语义层建议；规则只有一个来源；
每条规则都要标清楚它在哪被执行。** 本仓库自身的 L0–L5 门禁同样遵循「确定性外壳 + 受限 AI 槽位」的 Harness 分层：确定性检查守住硬边界，LLM 只放在带幻觉过滤的语义 shadow 槽位里。

| 层 | 位置 | 阻断性 | 成本 |
|---|---|---|---|
| L0 编辑/提交期 hook | `.githooks/pre-commit`（+ `.githooks/pre-push` 禁推 main） | 硬阻断（`SKIP_HOOKS=1` / `ALLOW_PUSH_MAIN=1` 紧急跳过） | 秒级，本地免费 |
| L1 CI 静态门禁 | `scripts/ci.sh` → `scripts/gate.py` + `.github/workflows/ci.yml` | 硬阻断，按风险分级 fast/full/deep | 免费（GitHub Actions 公开仓库） |
| L2 AI review | `scripts/ai_review.py` + `.github/workflows/ai-review.yml` | 默认 shadow（只评论不拦）；`--block` 才拦 | 免费：本地 Ollama 或免费额度端点 |
| L3 执行验证 | `scripts/gate.py` 的 full 层（`unittest discover` + cli smoke） | 硬阻断 | 免费 |
| L4 人工门禁 | `.github/pull_request_template.md` + 分支保护 / CODEOWNERS（按团队补） | 人工 | — |
| L5 度量与回归 | `tests/test_guardrails.py`、`tests/test_invariants.py`、`scripts/review_eval.py` | 进 CI | 免费 |

## 1. 一次性启用

```bash
git config core.hooksPath .githooks   # 启用 L0：pre-commit + pre-push
sh scripts/ci.sh                      # 自动分级跑 L1（与 CI 同一入口）
```

入 CI 只需要 `.github/workflows/ci.yml`（已带）。`ai-review.yml` 不配端点会自动跳过。

## 2. 各层做什么

### L0 `.githooks/`
- `pre-commit`：暂存 `.py` 跑 `py_compile`；跑 `tests.test_architecture` +
  `tests.test_guardrails` + `tests.test_invariants`（架构分层/单一来源/护栏自测/规则编号，
  秒级）；若暂存了 `rust/` 下文件，额外跑 `cargo fmt --check` 与 `cargo clippy --all-targets --locked -- -D warnings`。
  规则不在 hook 里重写：**唯一来源是 `tests/test_architecture.py` + `AGENTS.md`**。
- `pre-push`：禁止直接推送 `refs/heads/main|master`（走功能分支 + PR）。
- 紧急跳过：`SKIP_HOOKS=1 git commit ...` / `ALLOW_PUSH_MAIN=1 git push ...`
  （PR 模板要求写明原因）。

### L1 `scripts/ci.sh` → `scripts/gate.py`（风险分级）
`scripts/ci.sh` 只是 `gate.py` 的壳；本地与 CI 都走这一份：

| tier | 触发条件 | 内容 |
|---|---|---|
| `fast` | 只改文档（`docs/`、`*.md`） | `compileall` + 架构 fitness + 护栏自测 + 规则编号一致性 |
| `full` | 默认（常规改动 / 判断不了改动范围） | fast + `unittest discover` 全部单测 + `dv --help` smoke |
| `deep` | 改到高风险路径（核心模块 `protocol.py` `config.py` `store.py` `settings.py` `pipeline.py` `cli.py` `bundle.py` `diff.py` `render.py` `profiles.py` `model.py` `eval.py` `layout.py` `params.py` `indexfile.py` `jsonio.py` `scipdesc.py` `files.py` `langs.py` `dataset.py` `typedecl.py` `adapters/` `judge/` `algorithms/`，以及规则/护栏/CI：`AGENTS.md` `docs/architecture.md` `.github/workflows/` `.githooks/` `examples/self-check/` `tests/test_*.py` `scripts/*.py` `scripts/ci.sh` `scripts/review_eval_cases.jsonl`） | full + `dv bench` 离线 smoke + `self_check.py`（工具缺失时跳过：`--allow-missing`）+ 配了 AI review 端点时 `review_eval.py` |

```bash
python3 scripts/gate.py --changed-from origin/main   # 自动判断（默认 --changed-from HEAD）
python3 scripts/gate.py --force deep                 # 手动跑满
```

CI（`.github/workflows/ci.yml`）有四个 job：
- `gate`：Python 3.9 / 3.12 / 3.13 矩阵，PR 按 `origin/<base>` 自动分级；push 强制 `deep`；
- `lint`：Python 3.12 下跑 `ruff check src tests scripts` 与 `basedpyright`（Python 算法验证台，`pyproject.toml` 锁定 `py39` / `pythonVersion = "3.9"` 与 `basic` 模式）；
- `self-check`：通过 pnpm 安装 `@sourcegraph/scip-python@0.6.8` 与钉死版本的 Tree-sitter，
  直接产出二进制 `index.scip` 跑 `python3 scripts/self_check.py --quiet`（与 `examples/self-check/baseline.json` 对比）；
- `rust`：改动涉及 `rust/`、`src/divergence/spec/`、`tests/fixtures/`、`examples/shop/` 或 `ci.yml` 时跑 `cargo fmt --check`、`cargo clippy --all-targets --locked -- -D warnings` 与 `cargo test --locked`。

### L2 `scripts/ai_review.py`（AI 语义层，免费）
只做 LLM 擅长的语义层（架构符合性、意图、重复实现、边界/错误处理），不重复 CI 已兜底的
确定性检查。规则来自仓库里的 `AGENTS.md` + `docs/architecture.md`（外置、随代码版本化）。

```bash
python3 scripts/ai_review.py --dry-run           # 离线只看 prompt（不联网、不需要端点）

# 接本地 Ollama（完全免费）
AI_REVIEW_BASE_URL=http://localhost:11434/v1 AI_REVIEW_MODEL=qwen2.5-coder:7b \
  python3 scripts/ai_review.py --out review.md

# 任何 OpenAI 兼容端点（各家免费额度同理，只从环境变量读密钥）
AI_REVIEW_BASE_URL=... AI_REVIEW_MODEL=... AI_REVIEW_API_KEY=... \
  python3 scripts/ai_review.py --base origin/main --head HEAD --out review.md

python3 scripts/ai_review.py --block             # 升级成阻断（shadow 跑够、看过采纳率后再做）
```

- 输出严格 JSON：`{"findings":[{file,line,severity(blocking|should-fix|nit),confidence,rule,message}]}`；
  先对 diff/规范做密钥脱敏，再按 `--min-confidence`（默认 0.6）过滤、按级别+置信度排序、
  限 `--max-findings`（默认 20）。**指向本次 diff 之外文件的发现视为模型幻觉，直接丢弃**
  （计入 `meta.unknown_file`）。
- 本地工作区模式（不给 `--head`）的 diff 同时包含已跟踪改动与**未跟踪的新文件**；
  PR 模式用 `--base origin/<base> --head HEAD`（合并基 diff）。
- `ai-review.yml` 保持 `on: pull_request` 并额外检出 `base.sha` 到 `.base`，使用
  `PYTHONPATH=.base/src python3 .base/scripts/ai_review.py --guidelines-repo .base` 运行，避免 PR 分支篡改评审脚本或规范；
  PR 评论步骤带 `continue-on-error`，默认 shadow 只评论不拦。
- 输出经 `redact()` 脱敏并转义 Markdown/HTML；diff 动态围栏防逃逸；`diff_files` 为空时不再绕过幻觉过滤。
- 调用模型只对超时/连接错/5xx 重试（默认 `--retries 1`）；HTTP 4xx（密钥/参数/模型错）直接失败。
- 退出码：0 正常（shadow 下有发现也是 0）/ 1 加 `--block` 且有 blocking / 2 用法 /
  3 缺端点或模型 / 4 调用或解析失败。`ai-review.yml` 把 Markdown 评论发到 PR 并上传 artifact，
  未配置 `AI_REVIEW_BASE_URL`/`AI_REVIEW_MODEL` 时整步跳过。
- 密钥只走环境变量：本地 `AI_REVIEW_API_KEY`；CI 用 Secrets。

### L2.5 `.github/workflows/divergence-pr.yml`（PR 增量一致性审计，默认 shadow）

改动命中 `src/**` 或 `scripts/**` 时运行：全仓 `scip-python` 直接产出二进制 `index.scip` 扫描（CI 中同步安装钉死版本的 `tree-sitter` 依赖）→ 按 `git diff origin/<base>...HEAD` 行区间锚定候选 →（同仓 PR 且配置了 `DV_JUDGE_ENDPOINT`/`DV_JUDGE_MODEL` 或复用 `AI_REVIEW_BASE_URL`/`AI_REVIEW_MODEL` 时）只对命中候选跑 `dv judge --changed` → 输出 `dv report --changed --format pr-md` 并在 PR 上创建/更新同一条 sticky 评论（`<!-- divergence-pr-audit -->`）。未配置模型端点时自动跳过 judge，仅输出按强信号排序的跨文件怀疑清单；全程 `continue-on-error: true` 不拦合入。

### L4 人工门禁
- PR 模板（`.github/pull_request_template.md`）要求：`scripts/ci.sh` 绿、列出影响的不变量
  `INV-n`、约束/文档同步、规则有反例、逐条处理 AI review 评论、说明是否用过
  `SKIP_HOOKS=1` / `ALLOW_PUSH_MAIN=1`、**未实际运行的验证必须标 `unverified` 并写原因**。
- 建议在托管平台开分支保护：CI 必过 + 至少 1 人 approve；高危目录加 CODEOWNERS 强制指定人审。

### L5 度量与回归
- **护栏自测** `tests/test_guardrails.py`：把 `src/`、`docs/`、`README.md`、`AGENTS.md`
  拷到临时目录，逐条注入违规，断言对应 fitness 测试失败且错误信息指向规则；
  `test_every_fitness_rule_has_mutation_case` 保证 `test_architecture` 里**每条规则**都有
  注入用例（本仓库的 mutation gate）。
- **规则编号与执行点** `tests/test_invariants.py`：`AGENTS.md` 每条不变量带
  `INV-n` + `[hook]/[ci]/[review]/[human]`；测试校验编号不重不漏、标 `[hook]/[ci]`
  的必须有真实存在的测试（且测试体里至少有一条断言）、标 `[hook]` 的必须真的由
  `pre-commit` 运行。这是**编号/存在性/断言存在**的追溯，不替代语义审查。
- **reviewer 回归集** `scripts/review_eval.py`：样本在 `scripts/review_eval_cases.jsonl`
  （带已知问题的 diff + 预期关键词，和无问题的 diff；当前 6 条合成用例）。量 `recall`、
  `false_positives`、`s/case`。**样本为合成用例，只验证工具链与回归提示；在补充真实 PR 样本前，
  `--min-recall` 不应作为阻断门禁。**
  ```bash
  AI_REVIEW_BASE_URL=... AI_REVIEW_MODEL=... python3 scripts/review_eval.py --json
  python3 scripts/review_eval.py --min-recall 0.8   # 当门禁用
  ```
- 运营指标（团队看板记录）：AI 评论采纳率、误报率、严重问题逃逸率、CI 红灯率、返工率。
  shadow 期先看采纳率再决定是否 `--block`。

## 3. 加/改规则的流程

1. 规则写进 `AGENTS.md`（给人/agent 看）+ `docs/architecture.md`（行为说明），
   并给出 `INV-n` 与执行点标签。
2. 在 `tests/test_architecture.py` 加会失败的断言（护栏）。
3. 在 `tests/test_guardrails.py` 加一条注入用例（证明护栏会红）。
4. 在 `tests/test_invariants.py` 的 `REGISTRY` 里登记执行它的测试 id。
5. 跑 `sh scripts/ci.sh`；提交信息写清原因。

不要在 `.githooks/`、`scripts/` 里重写一套规则检查——脚本只调用测试，规则唯一来源在测试与文档。
