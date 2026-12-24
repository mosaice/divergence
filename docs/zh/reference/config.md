# 配置参考（`divergence.json`）

## 加载优先级

1. CLI 显式 `--config <file>`
2. 环境变量 `DIVERGENCE_CONFIG`
3. `<repo>/divergence.json`
4. 内置默认值

所有配置段均开启严格校验（`deny_unknown_fields`）：未知字段会立即以退出码 `2` 报错。

## 完整示例

```json
{
  "adapter": {
    "name": "auto",
    "toolchain": "",
    "path": "",
    "node_heap_mb": 8192
  },
  "index": {
    "include": ["src/", "scripts/"],
    "exclude": [
      "\\.test\\.",
      "\\.spec\\.",
      "/__tests__/",
      "/e2e/",
      "\\.generated\\.",
      "\\.d\\.ts$",
      "/node_modules/",
      "/dist/",
      "/target/",
      "\\.test-support\\."
    ],
    "profile": "auto"
  },
  "layers": [
    { "name": "samename" },
    { "name": "fieldset", "params": { "top": 2000 } }
  ],
  "merge": {
    "name": "overlap",
    "params": { "cross_layer_overlap_min": 0.5 }
  },
  "bundle": {
    "context": 15,
    "max_members": 16
  },
  "judge": {
    "endpoint": "https://api.openai.com/v1",
    "model": "gpt-4o-mini",
    "api_key_env": "OPENAI_API_KEY",
    "parallel": 4,
    "timeout_sec": 120,
    "retries": 1
  },
  "ledger": {
    "feedback_path": ""
  }
}
```

## 各配置段说明

### `adapter`（运营旋钮——不进口径指纹）

| 字段 | 默认值 | 说明 |
|---|---|---|
| `name` | `"auto"` | `"auto"`、`"scip-rust"`、`"scip-python"`、`"scip-typescript"` 或 `"prebuilt"` |
| `toolchain` | `""` | 追加到 `PATH` 最前的工具链目录（亦支持 `DIVERGENCE_TOOLCHAIN` / `DV_TOOLCHAIN`） |
| `path` | `""` | 现成 `index.scip` 的显式路径 |
| `node_heap_mb` | `8192` | JS/TS/Python 索引器的 Node 堆内存上限（MB） |

### `index`（进入口径指纹）

| 字段 | 默认值 | 说明 |
|---|---|---|
| `include` | `["src/", "scripts/"]` | 手写源码路径子串（为空表示保留全部） |
| `exclude` | 见示例 | 匹配 `/<归一化路径>` 的正则表达式列表 |
| `profile` | `"auto"` | 语言档案（`"auto"`、`"ts"`、`"py"`、`"rs"`） |

### `layers` 与 `merge`（进入口径指纹）

每项包含 `name`、可选 `version`（默认取当前版本）及可选 `params` 覆盖。参数清单见[算法、版本与参数](../contributing/algorithms.md)。

### `bundle`（除 `limit` 外进入口径指纹）

覆盖 `bundle.rs` 内置默认值（`context=15`、`member_lines=120`、`max_members=16`、`max_lines=900`、`types=true`、`limit=0`）。

### `judge`（运营旋钮——不进口径指纹）

| 字段 | 默认值 | 说明 |
|---|---|---|
| `endpoint` | `""` | 兼容 OpenAI 的基础地址（例如 `http://localhost:11434/v1`） |
| `model` | `""` | 发送给 `/chat/completions` 的模型名 |
| `api_key_env` | `"OPENAI_API_KEY"` | 存放 API 密钥的**环境变量名**（严禁把密钥写入 JSON） |
| `parallel` | `4` | 并发请求数 |
| `timeout_sec` | `120` | 单请求超时秒数（大材料包建议设为 `600`） |
| `retries` | `1` | HTTP 失败或校验不合格时的重试次数 |

### `ledger`

| 字段 | 默认值 | 说明 |
|---|---|---|
| `feedback_path` | `""` | 仓库内受 git 跟踪的 `feedback.jsonl` 相对路径（禁止绝对路径、`~` 与符号链接逃逸） |

## 环境变量

| 变量 | 用途 |
|---|---|
| `OPENAI_API_KEY` | `dv judge` 默认读取的密钥变量（可用 `judge.api_key_env` 修改） |
| `DV_LANG` | 输出语言覆盖（`en` 或 `zh`） |
| `DIVERGENCE_CONFIG` | 指定替代的 `divergence.json` 路径 |
| `DIVERGENCE_TOOLCHAIN` / `DV_TOOLCHAIN` | 额外工具链目录，用于定位 SCIP 索引器 |
