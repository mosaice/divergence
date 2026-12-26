# 实测效果与能力边界

一句话预期：`dv` 是一台**缩小人工/Agent 排查范围的分诊工具**，不是零误报的自动拦截器。在真实开源项目中，排名前 10 的候选里大约有 **1/5 是真正的逻辑分叉**，约 1/3 是当前还保持一致的重复实现，其余是需要用 `dv verdict` 静音一次的相似并行代码。

## 你在日常使用中会看到什么

| 场景 | 实际表现 | 建议做法 |
|---|---|---|
| **真实分叉发现（Top-10）** | 平均每 10 条里约 2 条是确实算错/写岔的同一规则 | 优先看带 `[numeric_diff]` 或高骨架相似标记的条目，配合 `REVIEW.md` 让 Coding Agent 或人裁定 |
| **同规则但目前一致** | 约 1/3 属于「多处各写一份、暂时结果一致」 | 知道风险即可；改动相关文件时 PR 审计会自动提醒 |
| **并行相似实现（误报）** | 剩余条目多为不同类型/渠道各自合法的实现 | 跑一次 `dv verdict <key> --verdict unrelated --note "..."`（若配置并提交了 `ledger.feedback_path`，后续 PR 也会自动静音） |
| **搭配可选 LLM 初筛** | 在排名前 10 区域能筛出绝大多数真分叉（召回 92%+），但对大量非分叉样本偏敏感 | 把 LLM 当作「一筛队列」，不要直接替代人工/最终裁定 |

## 它擅长抓什么 vs 抓不到什么

**擅长抓：**

- **跨文件改名后的同规则副本**：只要它们读写相同的字段、枚举值或数值常量（例如 `0.13` vs `0.08`），默认开启的 `fieldset` 就能抓到。
- **同名分散实现**：比如多个模块里都有 `calc_tax`、`calculate_fee`，默认开启的 `samename` 直接配对。
- **结构几乎一样的较长复制逻辑**：变量名、字段名全改了，但 `if/else` 控制流骨架相同——开启可选的 `ast_shape` 即可抓到。

**抓不到 / 已知局限：**

- **极短的单行表达式**：例如两处分别写 `x * 0.13` 和 `x * 0.15`，没有共享字段名或足够的控制流结构时，静态信号不足，不会强行报出来。
- **只改了名字的短副本**：`samename` 依赖同名，如果逻辑很短、也没有足够共享字段/字面量，可能漏报。
- **跨行拼接字符串或复杂宏展开**：词法扫描按轻量级行级规则工作，不执行完整求值或宏展开。
- **排序仍有天花板**：真实分叉如果共享的字面量很少，有时会被更大的并行 API 组挤到靠后位置（历史修复回归测试里中位排名约 55）。
- **不做自动修复、不迁移旧快照**：协议结构升级会直接提升版本号，避免新旧口径混算。

## 如何自己验证效果

- **看召回有没有退化（合成克隆）**：运行 `dv bench --repo . --index index.scip`（离线、固定种子，会植入 5 类变异副本测试召回率）。
- **看真实准确率**：标注少量候选后运行 `dv eval --snapshot <name> --labels labels.jsonl`。

<a id="bun-case-study"></a>

## 百万行真实大仓实测：`oven-sh/bun`

为了验证 `dv` 在真实大型 AI 重构 Rust 仓库上的性能上限与检出质量，我们对 `oven-sh/bun @ f4d77acea`（2026-12-23，历经 Zig → Rust 大规模重构后 `src/` 下共 **5,248 个 `.rs` 文件**）做了一轮实测。

- **环境与前提**：`dv 0.4.2`、`rust-analyzer 1.100.1`、`RUSTUP_TOOLCHAIN=stable`，关闭 `buildScripts` 与 `procMacro`（避免拉取 nightly 或编译 C++/JSC）；因该仓库未随仓附带 `vendor/lolhtml`，`cargo metadata` 自动退回 `--no-deps` 模式，仍成功索引 4,004 个文档。
- **客观声明**：以下仅记录**静态可核对的实现差异与重复代码**，是否属于有意设计需由项目维护者裁定，不作为漏洞定性。

### 规模与性能

