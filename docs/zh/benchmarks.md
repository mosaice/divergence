# 实测效果与能力边界

一句话预期：`dv` 是帮你**缩小人工或 Coding Agent 排查范围的分诊工具**，不是零误报的自动拦截器。在真实开源项目里，排名前 10 的结果中大约有 **1/5 是已经写岔的同一条规则**，约 1/3 是目前结果还一致的重复实现，其余是刚好长得像、但各自独立的正常代码——用 `dv verdict` 标记一次就能静音。

## 你在日常使用中会看到什么

| 场景 | 实际表现 | 建议做法 |
|---|---|---|
| **前 10 条里的真分叉** | 平均每 10 条里约 2 条是确实算错或写岔的同一条规则 | 优先看带数字差异（`[numeric_diff]`）或结构高度相似标记的条目，配合 `REVIEW.md` 让 Coding Agent 或人确认 |
| **同规则但目前一致** | 约 1/3 属于「多处各写一份、现在结果还对得上」 | 知道风险即可；以后改动相关文件时 PR 审计会自动提醒 |
| **长得像但无关（误报）** | 剩余条目多为不同类型或不同渠道各自的正常实现 | 跑一次 `dv verdict <key> --verdict unrelated --note "..."`（若配置并提交了 `ledger.feedback_path`，后续 PR 也会自动静音） |
| **搭配可选 AI 初筛** | 在前 10 条里能筛出绝大多数真分叉（召回 92%+），但面对大量无关代码时偏敏感 | 把 AI 当作初筛队列，不要直接替代人工拍板 |

## 它擅长抓什么 vs 抓不到什么

**擅长抓：**

- **跨文件改名后的同规则副本**：只要两处读写相同的字段、枚举值或数值常量（例如 `0.13` vs `0.08`），默认扫描就能抓到。
- **散落各处的同名函数**：比如多个模块里都有 `calc_tax`、`calculate_fee`，默认扫描会直接配对。
- **变量名全改了、但结构几乎一样的较长代码**：如果 `if/else` 等控制流骨架相同，开启可选的 `ast_shape` 就能抓到。

**抓不到 / 已知局限：**

- **很短的单行表达式**：例如两处分别写 `x * 0.13` 和 `x * 0.15`，没有共同的字段名或足够的分支结构，静态线索太少，不会强行报出来。
- **既改了名字又很短的副本**：名字不同、代码又短，而且共享的字段或常量很少时，可能会漏报。
- **跨行拼接字符串或复杂宏展开**：扫描按轻量级行级规则提取字面量，不会执行代码或展开复杂宏。
- **排序仍有天花板**：真实分叉如果共享的常量很少，有时会被大片相似的业务接口挤到靠后位置（历史修复回测里排在第 55 名左右）。
- **不自动改代码、不迁移旧快照**：格式升级时会直接提高版本号，避免把新旧两套口径混在一起对比。

## 如何自己验证效果

- **看召回有没有退化**：运行 `dv bench --repo . --index index.scip`（纯本地、固定种子，会植入 5 类变异副本测试召回率）。
- **看真实准确率**：人工标少量候选后运行 `dv eval --snapshot <name> --labels labels.jsonl`。

<a id="bun-case-study"></a>

## 真实开源项目实测

下面列出的都是真实开源项目里的静态代码对比结果；差异是不是刻意设计，需要由原项目维护者判断。

