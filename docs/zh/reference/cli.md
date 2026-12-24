# CLI 命令参考

所有命令均支持 `--help` / `-h` 以及 `--flag=value` 写法。

## 全局参数

| 参数 | 环境变量 | 说明 |
|---|---|---|
| `--lang <en\|zh>` | `DV_LANG` | 覆盖输出语言（未设置时从 `LC_ALL` / `LC_MESSAGES` / `LANG` 自动推断） |
| `--version` | — | 打印版本号并退出 |
| `--help` | — | 打印帮助信息并退出 |

## 退出码

| 退出码 | 名称 | 含义 |
|---|---|---|
| `0` | `OK` | 执行成功，无 `要处理` 项 |
| `1` | `FINDINGS` | 执行成功，至少存在一条 `要处理` 候选 |
| `2` | `USAGE` | 参数错误、配置校验失败、未知字段或算法契约违例 |
| `3` | `MISSING` | 缺少外部工具（例如 SCIP 索引器） |
| `4` | `JUDGE_FAIL` | 模型端点调用失败或重试后返回仍不合规 |

## 只读保障

以下命令绝不会创建 `.divergence/` 或修改仓库文件（`dv bench --out` 除外）：
`report`、`diff`、`eval`、`config show`、`layers`、`adapters`、`doctor`。

## 子命令

### `dv scan`

构建或加载二进制 `.scip` 索引，执行候选层与合并，生成自包含材料包。

```sh
dv scan [--repo <dir>] [--index <path.scip|dir>]
        [--adapter <auto|scip-rust|scip-python|scip-typescript|prebuilt>]
        [--skip-index] [--config <file>] [--out <dir>]
        [--layers <samename,fieldset,ast_shape>] [--bundles <N>]
        [--no-types] [--quiet] [--json]
```

### `dv judge`

严格基于材料包调用兼容 OpenAI `/chat/completions` 接口进行判断。

```sh
dv judge [--repo <dir>] [--config <file>] [--feedback <path>]
         [--endpoint <url>] [--model <name>] [--only <c001,key>]
         [--changed <ref>] [--files <a,b>] [--parallel <N>]
         [--timeout <sec>] [--retries <N>] [--force] [--dry-run]
         [--quiet] [--json]
```

密钥仅从 `judge.api_key_env` 指定的环境变量读取（默认 `OPENAI_API_KEY`）。

### `dv verdict`

在追加式 `feedback.jsonl` 账本中记录或撤销人工结论。

```sh
dv verdict <cid|key> [--repo <dir>] [--config <file>] [--feedback <path>]
           [--verdict <fork|shared-shape|unrelated|unsure>]
           [--consistent <yes|no|unknown>] [--severity <high|medium|low>]
           [--note <text>] [--author <name>] [--clear] [--json]
```

### `dv snapshot`

将当前工作状态冻结至 `.divergence/snapshots/<YYYYMMDD>-<commit>/`。若扫描提交与 `HEAD` 不一致，默认拒绝（需 `--force`）。

```sh
dv snapshot [--repo <dir>] [--config <file>] [--feedback <path>] [--force] [--json]
```

### `dv diff`

按快照名或提交前缀对比任意两期已存档快照。配对前先做可比性校验。

```sh
dv diff <A> <B> [--repo <dir>] [--config <file>] [--feedback <path>]
        [--match-overlap-min <f>] [--format <text|md|json>]
```

选项可放在两个位置参数之前或之后。

### `dv report`

渲染快照或工作区（`--work`）的五态报告。配合 `--changed` 与 `--format pr-md` 生成紧凑 PR 评论。

```sh
dv report [--repo <dir>] [--config <file>] [--feedback <path>]
          [--snapshot <name> | --work] [--changed <ref>] [--files <a,b>]
          [--baseline <ref>] [--format <text|md|json|pr-md>]
```

### `dv config show`

打印生效配置、口径指纹、算法版本与关键路径。

```console
$ dv config show
fingerprint: b73c78736a38
layers: samename@1 (ed6208bbfd87), fieldset@7 (015bed1bd34c)
merge: overlap@7 (d98e5ca73a60)
index.profile: auto
adapter.name: auto
index.include: ["src/", "scripts/"]
judge: endpoint=- model=-
ledger.feedback_path: (default)
```

### `dv layers`

列出已注册的候选层与合并算法及其版本与修订号。

```console
$ dv layers
[layer] samename@1 (ed6208bbfd87) — 同名顶层定义（跨文件）
[layer] fieldset@7 (015bed1bd34c) — 同字段 + 字面量 + AST 规则门控 + SCIP 继承软信号
[layer] ast_shape@1 (4577d1a51abe) — 归一化 AST 2-gram 结构骨架（opt-in，抗全改名）
[merge] overlap@7 (d98e5ca73a60) — cluster 级 complete-link 跨层合并（Jaccard）
```

### `dv adapters`

显示可用的 SCIP 索引适配器与探测到的工具版本。

```console
$ dv adapters
scip-typescript  OK      scip-typescript=0.6.2  — TS/JS 索引器（直接产出 index.scip）
scip-python      OK      scip-python=0.6.8  — Python 索引器（直接产出 index.scip）
scip-rust        OK      rust-analyzer=rust-analyzer 1.100.1 (20ddd0171 2026-11-25)  — Rust 索引器（rust-analyzer scip）
prebuilt         MISSING 找不到 ./index.scip  — 复用现成二进制 index.scip
```

### `dv doctor`

检查配置、`git`、内置 `tree-sitter`、仓库状态与 SCIP 索引器（缺失时直接给出安装命令）。

### `dv eval`

对照 `labels.jsonl` 计算快照精度（支持 `--second-labels` 计算一致率与 Cohen's κ）。

```sh
dv eval [--repo <dir>] [--config <file>] [--snapshot <name>]
        [--labels <path>] [--second-labels <path>] [--json]
```

### `dv bench`

针对二进制 `.scip` 索引运行离线半合成克隆召回回归基准。

```sh
dv bench [--repo <dir>] [--config <file>] [--index <path.scip>]
         [--layers <l1,l2>] [--clones <N>] [--seed <N>]
         [--out <file>] [--json]
```
