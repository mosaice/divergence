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

## Million-Line Real-World Case Study: `oven-sh/bun`

To test `dv`'s speed and signal quality on a large AI-rewritten Rust codebase, we ran it on `oven-sh/bun @ f4d77acea` (2026-12-23, **5,248 `.rs` files** under `src/` following Bun's Zig → Rust rewrite).

- **Setup & reproducibility**: `dv 0.4.2`, `rust-analyzer 1.100.1`, `RUSTUP_TOOLCHAIN=stable`, with `buildScripts` and `procMacro` disabled (skipping nightly downloads and C++/JSC builds). Because `vendor/lolhtml` is not checked in, `cargo metadata` fell back to `--no-deps` while still indexing 4,004 documents.
- **Note**: Findings below report **observed static differences and duplications**; whether a difference is intentional is for the repository's maintainers to decide.

### Scale & Performance

| Stage | Wall time | Peak memory (RSS) | Scale |
|---|---:|---:|---|
| `rust-analyzer scip` (one-time index) | 4m 21s | 5.6 GB | 5,248 `.rs` → **412 MB `bun.scip`** |
| `dv 0.4.2` full `src/` | **2.96 s** (dataset 0.81s / layers 1.02s / merge 0.11s / bundles 1.02s) | **584 MB** | 4,004 docs / 109,223 units → **5,016 candidates** |
| `dv 0.4.2` domain slice (`install` / `resolver` / `http` / `url` / `semver` / `sql` / `bundler`, etc.) | **1.31 s** | **150 MB** | 8,682 units → **697 candidates** |

### Top-Ranked Sample Review

We did **not** manually inspect all 5,016 candidates. Following real-world triage usage, we reviewed the contiguous **top 10** from the full scan and the contiguous **top 12** from the domain slice (22 total):

| Sample | Diverged (same rule, different behavior) | Duplicated (same rule, currently identical) | Shared data structure, different rule | Pure false positive (coincidence) |
|---|---:|---:|---:|---:|
| Full `src/` (top 10) | **2** | **4** | 4 | **0** |
| Domain slice (top 12) | **2** | **3** | 5 | 2 |

Takeaway: **6/10** in the full scan's top 10 are real duplicates (**2** with different behavior, **0** pure false positives), and **5/12** in the domain slice's top 12 are real duplicates (**2** with different behavior). The examples below also include two bonus checks from the full scan's top 15 (#11 `HTML_TAGS` and #15 `civil_from_days`).

### Representative Verified Examples

1. **`lower_object_property_key` (full #2, `__proto__` guard & classification difference)**:
   `src/react_compiler/lowering/build_hir/helpers.rs:1158-1192` (line 1166) explicitly guards `!(computed && s.eql_comptime(b"__proto__"))` and always emits `ObjectPropertyKey::String`, whereas `src/react_compiler/lowering/build_hir/function.rs:355-410` (lines 365–374) omits that guard and classifies non-computed identifier-like `EString` keys as `Identifier`.
2. **TLS handshake failure handling difference (domain #6)**:
   On `!handshake_success`, `src/http/ProxyTunnel.rs:180-199` checks `peer_sent_certificate` and falls back to `Error::TLSHandshakeFailed` when no certificate was sent, while `src/http/HTTPContext.rs:1360-1367` calls `handshake_failure(handshake_error.error_no)` directly.
3. **HTML tag list drift (full #11 bonus check)**:
   `src/format/html/data.rs:455-608` (`HTML_TAGS`, **151** entries including `fencedframe`, `geolocation`, `selectedcontent`) vs `src/lint/react/a11y.rs:29-179` (`HTML_TAG`, **149** entries including `element`).
4. **Cross-crate duplicated date conversion (full #15 bonus check)**:
   `src/bun_core/util.rs:2444-2455` (`civil_from_days`) and `src/s3_signing/credentials.rs:878-896` (`epoch_to_utc_components`) duplicate the same Howard Hinnant `civil_from_days` algorithm across two crates.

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
