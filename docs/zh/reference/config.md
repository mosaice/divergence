# 配置参考（`divergence.json`）

`divergence.json` **完全是可选的**。只需写你想覆盖的那几项，其余全部继承内置默认值。

## 优先级

从高到低：

1. **命令行参数**（如 `--adapter`、`--index`、`--layers`、`--endpoint`、`--feedback`）
2. **环境变量**（`OPENAI_API_KEY`、`DV_LANG`、`DIVERGENCE_CONFIG`、`DIVERGENCE_TOOLCHAIN` / `DV_TOOLCHAIN`）
3. **配置文件**（`--config <file>` → `DIVERGENCE_CONFIG` → `<repo>/divergence.json`）
4. **内置默认值**

运行 `dv config show` 可查看当前加载的配置文件路径与全部生效值。所有配置段均开启严格校验（`deny_unknown_fields`）：拼错字段会直接以退出码 `2` 报错。

## 最小配方（只需 3–6 行）

=== "缩小扫描范围"

    默认 `index.include` 为 `[]`（扫描全部非排除文件）。仅在大型 monorepo 或需要额外排除目录时配置：

    ```json
    {
      "index": {
        "include": ["src/", "packages/core/"],
        "exclude": ["^/examples/", "^/fixtures/"]
      }
    }
    ```

=== "CI 调用 LLM 接口"

    ```json
    {
      "judge": {
        "endpoint": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "timeout_sec": 600
      }
    }
    ```

=== "团队共享静音账本"

    ```json
    {
      "ledger": {
        "feedback_path": ".divergence-feedback.jsonl"
      }
    }
    ```

## `divergence.json` ↔ 命令行参数 ↔ 环境变量

| 配置项 | `divergence.json` | 命令行覆盖 | 环境变量 | 影响口径指纹？ |
|---|---|---|---|---|
| 适配器 | `adapter.name` | `--adapter` | — | 否 |
| 现成索引路径 | `adapter.path` | `--index` | — | 否 |
| 工具链目录 | `adapter.toolchain` | — | `DIVERGENCE_TOOLCHAIN` / `DV_TOOLCHAIN` | 否 |
| Node 堆上限 | `adapter.node_heap_mb` | — | — | 否 |
| 源码口径 | `index.include` / `index.exclude` / `index.profile` | — | — | **是** |
| 候选层选择 | `layers` | `--layers` | — | **是** |
| 合并算法与参数 | `merge` | — | — | **是** |
| 材料包参数 | `bundle.context` / `member_lines` / `max_members` / `max_lines` / `types` | `--no-types` | — | **是** |
| 材料包数量上限 | `bundle.limit` | `--bundles` | — | 否 |
| 判断 API | `judge.endpoint` / `model` / `parallel` / `timeout_sec` / `retries` | `--endpoint` / `--model` / `--parallel` / `--timeout` / `--retries` | — | 否 |
| 判断密钥变量名 | `judge.api_key_env`（仅变量名） | — | `OPENAI_API_KEY`（默认） | 否 |
| 人工反馈账本 | `ledger.feedback_path` | `--feedback` | — | 否 |
| 输出语言 | — | `--lang <en\|zh>` | `DV_LANG` | 否 |

单次运行动作（`--changed`、`--files`、`--only`、`--force`、`--dry-run`、`--format`、`--work`、`--snapshot`、`--skip-index`）只写在命令行，不写入 `divergence.json`。

## 默认值速查

### `index`

- `include`：`[]`（保留全部非排除文件）
- `exclude`：
  `\.test\.`、`\.spec\.`、`/__tests__/`、`/e2e/`、`\.generated\.`、`\.d\.ts$`、`/node_modules/`、`/dist/`、`/target/`、`/build/`、`/__pycache__/`、`/\.venv/`、`/venv/`、`/vendor/`、`/site/`、`^/fixtures/`、`(^|/)test_[^/]+\.py$`、`_test\.(py|go|rs)$`、`\.test-support\.`
- `profile`：`"auto"`（`"auto"` / `"ts"` / `"py"` / `"rs"`）

### `adapter`

- `name`：`"auto"`（`"auto"` / `"scip-rust"` / `"scip-python"` / `"scip-typescript"` / `"prebuilt"`）
- `toolchain`：`""`
- `path`：`""`
- `node_heap_mb`：`8192`

### `bundle`

拥有者默认值：`context=15`、`member_lines=120`、`max_members=16`、`max_lines=900`、`types=true`、`limit=0`。

### `judge`

- `endpoint`：`""`
- `model`：`""`
- `api_key_env`：`"OPENAI_API_KEY"`（严禁在 JSON 里写密钥值）
- `parallel`：`4`
- `timeout_sec`：`120`（大材料包建议调至 `600`）
- `retries`：`1`

### `ledger`

- `feedback_path`：`""`（设置时必须为仓库内相对路径，禁止绝对路径、`~` 与符号链接逃逸）
