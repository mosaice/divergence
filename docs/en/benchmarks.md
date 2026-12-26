# Real-World Results & Limitations

What to expect: `dv` is a **triage tool that narrows down what a human or Coding Agent should check**, not a zero-false-positive blocker. Across real open-source repositories, roughly **1 in 5 top-10 candidates is a real divergent rule**, about 1/3 are intentional copies currently in sync, and the rest are similar parallel implementations you mute once with `dv verdict`.

## What You Will See Day to Day

| Situation | Typical result | Recommended workflow |
|---|---|---|
| **True divergences (Top-10)** | ~2 of every 10 top findings are real mismatches | Focus first on `[numeric_diff]` and high skeleton-similarity badges; review with `REVIEW.md` and your Coding Agent |
| **Same rule, currently in sync** | ~1/3 are duplicated rules that still agree today | Note the risk; PR audits will highlight them again whenever related lines change |
| **Parallel look-alikes (noise)** | The rest are legitimately different implementations | Run `dv verdict <key> --verdict unrelated --note "..."` once (commit `ledger.feedback_path` to mute across team PRs too) |
| **With optional LLM triage** | Catches 92%+ of real top-10 mismatches, but over-flags negative-heavy sets | Treat LLM output as a first-pass queue, not a final automated arbiter |

## What It Catches vs. What It Misses

**Good at catching:**

- **Renamed copies of the same rule**: When two functions read/write the same fields, enum values, or numeric literals (e.g., `0.13` vs `0.08`), default-on `fieldset` links them.
- **Same-named implementations across files**: Functions like `calc_tax` or `calculate_fee` spread across modules are paired by default-on `samename`.
- **Longer copy-pasted logic with renamed variables**: Enable opt-in `ast_shape` to match control-flow skeletons even when both names and fields were changed.

**Known limitations:**

- **Very short one-line expressions**: e.g., `x * 0.13` vs `x * 0.15` with no shared field symbols or branching lacks enough static signal to flag reliably.
- **Short renamed copies**: `samename` requires matching names; if a short copy also shares few fields/literals, it can be missed.
- **Cross-line string concatenation & complex macros**: Literal scanning is intentionally lightweight and line-based.
- **Ranking ceiling**: Real forks with very few shared literals can still sit behind larger parallel API groups (median rank 55 in our historical fix-commit study).
- **No auto-fix & no legacy snapshot migration**: Schema changes bump protocol versions rather than migrating old snapshots.

## Verify on Your Own Repository

- **Regression check (synthetic clones)**: Run `dv bench --repo . --index index.scip` (offline, fixed seed; injects 5 mutation families to track recall).
- **Real precision**: After labeling a small batch, run `dv eval --snapshot <name> --labels labels.jsonl`.

<a id="bun-case-study"></a>

## Multi-Repo `v8` Blind Benchmark Evaluation

To measure `v8` (`fieldset@8` + `overlap@8` + `ast_engine`) speed and ranking quality on real codebases, we ran an isolated blind evaluation comparing `v0.4.2` and `v8` across **3 real open-source repositories / 4 suites** (Rust and TypeScript):

- **Disclaimer**: Findings below report **observed static differences and duplications**; whether a difference is intentional is for the project's maintainers to decide, not vulnerability claims.

### 3-Family Isolated Blind Evaluation Methodology

- **Corpora**:
  - `oven-sh/bun @ f4d77acea` (Rust, full `src/`: 4,004 docs / 109,223 units / **412 MB `.scip`** → 5,016 candidates; core domain slice `install/resolver/http/url/semver/sql/bundler`: 7,093 units → 582 candidates). Indexed with `rust-analyzer 1.100.1`, `RUSTUP_TOOLCHAIN=stable`, `buildScripts` and `procMacro` disabled; because `vendor/lolhtml` is absent, `cargo metadata` fell back to `--no-deps`.
  - `honojs/hono @ v5.0.5` (TypeScript Web framework: 280 docs / 591 units → 114 candidates).
  - `facebook/react @ v19.3.1` (`babel-plugin-react-compiler`, TypeScript compiler: 136 docs / 1,049 units → 120 candidates).
