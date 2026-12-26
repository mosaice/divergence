# Real-World Results & Limitations

What to expect: `dv` is a **triage tool that narrows down where a human or Coding Agent should look**, not a zero-false-positive blocker. Across real open-source repositories, roughly **1 in 5 of the top 10 findings is a rule that has actually drifted**, about 1/3 are duplicate copies that still agree today, and the rest are unrelated look-alikes you can mute once with `dv verdict`.

## What You Will See Day to Day

| Situation | Typical result | Recommended workflow |
|---|---|---|
| **True divergences (Top-10)** | ~2 of every 10 top findings are real mismatches | Focus first on numeric differences (`[numeric_diff]`) and high structural-similarity badges; review with `REVIEW.md` and your Coding Agent |
| **Same rule, currently in sync** | ~1/3 are duplicated rules that still agree today | Note the risk; PR audits will highlight them again whenever related lines change |
| **Unrelated look-alikes (noise)** | The rest are legitimately separate implementations | Run `dv verdict <key> --verdict unrelated --note "..."` once (commit `ledger.feedback_path` to mute across team PRs too) |
| **With optional AI triage** | Catches 92%+ of real top-10 mismatches, but over-flags negative-heavy sets | Treat AI output as a first-pass queue, not a final automated arbiter |

## What It Catches vs. What It Misses

**Good at catching:**

- **Renamed copies of the same rule**: When two functions read or write the same fields, enum values, or numeric constants (for example `0.13` vs `0.08`), the default scan links them.
- **Same-named functions across files**: Functions like `calc_tax` or `calculate_fee` spread across modules are paired automatically by the default scan.
- **Longer copy-pasted logic with renamed variables**: Enable opt-in `ast_shape` to match control-flow structure even when both variable and field names were changed.

**Known limitations:**

- **Very short one-line expressions**: For example, `x * 0.13` vs `x * 0.15` with no shared field names or branching has too little signal to flag reliably.
- **Short renamed copies**: When a short copy is renamed and shares few fields or constants, it can be missed.
- **Cross-line string concatenation & complex macros**: Literal scanning is intentionally lightweight and line-based, without executing code or expanding complex macros.
- **Ranking ceiling**: Real forks with very few shared constants can still sit behind larger groups of similar APIs (median rank 55 in our historical fix-commit study).
- **No auto-fix & no legacy snapshot migration**: Format changes bump version numbers rather than silently migrating or mixing old snapshots.

## Verify on Your Own Repository

- **Check for recall regressions**: Run `dv bench --repo . --index index.scip` (offline, fixed seed; injects 5 mutation families to track recall).
- **Measure real precision**: After labeling a small batch, run `dv eval --snapshot <name> --labels labels.jsonl`.

<a id="bun-case-study"></a>

## Real-World Open-Source Results

The findings below come from static code comparisons on real open-source repositories; whether any difference is intentional is for each project's maintainers to decide.