| 项目 | 扫描规模 | 耗时与内存 | 前 10 条结果 |
|---|---|---|---|
| [oven-sh/bun](https://github.com/oven-sh/bun/tree/f4d77acea0cafb126149762d7b155707ac7d99ec) `@ f4d77acea`（Rust，全量 `src/`） | 约 10.9 万个函数（4,004 个文件） | **约 4 秒** / 570 MB | 前 10 条里 **7 条是真重复**，其中 **3 条已经写岔**，**0 条纯误报** |
| [honojs/hono](https://github.com/honojs/hono/tree/v5.0.5) `@ v5.0.5`（`10314ab3b`，TypeScript Web 框架） | 591 个函数（280 个文件） | **0.1 秒** / 24 MB | 前 10 条里 **7 条是真重复**，其中 **2 条已经写岔**，**0 条纯误报** |
| [facebook/react](https://github.com/facebook/react/tree/v19.3.1/compiler/packages/babel-plugin-react-compiler) `@ v19.3.1`（`61aa00df8`，`babel-plugin-react-compiler`，TS） | 1,049 个函数（136 个文件） | **0.2 秒** / 62 MB | 前 10 条里找出 **2 处逻辑不一致** |

注：以上数据均由 `dv v0.4.3` 在对应提交/标签快照上实测得到。对于 `bun` 这样的大型 Rust 仓库，一次性的 `rust-analyzer scip` 索引构建大约需要 4 分 21 秒、内存约 5.6 GB（生成 412 MB 的 `.scip` 文件）；索引建好后，`dv` 扫全仓只需约 4 秒，如果只扫核心业务模块只需约 1.7 秒。

### 6 个容易看懂的真实案例

1. **Bun — 查找测试文件的过滤规则不一致**（`find_programs`，全量第 1 条）
   三个测试辅助模块都复制了同一段遍历目录的函数，其中 `bind` 里的版本多了一项排除另一类声明文件的检查（[`src/sema/bind/source_tests/support/mod.rs:202-227`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/sema/bind/source_tests/support/mod.rs#L202-L227)），另两处没有（[`src/sema/file_analysis/source_tests/support/mod.rs:281-305`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/sema/file_analysis/source_tests/support/mod.rs#L281-L305)、[`src/sema/parser/tests/tree_support/mod.rs:123-147`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/sema/parser/tests/tree_support/mod.rs#L123-L147)）。

2. **Bun — 对象属性名 `__proto__` 的特殊处理漏了一处**（`lower_object_property_key`，全量第 2 条）
   两处都在处理 JS 对象属性名转换，一处专门排除了计算属性 `["__proto__"]`（[`src/react_compiler/lowering/build_hir/helpers.rs:1158-1192`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/react_compiler/lowering/build_hir/helpers.rs#L1158-L1192)），另一处没加这个保护，而且对普通字符串的归类方式也不同（[`src/react_compiler/lowering/build_hir/function.rs:355-410`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/react_compiler/lowering/build_hir/function.rs#L355-L410)）。

3. **Bun — 两份 HTML 标签白名单数量对不上**（`HTML_TAGS` vs `HTML_TAG`，全量第 9 条）
   格式化器和 linter 各自维护了一份 HTML 标签表，一份 151 个（多了 `fencedframe`、`geolocation`、`selectedcontent`，[`src/format/html/data.rs:455-608`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/format/html/data.rs#L455-L608)），一份 149 个（含 `element`，[`src/lint/react/a11y.rs:29-179`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/lint/react/a11y.rs#L29-L179)）。

4. **Bun — 安装包兜底命名逻辑在两处写岔了**（核心模块第 6 条）
   下载依赖和解压压缩包各自写了一遍「从 URL 里截取包名」的逻辑——一处支持任意协议并回退为 `unnamed-package`（[`src/install/dependency.rs:551-568`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/install/dependency.rs#L551-L568)），另一处只认 `http`/`https`、安全校验规则不同，且回退为 `package`（[`src/install/extract_tarball.rs:175-219`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/install/extract_tarball.rs#L175-L219)）。

5. **Hono — 服务端和浏览器端的 `<title>` / `<script>` 处理不一致**（第 3、4 条）
   SSR 渲染在 `<head>` 里会跳过标签提升（[`src/jsx/intrinsic-element/components.ts:121-149`](https://github.com/honojs/hono/blob/10314ab3bf8d90105a520dda1090aebeafc322e8/src/jsx/intrinsic-element/components.ts#L121-L149)），而浏览器 DOM 版本里 `<title>` 只检查了是不是在 `svg` 中、`<script>` 则漏掉了 `'head'` 判断（[`src/jsx/dom/intrinsic-element/components.ts:257-282`](https://github.com/honojs/hono/blob/10314ab3bf8d90105a520dda1090aebeafc322e8/src/jsx/dom/intrinsic-element/components.ts#L257-L282)）。

6. **React Compiler — 两处识别 `useMemo` / `useCallback` 的方式不一致**（第 6 条）
   源码校验器注释里明确写着要和清理 pass 对齐，但它只按字面名字匹配 `useMemo`/`useCallback`/`React.*`（[`src/Validation/ValidateSourceLocations.ts:71-97`](https://github.com/facebook/react/blob/61aa00df822d0eb76d0362eb8b6fdd3527693efe/compiler/packages/babel-plugin-react-compiler/src/Validation/ValidateSourceLocations.ts#L71-L97)），而真正的清理 pass 会解析导入和别名（[`src/Inference/DropManualMemoization.ts:126-185`](https://github.com/facebook/react/blob/61aa00df822d0eb76d0362eb8b6fdd3527693efe/compiler/packages/babel-plugin-react-compiler/src/Inference/DropManualMemoization.ts#L126-L185)）。

### 大型 Rust 仓库怎么跑

面对混合 C++/FFI 或锁定 nightly 工具链的大型 Rust 仓库，推荐先用 `rust-analyzer scip` 关闭构建脚本和过程宏生成 `.scip`，再用 `dv` 按业务模块切片扫描：

```sh
git clone --depth 1 https://github.com/oven-sh/bun.git bun
printf '{"cargo":{"buildScripts":{"enable":false}},"procMacro":{"enable":false}}\n' > ra-config.json

# 1. 生成一次离线二进制索引（用 stable 避免额外下载 nightly 与跨平台 target）
(cd bun && RUSTUP_TOOLCHAIN=stable rust-analyzer scip . \
  --output ../bun.scip \
  --config-path ../ra-config.json \
  --exclude-vendored-libraries)

# 2. 按业务模块切片并限制输出份数（dv-domain.json）
cat > dv-domain.json <<'JSON'
{
  "index": {
    "profile": "rs",
    "include": ["src/install/", "src/resolver/", "src/http/", "src/url/", "src/semver/", "src/sql/", "src/bundler/"]
  },
  "bundle": { "limit": 30 }
}
JSON

dv scan --repo bun --index bun.scip --config dv-domain.json
dv report --repo bun --format text
```

---

<details markdown="1">
<summary>详细评测方法与原始数据（供研究者参考）</summary>

我们严格区分**合成召回**（`dv bench`）与**真实精度**（`dv eval`），绝不混用。

### 3 族模型隔离盲评口径（`v0.4.2 → v8`）

为检验 `v8`（`fieldset@8` + `overlap@8` + `ast_engine`）在真实大型代码库上的性能与排序质量，我们在 **3 个真实开源仓库 / 4 套评测基准**（Rust 与 TypeScript）上对 `v0.4.2` 与 `v8` 进行了隔离盲评：

- **评测语料**：
  - [oven-sh/bun](https://github.com/oven-sh/bun/tree/f4d77acea0cafb126149762d7b155707ac7d99ec) `@ f4d77acea`（Rust，全量 `src/`：4,004 文档 / 109,223 单元 / **412 MB `.scip`** → 5,016 候选；核心域切片 `install/resolver/http/url/semver/sql/bundler`：7,093 单元 → 582 候选）。环境为 `rust-analyzer 1.100.1`、`RUSTUP_TOOLCHAIN=stable`，关闭 `buildScripts` 与 `procMacro`；因该仓未随仓附带 `vendor/lolhtml`，`cargo metadata` 自动退回 `--no-deps` 模式。
  - [honojs/hono](https://github.com/honojs/hono/tree/v5.0.5) `@ v5.0.5`（`10314ab3b`，TypeScript Web 框架：280 文档 / 591 单元 → 114 候选）。
  - [facebook/react](https://github.com/facebook/react/tree/v19.3.1/compiler/packages/babel-plugin-react-compiler) `@ v19.3.1`（`61aa00df8`，`babel-plugin-react-compiler`，TypeScript 编译器：136 文档 / 1,049 单元 → 120 候选）。
- **盲评池与仲裁**：去重合并跨版本前排候选共 **172 条**，剥离版本、分数与排名元数据；由 **Claude Opus 5.5** 与 **Gemini Neon** 独立盲审，全部 **21 条分歧**交由 **GLM-5.4** 盲审仲裁。
- **校准与一致率（IRR）**：在人工核实过的 `divergence` 自检锚点上取得 **12/12（100%）** 四分类全中；双审原始一致率 **87.79%**（151/172），无加权 Cohen's κ = **0.7931**，线性加权 κ = **0.8142**，二次加权 κ = **0.8315**，`inconsistent` 共识 F1 = **0.8421**。

### 跨仓 `v0.4.2 → v8` 性能与排序对比

同一批离线 `.scip` 索引与硬件下实测（`oven-sh/bun` 一次性 `rust-analyzer scip` 索引耗时 **4m 21s**、峰值 RSS **5.6 GB**，`5,248 .rs → 412 MB bun.scip`）：

| 仓库 / 切片 | 规模（文档 / 单元 → 候选） | 耗时 / 峰值 RSS（`v0.4.2 → v8`） | 排序与质量变化（`v0.4.2 → v8`） |
|---|---|---|---|
| [oven-sh/bun](https://github.com/oven-sh/bun/tree/f4d77acea0cafb126149762d7b155707ac7d99ec) `@ f4d77acea` 全量 `src/` | 4,004 / 109,223 → 5,016 | `3.60 s / 566.8 MB`（`merge 118 ms`）→ **`3.97 s / 570.1 MB`**（`merge 21 ms`，**快 5.6×**；第二趟直接调用边使 `dataset 0.96 s → 1.41 s`） | Top-10 真实重复 **6/10 → 7/10**，共识分叉 **2/10 → 3/10**，纯误报 **0/10**，`nDCG@10` **`0.4914 → 0.5573`（+0.0659）** |
| [oven-sh/bun](https://github.com/oven-sh/bun/tree/f4d77acea0cafb126149762d7b155707ac7d99ec) `@ f4d77acea` 核心域切片 | 7,093 单元 → 582 | `1.65 s / 142.5 MB` → **`1.69 s / 143.9 MB`**（`merge 6 ms → 2 ms`） | `nDCG@10` **`0.1230 → 0.3542`（+0.2312）**，Top-10 真实重复 **2/10 → 3/10**，共识分叉 **0/10 → 1/10** |
| [honojs/hono](https://github.com/honojs/hono/tree/v5.0.5) `@ v5.0.5`（`10314ab3b`） | 280 / 591 → 114 | `0.10 s / 22.5 MB` → **`0.11 s / 24.4 MB`** | Top-10 **7/10** 真实重复（**2/10** 分叉，**0** 纯误报）；Top-25 重复 **10/25 → 12/25**，分叉 **3/25 → 4/25**，`nDCG@25` **`0.5545 → 0.6465`（+0.0920）** |
| [facebook/react](https://github.com/facebook/react/tree/v19.3.1/compiler/packages/babel-plugin-react-compiler) `@ v19.3.1`（`61aa00df8`，`babel-plugin-react-compiler`） | 136 / 1,049 → 120 | `0.18 s / 54.2 MB` → **`0.22 s / 62.5 MB`** | Top-10 **2/10** 共识分叉（`nDCG@10` `0.7370 → 0.6987`，`nDCG@25` `0.8149 → 0.7384`；如实记录这一小幅权衡） |

其余经源码核对的典型案例：

- **`oven-sh/bun` — `is_valid_component_params`（全量 #25，较 `v0.4.2` >30 前移）**：[`src/lint/react_compiler/program.rs:470-497`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/lint/react_compiler/program.rs#L470-L497) 检查 `!is_valid_props_annotation`、`!second.is_rest()`、`!is_assignment_pattern(second)`，而 [`src/react_compiler/program.rs:964-983`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/react_compiler/program.rs#L964-L983) 省略了这些检查。
- **`oven-sh/bun` — TLS 握手失败路径（核心域 #2，较 `v0.4.2` #4 前移）**：[`src/http/ProxyTunnel.rs:180-199`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/http/ProxyTunnel.rs#L180-L199) 检查 `peer_sent_certificate` 并回退为 `Error::TLSHandshakeFailed`，而 [`src/http/HTTPContext.rs:1360-1367`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/http/HTTPContext.rs#L1360-L1367) 直接调用 `handshake_failure(handshake_error.error_no)`（盲评将完整处理函数对裁定为 `consistent`，仅失败分支存在局部差异）。
- **`honojs/hono` — RFC 9110 `Connection` 请求头处理（#24，较 `v0.4.2` #28 前移）**：在 `src/helper/proxy/index.ts` 中，请求路径 `buildRequestInitFromRequest`（[`src/helper/proxy/index.ts:50-91`](https://github.com/honojs/hono/blob/10314ab3bf8d90105a520dda1090aebeafc322e8/src/helper/proxy/index.ts#L50-L91)，[`L60-74`](https://github.com/honojs/hono/blob/10314ab3bf8d90105a520dda1090aebeafc322e8/src/helper/proxy/index.ts#L60-L74)）遇到非法 header token 会抛出 `HTTPException(400)`，而响应路径 `proxy`（[`src/helper/proxy/index.ts:160-211`](https://github.com/honojs/hono/blob/10314ab3bf8d90105a520dda1090aebeafc322e8/src/helper/proxy/index.ts#L160-L211)，[`L186-195`](https://github.com/honojs/hono/blob/10314ab3bf8d90105a520dda1090aebeafc322e8/src/helper/proxy/index.ts#L186-L195)）会静默过滤非法 token。
- **`honojs/hono` — 路由前缀长度计算（#25）**：[`src/utils/mount.ts:14-51`](https://github.com/honojs/hono/blob/10314ab3bf8d90105a520dda1090aebeafc322e8/src/utils/mount.ts#L14-L51)（`getPathPrefixLength`）对可选正则参数（`:id{...}?`）和重复参数名抛错并复用缓存的 `matchResult`，而 [`src/helper/route/index.ts:107-144`](https://github.com/honojs/hono/blob/10314ab3bf8d90105a520dda1090aebeafc322e8/src/helper/route/index.ts#L107-L144)（`basePath`）针对 `c.req.path` 重新执行正则匹配且未带这些守卫。
- **`facebook/react` — 可变副作用分类（#1）**：[`src/HIR/HIR.ts:1550-1577`](https://github.com/facebook/react/blob/61aa00df822d0eb76d0362eb8b6fdd3527693efe/compiler/packages/babel-plugin-react-compiler/src/HIR/HIR.ts#L1550-L1577)（`isMutableEffect`）对 `Effect.Capture` 返回 `true`，而 [`src/Inference/InferMutationAliasingEffects.ts:2850-2874`](https://github.com/facebook/react/blob/61aa00df822d0eb76d0362eb8b6fdd3527693efe/compiler/packages/babel-plugin-react-compiler/src/Inference/InferMutationAliasingEffects.ts#L2850-L2874)（`isKnownMutableEffect`）返回 `false`（考虑到 `Known` 语义区分可能属于有意设计，在此客观列出供维护者判断）。

### 6 个开源仓库 top-10 真实精度

在 6 个开源仓库（`saleor`、`oscar`、`pandera`、`actual`、`keystone`、`refine`）中，对每仓排名前 10 的候选（共 60 条）按 R-A / R-B / R-C 口径进行独立双标：

- **覆盖率**：60 / 60（100%）
- **标注一致率**：50 / 60（83.33%），Cohen's κ = **0.7453**
- **仲裁结果**：`inconsistent` 13、`consistent` 21、`not_fork` 26
- **正式 `precision@10`**：**13 / 60 = 21.67%**（95% Wilson CI：13.12%–33.62%）

| 仓库 | Precision@10 |
|---|---|
| `saleor` | 2 / 10 |
| `oscar` | 1 / 10 |
| `pandera` | 4 / 10 |
| `actual` | 4 / 10 |
| `keystone` | 1 / 10 |
| `refine` | 1 / 10 |

### LLM Judge 参照校准

对照同一批仲裁标签（共 106 条：60 条 top-10 + 50 条负样本为主的独立样本）：

- **Top-10（60 条）**：`inconsistent` 精确率 **75.0%**、召回率 **92.3%**；三分类一致 46/60（76.7%，κ = 0.649）。
- **负样本为主（50 条）**：三分类一致 29/50（58.0%，κ = 0.253）；二元 `fork` 精确率 **29.6%**、召回率 **100%**（对并行实现存在过度判 fork 倾向）。

**结论**：LLM judge 适合作为 top 区域的**一筛 / 待复核入口**，不能作为终审。人工复核（`dv verdict`）仍是权威结论。

### 历史修复召回基准

从上述 6 个仓库的 git 历史中选取 20 个「同一次修复触及 ≥2 个函数」的提交，在 parent 提交上重扫：

- **总体找到**：11 / 20
- **`recall@10`**：0.10（`recall@25`：0.25，`recall@50`：0.25）
- **排名中位数**：55

**诊断**：主要瓶颈在**排序**——共享字面量或符号较少的真实分叉，常被较大的并行 API 组压到靠后位置。

### 合成克隆召回（`dv bench`）

`dv bench` 逐个植入 5 类变异克隆（`copy`、`rename`、`rename_fields`、`const_change`、`rename_fields_const`），用于召回回归检测（`--seed 42`）：

| 夹具 | 算法层 | Rust `dv bench`（copy / rename / rename_fields / const_change / rename_fields_const） | Python 验证台（`divergence bench`） |
|---|---|---|---|
| `fixtures/tiny` | `samename@1` | 1.0 / 0.0 / 0.0 / 0.0 / 0.0 | 1.0 / 0.0 / 0.0 / 0.0 / 0.0 |
| `fixtures/tiny` | `fieldset@8` | 0.6667 / 0.6667 / 0.0 / 0.6667 / 0.0 | 0.6667 / 0.6667 / 0.6667 / 0.6667 / 0.6667 |
| `fixtures/tiny` | `ast_shape@1` | 0.0 / 0.0 / 0.0 / 0.0 / 0.0 | 0.6667 / 0.6667 / 0.6667 / 0.6667 / 0.6667 |
| `examples/shop` | `samename@1` | 1.0 / 0.0 / 0.0 / 0.0 / 0.0 | 1.0 / 0.0 / 0.0 / 0.0 / 0.0 |
| `examples/shop` | `fieldset@8` | 1.0 / 1.0 / 0.0 / 1.0 / 0.0 | 1.0 / 1.0 / 1.0 / 1.0 / 1.0 |
| `examples/shop` | `ast_shape@1` | 0.0 / 0.0 / 0.0 / 0.0 / 0.0 | 1.0 / 1.0 / 1.0 / 1.0 / 1.0 |

> 说明：Rust `dv bench` 在 `rename_fields` / `rename_fields_const` 与 `ast_shape@1` 上与 Python 验证台存在既有基准实现差异（`main` 基线即如此，非 `v8` 引入）。

</details>
