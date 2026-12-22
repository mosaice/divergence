# 可验证注入案例（actual / isPersistedPath）

真实仓库 `actualbudget/actual` 里已有两处完全相同的同体重复：
`packages/loot-core/src/platform/server/fs/fs.legacy.ts:58-64:isPersistedPath` 与
`packages/loot-core/src/platform/server/fs/fs.web.ts:35-41:isPersistedPath`。
在临时索引里复制 `fs.web.ts` 的实现到 `packages/loot-core/src/platform/server/fs/injected.ts`，
只改一个常量：`'/documents'` → `'/documents-v2'`（其余不变）。

- 注入后 merge 排序：**第 16 名**（共 1024 个候选，未进 top-10）
- 候选：`c009` / key `45e0640a43aee317` / layers `['fieldset', 'samename']` / score `0.775` / size `3`
- 证据：`fieldset:fields:customPersistedRoot;literals:str:/documents | samename:name:isPersistedPath;files:3`
- 成员：packages/loot-core/src/platform/server/fs/fs.legacy.ts:58-64:isPersistedPath; packages/loot-core/src/platform/server/fs/fs.web.ts:35-41:isPersistedPath; packages/loot-core/src/platform/server/fs/injected.ts:35-41:isPersistedPath
- 行为差异：输入 `'/documents/foo'` 时，原实现（fs.legacy / fs.web）返回 `true`；
  注入克隆因为根常量改成 `'/documents-v2'` 返回 `false`。

```diff
-    isUnderRoot(path, '/documents') ||
+    isUnderRoot(path, '/documents-v2') ||
```

复现方式：用 `scripts/synthetic_eval.py` 同样的 `_make_clone` 注入方式（copy 克隆 + 改一个常量），
或把上面文件复制进 actual 临时仓库后跑 `dv scan`；原始证据/候选 JSON 保存在
`injected-case.json`。注：这是「真实代码上的注入案例」，用于证明扫描与排序能找到并给出
可核对的文件:行与行为差异；不是仓库里原本已存在的不一致（6 个真实仓库的分层抽样仍未
确认到原生 `inconsistent`）。
