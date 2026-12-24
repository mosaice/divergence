# Algorithms & Parameters

Algorithms are pure functions taking `(data, params)` and returning contract-validated groups or candidates. Only the current version of each algorithm is kept in the tree.

## Current Implementations

| Kind | Name@Version | Rust path | Python workbench path | Default? |
|---|---|---|---|---|
| Layer | `samename@1` | `rust/src/algo/samename.rs` | `workbench/src/divergence/algorithms/samename/v1.py` | Yes |
| Layer | `fieldset@7` | `rust/src/algo/fieldset/mod.rs` (+ `literals.rs`) | `workbench/src/divergence/algorithms/fieldset/v7.py` | Yes |
| Layer | `ast_shape@1` | `rust/src/algo/ast_shape.rs` | `workbench/src/divergence/algorithms/ast_shape/v1.py` | Opt-in |
| Layer | `name_sim@2` | — *(Python workbench only; not in `dv layers`)* | `workbench/src/divergence/algorithms/name_sim/v2.py` | Opt-in (workbench) |
| Merge | `overlap@7` | `rust/src/algo/overlap.rs` | `workbench/src/divergence/algorithms/merge/overlap_v7.py` | Yes |

## Implementation Revisions

- **Rust (`rust/src/settings.rs`)**: Uses explicit semantic `*_IMPL_REV` constants (`samename@1:rev1`, `fieldset@7:rev1`, `ast_shape@1:rev1`, `overlap@7:rev1`) hashed into the revision ID so formatting or doc-comment edits do not silently invalidate snapshot comparability.
- **Python workbench**: Computes `impl_sha` from the module source plus declared `SOURCES`.

## `overlap@7` Ranking Formula

Cross-layer groups merge via cluster-level **complete-link** Jaccard overlap (`>= cross_layer_overlap_min`). Ranking orders by:

1. Evidence tier (`fieldset` or `ast_shape` ahead of `samename`-only)
2. Cross-file groups ahead of same-file groups
3. `rank_strength`:
   ```text
   strength
     - 0.005 * (size - 2)
     + 0.04  * (multi_layer)
     + 0.08  * (numeric_diff && !producer_consumer)
     + 0.10  * ast_skel_sim
     - 0.12  * (ast_dec_shared == 0, when AST parsed)
     - 0.08  * (same_base_impl)
     - 0.14  * (producer_consumer)
   ```
4. Tie-breakers: `numeric_diff`, literal presence, `literal_diff`, normalized per-source score, ascending `size`, sorted member strings.

## Default Parameter Table

| Owner | Parameter | Default | Constraint / Notes |
|---|---|---|---|
| `samename@1` | `min_files` | `2` | ≥ 2 |
| `fieldset@7` | `min_shared` | `2` | ≥ 1 (symbol + literal features; Py/TS/Rust lexing) |
| | `max_df` | `0.0002` | ≥ 0 |
| | `max_df_abs` | `500` | ≥ 1 |
| | `df_floor` | `8` | ≥ 1 |
| | `top` | `2000` | ≥ 1 |
| | `max_group` | `30` | ≥ 2 |
| | `ast_gate` | `true` | Drops pure getter / CLI wiring shells when AST parsed ≥ 2 |
| `ast_shape@1` | `min_shingles` / `min_sim` / `max_df` / `max_df_abs` / `df_floor` / `top` / `max_group` | `8` / `0.65` / `0.05` / `200` / `8` / `500` / `20` | Normalized AST 2-gram skeleton |
| `overlap@7` | `cross_layer_overlap_min` | `0.5` | 0..1 (Jaccard) |
| | `max_members` | `30` | ≥ 2 |
| `bundle` | `context` / `member_lines` / `max_members` / `max_lines` / `types` / `limit` | `15` / `120` / `16` / `900` / `true` / `0` | `limit` does not enter fingerprint |
| `diff` | `match_overlap_min` | `0.5` | 0..1 |

## Changing an Algorithm

1. Behavior changed → bump `VERSION` and replace the old version (do not keep legacy versions side by side).
2. In Rust, bump the corresponding `*_IMPL_REV` constant in `rust/src/settings.rs` when semantics change.
3. Schema changed → bump `spec/protocol.json` `versions.*` and update tests/docs in the same PR.
