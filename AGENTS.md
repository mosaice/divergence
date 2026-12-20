# AGENTS.md

给接手这个仓库的 agent 的硬规则。**先读 `docs/architecture.md` 与 `docs/protocol/*.md` 再动代码。**

## 这是什么

`divergence`（命令 `dv`）：找「同一条业务规则被多处各写一份」的代码，把候选交给材料包 +
模型/人判断，按提交存档并做两期对比。Python ≥ 3.9，零必需依赖。

```bash
PYTHONPATH=src python3 -m divergence --help
PYTHONPATH=src python3 -m unittest discover -s tests -t .     # 必须全绿
```

## 分层与入口（详见 docs/architecture.md）

- L0 内核：`protocol model layout config log indexfile jsonio langs`（不得依赖内部模块）
- L1 产出：`adapters/* layers/* typedecl merge profiles`
- L2 阶段：`bundle judge store diff render`
- L3 编排：`pipeline cli doctor __main__`

| 要加的东西 | 只改这里 |
|---|---|
| 新语言/索引器 | `adapters/<名>.py`（`@register`）+ 配置 `index.include/exclude`；需要类型识别就加 `profiles.py` 档案 |
| 新候选来源 | `layers/<名>.py`（`@register` 的类，`NAME/ORDER/TITLE/run(ctx)`） |
| 新模型服务 | 兼容 OpenAI `/chat/completions` 只改配置；否则改 `judge/provider.py` 的 `complete()` |
| 新报告格式 | `render.py` + `cli.cmd_report` 的 `--format` |
| 新配置项 | `config.DEFAULTS`（唯一来源） |
| 新命令 | `cli.build_parser()` + 薄 `cmd_*`；编排放 `pipeline.py` / `judge/run.py` |
| 改判断字段/状态 | `protocol.py` + `judge/__init__.py`（`validate`/`state_of`）+ 协议文档 + 测试 + 考虑 `SCHEMA_VERSION` |
| 改快照字段 | `store.py` + `docs/protocol/40-snapshot.md` + 测试 + 考虑 `SCHEMA_VERSION` |

## 不许做（测试会红）

1. 在 `protocol.py` 之外定义 `STATUSES / VERDICTS / CONSISTENTS / SEVERITIES / EXIT_* / SCHEMA_VERSION`。
2. 在 `config.py` 之外写 `DEFAULTS = {...}` 字面量；或读 `cfg.get("x.y")` 里不存在的键。
3. 让 `layers/adapters/typedecl/merge` 依赖 `store/judge/bundle/diff/render/pipeline/cli`；
   让 `judge` 依赖 `store/layers/adapters/bundle`；让 `store` 依赖 `diff/render/cli/pipeline`。
4. 在 `cli.py` 之外的源码里 `print()` / 直接写 `sys.stdout`/`sys.stderr`（进度用 `logger`）；
   在 `cli.py` 之外 `sys.exit`。
5. 在 `judge/provider.py` 之外引入 `urllib/socket/http/requests`。
6. 在 `layout.py` 之外硬编码 `.divergence` 路径。
7. 在 `profiles.py` 之外写**语言语法**正则/判断（SCIP 描述符语法是 SCIP 规范，可以）；
   也不要把项目路径特判写进核心（用 `index.include/exclude`）。
8. 让模型输出决定状态（`state_of` 是唯一入口）；或让 `evidence`/`diff_points` 的 `文件:行`
   跳到材料包窗口之外。
9. 用 `cid` 归属人工结论（只按 `key`）；在判断失效（`bundle_sha` 不符）时仍采信旧 AI 结论。
10. 把文档写反（如声称“阶段不共享内存”）：`docs/architecture.md` 说的是真相。

## 必须守的不变量

- 状态 = `state_of(ai, human)`；人工优先；人给了 `verdict` 后一致性只听人的。
- 判断绑定材料包：`bundle_sha` 不符 → `stale`，不参与状态。
- 人工结论按稳定 `key`（成员「文件:名字」，行号不参与）。
- 快照绑定 HEAD；不同则拒绝（`--force` 才写，标 `forced`）；快照清单按存档顺序。
- 快照不可变；协议/格式不兼容改动 → `protocol.SCHEMA_VERSION += 1`。
- 退出码：0 正常 / 1 有要处理 / 2 用法配置 / 3 缺工具 / 4 判断失败。

## 完成前

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -t .
```

改了约束/文档/协议 → 对应的 `tests/test_architecture.py`、协议文档、`docs/architecture.md`
一起改；提交信息写清原因。别为了让测试变绿去删测试，先确认规则是否该变。