| Project | Scan Scope | Time & Memory | Top-10 Results |
|---|---|---|---|
| [oven-sh/bun](https://github.com/oven-sh/bun/tree/f4d77acea0cafb126149762d7b155707ac7d99ec) `@ f4d77acea` (Rust, full `src/`) | ~109k functions (4,004 files) | **~4 s** / 570 MB | **7/10 true duplicates**, including **3 drifted rules**, **0 pure false positives** |
| [honojs/hono](https://github.com/honojs/hono/tree/v5.0.5) `@ v5.0.5` (`10314ab3b`, TypeScript Web framework) | 591 functions (280 files) | **0.1 s** / 24 MB | **7/10 true duplicates**, including **2 drifted rules**, **0 pure false positives** |
| [facebook/react](https://github.com/facebook/react/tree/v19.3.1/compiler/packages/babel-plugin-react-compiler) `@ v19.3.1` (`61aa00df8`, `babel-plugin-react-compiler`, TS) | 1,049 functions (136 files) | **0.2 s** / 62 MB | **2 logic inconsistencies** surfaced in top 10 |

Note: All numbers above were measured with `dv v0.4.3` on the exact commits/tags listed. For a repo as large as `bun`, the one-time `rust-analyzer scip` indexing step takes ~4m 21s and ~5.6 GB of memory (producing a 412 MB `.scip` file). Once indexed, `dv` scans the full repo in ~4 s — or ~1.7 s when scoped to core modules.

### 6 Concrete Real-World Examples

1. **Bun — Test file discovery filters out different files** (`find_programs`, full #1)
   Three test helper modules copied the same directory-walking function. The copy under `bind` adds an extra check to skip declaration files of another kind ([`src/sema/bind/source_tests/support/mod.rs:202-227`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/sema/bind/source_tests/support/mod.rs#L202-L227)), while the other two copies omit it ([`src/sema/file_analysis/source_tests/support/mod.rs:281-305`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/sema/file_analysis/source_tests/support/mod.rs#L281-L305), [`src/sema/parser/tests/tree_support/mod.rs:123-147`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/sema/parser/tests/tree_support/mod.rs#L123-L147)).

2. **Bun — Missing `__proto__` guard on object property keys** (`lower_object_property_key`, full #2)
   Two functions convert JS object property keys. One explicitly guards against computed `["__proto__"]` keys ([`src/react_compiler/lowering/build_hir/helpers.rs:1158-1192`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/react_compiler/lowering/build_hir/helpers.rs#L1158-L1192)), while the other omits that guard and classifies identifier-like strings differently ([`src/react_compiler/lowering/build_hir/function.rs:355-410`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/react_compiler/lowering/build_hir/function.rs#L355-L410)).

3. **Bun — Two HTML tag lists have drifted out of sync** (`HTML_TAGS` vs `HTML_TAG`, full #9)
   The formatter and linter each maintain their own HTML tag allowlist: one has 151 tags (including `fencedframe`, `geolocation`, `selectedcontent` in [`src/format/html/data.rs:455-608`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/format/html/data.rs#L455-L608)), while the other has 149 tags (including `element` in [`src/lint/react/a11y.rs:29-179`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/lint/react/a11y.rs#L29-L179)).

4. **Bun — Fallback package naming logic differs between download and extraction** (core modules #6)
   Dependency resolution and tarball extraction each implement "derive a fallback package name from a URL" separately: one accepts any URL scheme and falls back to `unnamed-package` ([`src/install/dependency.rs:551-568`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/install/dependency.rs#L551-L568)), while the other only handles `http`/`https`, uses a different safety check, and falls back to `package` ([`src/install/extract_tarball.rs:175-219`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/install/extract_tarball.rs#L175-L219)).

5. **Hono — SSR and browser DOM handle `<title>` / `<script>` differently** (#3 & #4)
   Server-side rendering skips hoisting when already inside `<head>` ([`src/jsx/intrinsic-element/components.ts:121-149`](https://github.com/honojs/hono/blob/10314ab3bf8d90105a520dda1090aebeafc322e8/src/jsx/intrinsic-element/components.ts#L121-L149)), while the browser DOM version only checks for `svg` on `<title>` and omits the `'head'` check on `<script>` ([`src/jsx/dom/intrinsic-element/components.ts:257-282`](https://github.com/honojs/hono/blob/10314ab3bf8d90105a520dda1090aebeafc322e8/src/jsx/dom/intrinsic-element/components.ts#L257-L282)).

6. **React Compiler — Two passes detect `useMemo` / `useCallback` differently** (#6)
   The source validator's own comment states it mirrors the cleanup pass, yet it only matches raw identifier names like `useMemo`/`useCallback`/`React.*` ([`src/Validation/ValidateSourceLocations.ts:71-97`](https://github.com/facebook/react/blob/61aa00df822d0eb76d0362eb8b6fdd3527693efe/compiler/packages/babel-plugin-react-compiler/src/Validation/ValidateSourceLocations.ts#L71-L97)), whereas the cleanup pass resolves imports and aliases ([`src/Inference/DropManualMemoization.ts:126-185`](https://github.com/facebook/react/blob/61aa00df822d0eb76d0362eb8b6fdd3527693efe/compiler/packages/babel-plugin-react-compiler/src/Inference/DropManualMemoization.ts#L126-L185)).

### Running on a Large Rust Repository

For large Rust workspaces with C++/FFI dependencies or a pinned nightly `rust-toolchain.toml`, disable build scripts and proc macros when generating `.scip`, then slice by module in `dv`:

```sh
git clone --depth 1 https://github.com/oven-sh/bun.git bun
printf '{"cargo":{"buildScripts":{"enable":false}},"procMacro":{"enable":false}}\n' > ra-config.json

# 1. Build the binary SCIP index once (use stable to skip nightly/cross-target downloads)
(cd bun && RUSTUP_TOOLCHAIN=stable rust-analyzer scip . \
  --output ../bun.scip \
  --config-path ../ra-config.json \
  --exclude-vendored-libraries)

# 2. Slice to core modules and cap review pack output (dv-domain.json)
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
<summary>Detailed evaluation methodology & raw metrics (for researchers)</summary>

We measure **synthetic recall** (`dv bench`) and **real-world precision** (`dv eval`) separately. Never treat one as a substitute for the other.

### 3-Family Isolated Blind Evaluation Methodology (`v0.4.2 → v8`)

To measure `v8` (`fieldset@8` + `overlap@8` + `ast_engine`) speed and ranking quality on real codebases, we ran an isolated blind evaluation comparing `v0.4.2` and `v8` across **3 real open-source repositories / 4 suites** (Rust and TypeScript):

- **Corpora**:
  - [oven-sh/bun](https://github.com/oven-sh/bun/tree/f4d77acea0cafb126149762d7b155707ac7d99ec) `@ f4d77acea` (Rust, full `src/`: 4,004 docs / 109,223 units / **412 MB `.scip`** → 5,016 candidates; core domain slice `install/resolver/http/url/semver/sql/bundler`: 7,093 units → 582 candidates). Indexed with `rust-analyzer 1.100.1`, `RUSTUP_TOOLCHAIN=stable`, `buildScripts` and `procMacro` disabled; because `vendor/lolhtml` is absent, `cargo metadata` fell back to `--no-deps`.
  - [honojs/hono](https://github.com/honojs/hono/tree/v5.0.5) `@ v5.0.5` (`10314ab3b`, TypeScript Web framework: 280 docs / 591 units → 114 candidates).
  - [facebook/react](https://github.com/facebook/react/tree/v19.3.1/compiler/packages/babel-plugin-react-compiler) `@ v19.3.1` (`61aa00df8`, `babel-plugin-react-compiler`, TypeScript compiler: 136 docs / 1,049 units → 120 candidates).
- **Blind pool & adjudication**: **172** deduplicated top-ranked candidates across versions, stripped of version/score/rank metadata; independently judged by **Claude Opus 5.5** and **Gemini Neon**, with **GLM-5.4** blindly adjudicating all **21 disagreements**.
- **Calibration & IRR**: **12/12 (100%)** exact 4-class match on human-verified `divergence` self-check anchors; raw agreement **87.79%** (151/172), unweighted Cohen's κ = **0.7931**, linear-weighted κ = **0.8142**, quadratic-weighted κ = **0.8315**, `inconsistent` consensus F1 = **0.8421**.

### Cross-Repo `v0.4.2 → v8` Performance & Ranking Comparison

Measured on the same offline `.scip` indexes and hardware (one-time `rust-analyzer scip` index for `oven-sh/bun`: **4m 21s**, **5.6 GB** peak RSS, `5,248 .rs → 412 MB bun.scip`):

| Repository / Slice | Scale (docs / units → cands) | Time / Peak RSS (`v0.4.2 → v8`) | Ranking & Quality (`v0.4.2 → v8`) |
|---|---|---|---|
| [oven-sh/bun](https://github.com/oven-sh/bun/tree/f4d77acea0cafb126149762d7b155707ac7d99ec) `@ f4d77acea` full `src/` | 4,004 / 109,223 → 5,016 | `3.60 s / 566.8 MB` (`merge 118 ms`) → **`3.97 s / 570.1 MB`** (`merge 21 ms`, **5.6× faster merge**; Pass-2 direct call edges add `dataset 0.96 s → 1.41 s`) | Top-10 real duplicates **6/10 → 7/10**, consensus divergences **2/10 → 3/10**, pure FP **0/10**, `nDCG@10` **`0.4914 → 0.5573` (+0.0659)** |
| [oven-sh/bun](https://github.com/oven-sh/bun/tree/f4d77acea0cafb126149762d7b155707ac7d99ec) `@ f4d77acea` domain slice | 7,093 units → 582 | `1.65 s / 142.5 MB` → **`1.69 s / 143.9 MB`** (`merge 6 ms → 2 ms`) | `nDCG@10` **`0.1230 → 0.3542` (+0.2312)**, Top-10 real duplicates **2/10 → 3/10**, consensus divergences **0/10 → 1/10** |
| [honojs/hono](https://github.com/honojs/hono/tree/v5.0.5) `@ v5.0.5` (`10314ab3b`) | 280 / 591 → 114 | `0.10 s / 22.5 MB` → **`0.11 s / 24.4 MB`** | Top-10 **7/10** real duplicates (**2/10** divergences, **0** pure FP); Top-25 duplicates **10/25 → 12/25**, divergences **3/25 → 4/25**, `nDCG@25` **`0.5545 → 0.6465` (+0.0920)** |
| [facebook/react](https://github.com/facebook/react/tree/v19.3.1/compiler/packages/babel-plugin-react-compiler) `@ v19.3.1` (`61aa00df8`, `babel-plugin-react-compiler`) | 136 / 1,049 → 120 | `0.18 s / 54.2 MB` → **`0.22 s / 62.5 MB`** | Top-10 **2/10** consensus divergences (`nDCG@10` `0.7370 → 0.6987`, `nDCG@25` `0.8149 → 0.7384` — minor trade-off reported transparently) |

Additional source-verified cases from the blind evaluation:

- **`oven-sh/bun` — `is_valid_component_params` (full #25, promoted from `v0.4.2` >30)**: [`src/lint/react_compiler/program.rs:470-497`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/lint/react_compiler/program.rs#L470-L497) checks `!is_valid_props_annotation`, `!second.is_rest()`, and `!is_assignment_pattern(second)`, while [`src/react_compiler/program.rs:964-983`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/react_compiler/program.rs#L964-L983) omits those checks.
- **`oven-sh/bun` — TLS handshake failure path (domain slice #2, promoted from `v0.4.2` #4)**: [`src/http/ProxyTunnel.rs:180-199`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/http/ProxyTunnel.rs#L180-L199) checks `peer_sent_certificate` and falls back to `Error::TLSHandshakeFailed`, while [`src/http/HTTPContext.rs:1360-1367`](https://github.com/oven-sh/bun/blob/f4d77acea0cafb126149762d7b155707ac7d99ec/src/http/HTTPContext.rs#L1360-L1367) calls `handshake_failure(handshake_error.error_no)` directly (blind panel adjudicated the full handler pair as `consistent`, with a localized failure-branch difference).
- **`honojs/hono` — RFC 9110 `Connection` header handling (#24, promoted from `v0.4.2` #28)**: in `src/helper/proxy/index.ts`, request path `buildRequestInitFromRequest` ([`src/helper/proxy/index.ts:50-91`](https://github.com/honojs/hono/blob/10314ab3bf8d90105a520dda1090aebeafc322e8/src/helper/proxy/index.ts#L50-L91), [`L60-74`](https://github.com/honojs/hono/blob/10314ab3bf8d90105a520dda1090aebeafc322e8/src/helper/proxy/index.ts#L60-L74)) throws `HTTPException(400)` on invalid header tokens, while response path `proxy` ([`src/helper/proxy/index.ts:160-211`](https://github.com/honojs/hono/blob/10314ab3bf8d90105a520dda1090aebeafc322e8/src/helper/proxy/index.ts#L160-L211), [`L186-195`](https://github.com/honojs/hono/blob/10314ab3bf8d90105a520dda1090aebeafc322e8/src/helper/proxy/index.ts#L186-L195)) silently filters invalid tokens.
- **`honojs/hono` — Route prefix length (#25)**: [`src/utils/mount.ts:14-51`](https://github.com/honojs/hono/blob/10314ab3bf8d90105a520dda1090aebeafc322e8/src/utils/mount.ts#L14-L51) (`getPathPrefixLength`) throws on optional regex params (`:id{...}?`) and duplicate param names and uses cached `matchResult`, while [`src/helper/route/index.ts:107-144`](https://github.com/honojs/hono/blob/10314ab3bf8d90105a520dda1090aebeafc322e8/src/helper/route/index.ts#L107-L144) (`basePath`) re-runs regex matching against `c.req.path` without those guards.
- **`facebook/react` — Mutable effect classification (#1)**: [`src/HIR/HIR.ts:1550-1577`](https://github.com/facebook/react/blob/61aa00df822d0eb76d0362eb8b6fdd3527693efe/compiler/packages/babel-plugin-react-compiler/src/HIR/HIR.ts#L1550-L1577) (`isMutableEffect`) returns `true` for `Effect.Capture`, whereas [`src/Inference/InferMutationAliasingEffects.ts:2850-2874`](https://github.com/facebook/react/blob/61aa00df822d0eb76d0362eb8b6fdd3527693efe/compiler/packages/babel-plugin-react-compiler/src/Inference/InferMutationAliasingEffects.ts#L2850-L2874) (`isKnownMutableEffect`) returns `false` (may be intentional given the `Known` distinction; noted objectively for maintainer review).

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
