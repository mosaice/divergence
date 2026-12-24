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

`dv bench` injects 5 mutation families (`copy`, `rename`, `rename_fields`, `const_change`, `rename_fields_const`) one clone at a time into a corpus to catch regressions:

| Fixture | Layer | copy / rename / rename_fields / const_change / rename_fields_const |
|---|---|---|
| `fixtures/tiny` | `samename@1` | 1.0 / 0.0 / 0.0 / 0.0 / 0.0 |
| `fixtures/tiny` | `fieldset@7` | 0.6667 / 0.6667 / 0.6667 / 0.6667 / 0.6667 |
| `examples/shop` | `samename@1` | 1.0 / 0.0 / 0.0 / 0.0 / 0.0 |
| `examples/shop` | `fieldset@7` | 1.0 / 1.0 / 1.0 / 1.0 / 1.0 |
| `examples/shop` | `ast_shape@1` | 1.0 / 1.0 / 1.0 / 1.0 / 1.0 |

</details>