| 阶段 | 耗时 | 内存峰值 (RSS) | 规模 |
|---|---:|---:|---|
| `rust-analyzer scip`（一次性索引） | 4m 21s | 5.6 GB | 5,248 `.rs` → **412 MB `bun.scip`** |
| `dv 0.4.2` 全量 `src/` | **2.96 s**（dataset 0.81s / layers 1.02s / merge 0.11s / bundles 1.02s） | **584 MB** | 4,004 文档 / 109,223 单元 → **5,016 候选** |
| `dv 0.4.2` 核心域切片（`install` / `resolver` / `http` / `url` / `semver` / `sql` / `bundler` 等） | **1.31 s** | **150 MB** | 8,682 单元 → **697 候选** |

### 前排抽样复核结果

我们**没有**逐条看完 5,016 个候选，而是按真实使用习惯，连续抽查了**全量扫描排名前 10 条**和**核心域切片排名前 12 条**（共 22 条）：

| 抽样范围 | 确实写岔了（同规则、行为不同） | 同规则重复（目前行为一致） | 共用数据结构但不是同一规则 | 纯误报（名字/数字巧合） |
|---|---:|---:|---:|---:|
| 全量 `src/` 连续前 10 条 | **2** | **4** | 4 | **0** |
| 核心域切片连续前 12 条 | **2** | **3** | 5 | 2 |

一句话结论：全量前 10 条里有 **6/10 是真实重复实现**（2 条行为已不一致，**0 条纯误报**）；核心域前 12 条里有 **5/12 是真实重复实现**（2 条行为已不一致）。下文案例中额外附带了顺手核对到的全量第 11 条（HTML 标签表）与第 15 条（`civil_from_days`）。

### 代表性核对案例

1. **`lower_object_property_key`（全量 #2，`__proto__` 守卫与分类差异）**：
   `src/react_compiler/lowering/build_hir/helpers.rs:1158-1192`（第 1166 行）显式排除 `!(computed && s.eql_comptime(b"__proto__"))`，且统一输出 `ObjectPropertyKey::String`；而 `src/react_compiler/lowering/build_hir/function.rs:355-410`（第 365–374 行）未带该 `__proto__` 守卫，并把非计算、符合标识符规则的 `EString` 归类为 `Identifier`。
2. **TLS 握手失败路径差异（核心域 #6）**：
   在 `!handshake_success` 分支下，`src/http/ProxyTunnel.rs:180-199` 会先检查 `peer_sent_certificate`，无证书时回退为 `Error::TLSHandshakeFailed`；而 `src/http/HTTPContext.rs:1360-1367` 直接调用 `handshake_failure(handshake_error.error_no)`。
3. **HTML 标签表漂移（全量 #11 补充案例）**：
   `src/format/html/data.rs:455-608`（`HTML_TAGS`，**151** 项，含 `fencedframe` / `geolocation` / `selectedcontent`）与 `src/lint/react/a11y.rs:29-179`（`HTML_TAG`，**149** 项，含 `element`）已出现条目差异。
4. **跨 crate 完全重复的日期换算（全量 #15 补充案例）**：
   `src/bun_core/util.rs:2444-2455`（`civil_from_days`）与 `src/s3_signing/credentials.rs:878-896`（`epoch_to_utc_components`）各自实现了一遍相同的 Howard Hinnant `civil_from_days` 算法。

### 大型 Rust 仓库复现用法

面对混合 C++/FFI 或锁定 nightly 工具链的百万行 Rust 仓库，推荐先用 `rust-analyzer scip` 关闭构建脚本与过程宏生成 `.scip`，再用 `dv` 按业务域切片扫描：

```sh
git clone --depth 1 https://github.com/oven-sh/bun.git bun
printf '{"cargo":{"buildScripts":{"enable":false}},"procMacro":{"enable":false}}\n' > ra-config.json

# 1. 生成离线二进制索引（用 stable 避免额外下载 nightly 与跨平台 target）
(cd bun && RUSTUP_TOOLCHAIN=stable rust-analyzer scip . \
  --output ../bun.scip \
  --config-path ../ra-config.json \
  --exclude-vendored-libraries)

# 2. 按业务域切片并限制材料包数量（dv-domain.json）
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
<summary>详细评测数据与统计口径（供研究者与贡献者参考）</summary>

我们严格区分**合成召回**（`dv bench`）与**真实精度**（`dv eval`），绝不混用。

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