- **Blind pool & adjudication**: **172** deduplicated top-ranked candidates across versions, stripped of version/score/rank metadata; independently judged by **Claude Opus 5.5** and **Gemini Neon**, with **GLM-5.4** blindly adjudicating all **21 disagreements**.
- **Calibration & IRR**: **12/12 (100%)** exact 4-class match on human-verified `divergence` self-check anchors; raw agreement **87.79%** (151/172), unweighted Cohen's κ = **0.7931**, linear-weighted κ = **0.8142**, quadratic-weighted κ = **0.8315**, `inconsistent` consensus F1 = **0.8421**.

### Cross-Repo `v0.4.2 → v8` Performance & Ranking Comparison

Measured on the same offline `.scip` indexes and hardware (one-time `rust-analyzer scip` index for `oven-sh/bun`: **4m 21s**, **5.6 GB** peak RSS, `5,248 .rs → 412 MB bun.scip`):

| Repository / Slice | Scale (docs / units → cands) | Time / Peak RSS (`v0.4.2 → v8`) | Ranking & Quality (`v0.4.2 → v8`) |
|---|---|---|
| `oven-sh/bun` full `src/` | 4,004 / 109,223 → 5,016 | `3.60 s / 566.8 MB` (`merge 118 ms`) → **`3.97 s / 570.1 MB`** (`merge 21 ms`, **5.6× faster merge**; Pass-2 direct call edges add `dataset 0.96 s → 1.41 s`) | Top-10 real duplicates **6/10 → 7/10**, consensus divergences **2/10 → 3/10**, pure FP **0/10**, `nDCG@10` **`0.4914 → 0.5573` (+0.0659)** |
| `oven-sh/bun` domain slice | 7,093 units → 582 | `1.65 s / 142.5 MB` → **`1.69 s / 143.9 MB`** (`merge 6 ms → 2 ms`) | `nDCG@10` **`0.1230 → 0.3542` (+0.2312)**, Top-10 real duplicates **2/10 → 3/10**, consensus divergences **0/10 → 1/10** |
| `honojs/hono @ v5.0.5` | 280 / 591 → 114 | `0.10 s / 22.5 MB` → **`0.11 s / 24.4 MB`** | Top-10 **7/10** real duplicates (**2/10** divergences, **0** pure FP); Top-25 duplicates **10/25 → 12/25**, divergences **3/25 → 4/25**, `nDCG@25` **`0.5545 → 0.6465` (+0.0920)** |
| `facebook/react @ v19.3.1` (`babel-plugin-react-compiler`) | 136 / 1,049 → 120 | `0.18 s / 54.2 MB` → **`0.22 s / 62.5 MB`** | Top-10 **2/10** consensus divergences (`nDCG@10` `0.7370 → 0.6987`, `nDCG@25` `0.8149 → 0.7384` — minor trade-off reported transparently) |

### Source-Verified Representative Cases

#### `oven-sh/bun @ f4d77acea` (Rust)

