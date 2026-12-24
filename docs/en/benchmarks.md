# Benchmarks & Limitations

We measure **synthetic recall** (`dv bench`) and **real-world precision** (`dv eval`) separately. Never treat one as a substitute for the other.

## Real-World Top-10 Precision (6 Open-Source Repositories)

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

## LLM Judge Calibration

Against the same adjudicated labels (106 candidates total: 60 top-10 + 50 negative-heavy sample):

- **Top-10 (60 candidates)**: `inconsistent` precision **75.0%**, recall **92.3%**; 3-class agreement 46/60 (76.7%, κ = 0.649).
- **Negative-heavy 50-sample**: 3-class agreement 29/50 (58.0%, κ = 0.253); binary `fork` precision **29.6%**, recall **100%** (tends to over-flag parallel implementations as forks).

**Takeaway**: LLM judging works well as a **first-pass triage queue** in the top candidates, not as a final automated arbiter. Human review (`dv verdict`) remains authoritative.

## Historical Fix Recall

On 20 historical bug-fix commits across the same 6 repositories where one fix touched ≥2 functions (scanned at the parent commit):

- **Found anywhere**: 11 / 20
- **`recall@10`**: 0.10 (`recall@25`: 0.25, `recall@50`: 0.25)
- **Median rank**: 55

**Diagnosis**: Ranking is the primary bottleneck — real divergent rules with few shared literals or symbols are often outranked by larger parallel API groups.

## Synthetic Clone Recall (`dv bench`)

`dv bench` injects 5 mutation families (`copy`, `rename`, `rename_fields`, `const_change`, `rename_fields_const`) one clone at a time into a corpus to catch regressions:

| Fixture | Layer | copy / rename / rename_fields / const_change / rename_fields_const |
|---|---|---|
| `fixtures/tiny` | `samename@1` | 1.0 / 0.0 / 0.0 / 0.0 / 0.0 |
| `fixtures/tiny` | `fieldset@7` | 0.6667 / 0.6667 / 0.6667 / 0.6667 / 0.6667 |
| `examples/shop` | `samename@1` | 1.0 / 0.0 / 0.0 / 0.0 / 0.0 |
| `examples/shop` | `fieldset@7` | 1.0 / 1.0 / 1.0 / 1.0 / 1.0 |
| `examples/shop` | `ast_shape@1` | 1.0 / 1.0 / 1.0 / 1.0 / 1.0 |

## Known Limitations

- **Very short expressions** (`x * 0.13` vs `x * 0.15`) without shared field symbols or literals have no reliable signal for `fieldset@7` and fall below `ast_shape@1`'s minimum shingle threshold (`min_shingles=8`).
- **Renamed copies** are missed by `samename@1`; enable opt-in `ast_shape@1` for longer structural clones.
- **Line-based literal scanning** does not evaluate cross-line string concatenation or complex macro expansions.
- **No auto-fix & no legacy snapshot migration**: protocol/schema changes bump versions rather than migrating old snapshots.