1. **`find_programs` (full #1)**: `src/sema/bind/source_tests/support/mod.rs:202-227` (L218–219 adds `|| declares_file_of_another_kind(&path)`), while `src/sema/file_analysis/source_tests/support/mod.rs:281-305` (L297) and `src/sema/parser/tests/tree_support/mod.rs:123-147` omit it.
2. **`lower_object_property_key` (full #2)**: `src/react_compiler/lowering/build_hir/helpers.rs:1158-1192` (L1166 guards `!(computed && s.eql_comptime(b"__proto__"))` and emits `String`), while `src/react_compiler/lowering/build_hir/function.rs:355-410` (L365–374) omits that guard and emits `Identifier` for identifier-like strings.
3. **`HTML_TAGS` vs `HTML_TAG` (full #9, promoted from `v0.4.2` #11)**: `src/format/html/data.rs:455-608` (151 entries including `fencedframe`, `geolocation`, `selectedcontent`) vs `src/lint/react/a11y.rs:29-179` (149 entries including `element`).
4. **`is_valid_component_params` (full #25, promoted from `v0.4.2` >30)**: `src/lint/react_compiler/program.rs:470-497` checks `!is_valid_props_annotation`, `!second.is_rest()`, and `!is_assignment_pattern(second)`, while `src/react_compiler/program.rs:964-983` omits those checks.
5. **Tarball fallback package name (domain slice #6, promoted from `v0.4.2` #15)**: `src/install/dependency.rs:551-568` (`fallback_package_name` handles any `://`, strips `.tgz` then `.tar.gz`, checks `is_safe_lockfile_package_name`, falls back to `b"unnamed-package"`) vs `src/install/extract_tarball.rs:175-219` (`ExtractTarball::name_and_basename` only handles `http://`/`https://`, strips `.tgz` else `.tar.gz`, checks `is_safe_install_folder_name`, falls back to `b"package"`).
6. **TLS handshake failure path (domain slice #2, promoted from `v0.4.2` #4)**: `src/http/ProxyTunnel.rs:180-199` checks `peer_sent_certificate` and falls back to `Error::TLSHandshakeFailed`, while `src/http/HTTPContext.rs:1360-1367` calls `handshake_failure(handshake_error.error_no)` directly (blind panel adjudicated the full handler pair as `consistent`, with a localized failure-branch difference).

#### `honojs/hono @ v5.0.5` (TypeScript)

1. **DOM vs SSR `<title>` & `<script>` hoisting (#3 & #4)**: SSR `src/jsx/intrinsic-element/components.ts:121-149` skips hoisting when inside `'head'` context (`useContext(nameSpaceContext) === 'head'`), while DOM `src/jsx/dom/intrinsic-element/components.ts:257-282` only checks `ns?.endsWith('svg')` for `<title>` and omits `'head'` for `<script>`.
2. **RFC 9110 `Connection` header handling (#24, promoted from `v0.4.2` #28)**: in `src/helper/proxy/index.ts`, request path `buildRequestInitFromRequest` (L50–91, L60–74) throws `HTTPException(400)` on invalid header tokens, while response path `proxy` (L160–211, L186–195) silently filters invalid tokens.
3. **Route prefix length (#25)**: `src/utils/mount.ts:14-51` (`getPathPrefixLength`) throws on optional regex params (`:id{...}?`) and duplicate param names and uses cached `matchResult`, while `src/helper/route/index.ts:107-144` (`basePath`) re-runs regex matching against `c.req.path` without those guards.

#### `facebook/react @ v19.3.1` (`babel-plugin-react-compiler`, TypeScript)

1. **Manual memoization detection (#6)**: `src/Validation/ValidateSourceLocations.ts:71-97` (`isManualMemoization`, whose doc comment explicitly mirrors `DropManualMemoization`) matches raw AST identifier names (`useMemo`/`useCallback`/`React.*`), whereas `src/Inference/DropManualMemoization.ts:126-185` (`collectTemporaries`) resolves imported/aliased hooks via `env.getGlobalDeclaration` + `getHookKindForType`.
2. **Mutable effect classification (#1)**: `src/HIR/HIR.ts:1550-1577` (`isMutableEffect`) returns `true` for `Effect.Capture`, whereas `src/Inference/InferMutationAliasingEffects.ts:2850-2874` (`isKnownMutableEffect`) returns `false` (may be intentional given the `Known` distinction; noted objectively for maintainer review).

### Large Rust Workspace Recipe

For giant Rust workspaces with C++/FFI dependencies or a pinned nightly `rust-toolchain.toml`, disable build scripts and proc macros when generating `.scip`, then slice by domain in `dv`:

```sh
git clone --depth 1 https://github.com/oven-sh/bun.git bun
printf '{"cargo":{"buildScripts":{"enable":false}},"procMacro":{"enable":false}}\n' > ra-config.json

# 1. Build the binary SCIP index once (use stable to skip nightly/cross-target downloads)
(cd bun && RUSTUP_TOOLCHAIN=stable rust-analyzer scip . \
  --output ../bun.scip \
  --config-path ../ra-config.json \
  --exclude-vendored-libraries)

# 2. Slice to business-rule-dense crates and cap bundle output (dv-domain.json)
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
<summary>Detailed evaluation methodology & statistics (for researchers and contributors)</summary>

We measure **synthetic recall** (`dv bench`) and **real-world precision** (`dv eval`) separately. Never treat one as a substitute for the other.

### Real-World Top-10 Precision (6 Open-Source Repositories)

Across 6 open-source repositories (`saleor`, `oscar`, `pandera`, `actual`, `keystone`, `refine`), the top 10 ranked candidates per repo (60 total) were double-annotated independently using arbitration rules R-A / R-B / R-C:

- **Coverage**: 60 / 60 (100%)
- **Inter-annotator agreement**: 50 / 60 (83.33%), Cohen's κ = **0.7453**
- **Adjudicated labels**: 13 `inconsistent`, 21 `consistent`, 26 `not_fork`
- **Formal `precision@10`**: **13 / 60 = 21.67%** (95% Wilson CI: 13.12%–33.62%)

| Repository | Precision@10 |
|---|---|
| `saleor` | 2 / 10 |
| `oscar` | 1 / 10 |
| `pandera` | 4 / 10 |
| `actual` | 4 / 10 |
| `keystone` | 1 / 10 |
| `refine` | 1 / 10 |

### LLM Judge Calibration

Against the same adjudicated labels (106 candidates total: 60 top-10 + 50 negative-heavy sample):

- **Top-10 (60 candidates)**: `inconsistent` precision **75.0%**, recall **92.3%**; 3-class agreement 46/60 (76.7%, κ = 0.649).
- **Negative-heavy 50-sample**: 3-class agreement 29/50 (58.0%, κ = 0.253); binary `fork` precision **29.6%**, recall **100%** (tends to over-flag parallel implementations as forks).

**Takeaway**: LLM judging works well as a **first-pass triage queue** in the top candidates, not as a final automated arbiter. Human review (`dv verdict`) remains authoritative.

### Historical Fix Recall

On 20 historical bug-fix commits across the same 6 repositories where one fix touched ≥2 functions (scanned at the parent commit):

- **Found anywhere**: 11 / 20
- **`recall@10`**: 0.10 (`recall@25`: 0.25, `recall@50`: 0.25)
- **Median rank**: 55

**Diagnosis**: Ranking is the primary bottleneck — real divergent rules with few shared literals or symbols are often outranked by larger parallel API groups.

### Synthetic Clone Recall (`dv bench`)

`dv bench` injects 5 mutation families (`copy`, `rename`, `rename_fields`, `const_change`, `rename_fields_const`) one clone at a time into a corpus to catch regressions (`--seed 42`):

| Fixture | Layer | Rust `dv bench` (copy / rename / rename_fields / const_change / rename_fields_const) | Python workbench (`divergence bench`) |
|---|---|---|---|
| `fixtures/tiny` | `samename@1` | 1.0 / 0.0 / 0.0 / 0.0 / 0.0 | 1.0 / 0.0 / 0.0 / 0.0 / 0.0 |
| `fixtures/tiny` | `fieldset@8` | 0.6667 / 0.6667 / 0.0 / 0.6667 / 0.0 | 0.6667 / 0.6667 / 0.6667 / 0.6667 / 0.6667 |
| `fixtures/tiny` | `ast_shape@1` | 0.0 / 0.0 / 0.0 / 0.0 / 0.0 | 0.6667 / 0.6667 / 0.6667 / 0.6667 / 0.6667 |
| `examples/shop` | `samename@1` | 1.0 / 0.0 / 0.0 / 0.0 / 0.0 | 1.0 / 0.0 / 0.0 / 0.0 / 0.0 |
| `examples/shop` | `fieldset@8` | 1.0 / 1.0 / 0.0 / 1.0 / 0.0 | 1.0 / 1.0 / 1.0 / 1.0 / 1.0 |
| `examples/shop` | `ast_shape@1` | 0.0 / 0.0 / 0.0 / 0.0 / 0.0 | 1.0 / 1.0 / 1.0 / 1.0 / 1.0 |

> Note: Rust `dv bench` currently differs from the Python workbench on `rename_fields` / `rename_fields_const` and `ast_shape@1` (pre-existing harness difference, not introduced in `v8`).

</details>
