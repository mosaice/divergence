# How Detection Works & Parameters

`dv` combines a few deterministic signals to find places that may implement the same business rule, then ranks the most suspicious ones to the top. Everything runs locally with sensible defaults — no tuning required to get started.

## What Each Detection Layer Looks For

| Layer | Default? | Plain-language summary |
|---|---|---|
| `samename` | Yes | **Same function name**: Matches functions/methods with identical names across ≥2 files (e.g., `calculate_tax` in multiple modules). |
| `fieldset` | Yes | **Shared fields & constants**: Even if a function was renamed, it links functions that touch the same fields, enum values, or numeric literals (e.g., `subtotal`/`region` and `0.13`), while filtering out trivial getters and CLI wiring. |
| `ast_shape` | Opt-in | **Similar control-flow skeleton**: Even if both function names and variable names were changed, it catches longer functions with very similar branching structure. |

## When Should You Enable `ast_shape`?

Turn on `ast_shape` when you suspect **copy-pasted multi-branch logic where identifiers and field names were renamed**.

It is opt-in by default because boilerplate-heavy or CRUD codebases often share similar `if/else` shapes, which adds noise. Keeping `samename` + `fieldset` as the default gives a better signal-to-noise ratio.

=== "One-off run"

    ```sh
    dv scan --layers samename,fieldset,ast_shape
    ```

=== "In `divergence.json`"

    ```json
    {
      "layers": [
        { "name": "samename" },
        { "name": "fieldset" },
        { "name": "ast_shape" }
      ]
    }
    ```

## How Candidates Are Merged & Ranked

The merger (`overlap`) combines heavily overlapping groups from different layers into one candidate, then ranks them using three simple rules:

1. **Stronger evidence first**: `fieldset` / `ast_shape` matches rank ahead of name-only matches, and cross-file groups rank ahead of same-file groups.
2. **Numeric or literal differences float up**: When two similar functions disagree on a number or constant (`[numeric_diff]`), they are much more likely to be a real drift.
3. **Boilerplate & normal wiring sink**: Pure getters, shared base-class implementations, and producer/consumer pairs are pushed down to cut noise.

---

<details markdown="1">
<summary>Internal implementation, ranking formula & default parameters (for contributors)</summary>

Algorithms are pure functions taking `(data, params)` and returning contract-validated groups or candidates. Only the current version of each algorithm is kept in the tree.

### Current Implementations

| Kind | Name@Version | Rust path | Python workbench path | Default? |
|---|---|---|---|---|
| Layer | `samename@1` | `rust/src/algo/samename.rs` | `workbench/src/divergence/algorithms/samename/v1.py` | Yes |
| Layer | `fieldset@8` | `rust/src/algo/fieldset/mod.rs` (+ `literals.rs`) | `workbench/src/divergence/algorithms/fieldset/v8.py` | Yes |
| Layer | `ast_shape@1` | `rust/src/algo/ast_shape.rs` | `workbench/src/divergence/algorithms/ast_shape/v1.py` | Opt-in |
| Layer | `name_sim@2` | — *(Python workbench only; not in `dv layers`)* | `workbench/src/divergence/algorithms/name_sim/v2.py` | Opt-in (workbench) |
| Merge | `overlap@8` | `rust/src/algo/overlap.rs` | `workbench/src/divergence/algorithms/merge/overlap_v8.py` | Yes |

### Implementation Revisions

- **Rust (`rust/src/settings.rs`)**: Uses explicit semantic `*_IMPL_REV` constants (`samename@1:rev2`, `fieldset@8:rev1`, `ast_shape@1:rev3`, `overlap@8:rev1`) hashed into the revision ID so formatting or doc-comment edits do not silently invalidate snapshot comparability.
- **Python workbench**: Computes `impl_sha` from the module source plus declared `SOURCES`.

### Cross-Language v8 Parity Contracts (`INV-12`)

The Rust engine and Python workbench enforce identical deterministic semantics (guarded by L1 golden vectors in `fixtures/ast_cases.json` and the 10/10 L2 offline differential check in `scripts/parity_check.py`):

- **AST engine (`ast_engine`)**: Nested-function-isolated tree 2-gram `skel`, canonical `BOOL` tokens, compound assignment (`+=`) LHS recorded as both write and read keys, overlap- and span-distance-based `extract_function` selection, and `-0.0` normalized to `+0.0`.
- **Rounding & numeric diffs**: Exact-decimal `round4` ties-to-even; canonical `diff_nums` formatting sorted lexicographically.
- **`samename@1`**: Skips empty-range occurrences.
- **`fieldset@8`**: Aligned `short_name`, `feat_name` tie-break, decoupled `best_dec`, cross-pair lex-sorted `diff_nums`, plus `v8` signals and AST extraction rules:
  - **`h3_perf`**: `overlap@8` uses an inverted `MemberKey` postings index when `cross_layer_overlap_min > 0.0` (brute-force pair enumeration fallback when `<= 0.0`), producing bit-identical merge order.
  - **`h1a_strict`**: Pass-2 `.scip` `call_edges` extraction (`for_each_call_document` / `peek_doc_relative_path` in Rust; Pass-2 `iter_docs()` in Python `fieldset/core.py`) marks `direct_call = true` when strict unidirectional call edges (XOR) cover at least half of all member pairs (`unidir_pairs > 0 && unidir_pairs * 2 >= total_pairs`); in `overlap@8`, disables `effective_num_diff` and applies `-0.14` to `rank_strength`.
  - **`h2a_soft2`**: `fieldset@8` marks `single_lit_only = true` when a group has zero shared symbols and exactly one shared literal (`syms.is_empty() && lits.len() == 1`); in `overlap@8`, triggers `demote_single_lit` (exempt if multi-layer or `ast_skel_sim >= 0.65 && ast_dec_shared >= 2`), disabling `effective_num_diff` and applying `-0.14` to `rank_strength`.
  - **`h1b`**: `record_destructuring_keys` records read keys from Rust `struct_pattern` (`field_pattern`) and JS/TS `object_pattern` (`shorthand_property_identifier_pattern`, `object_assignment_pattern`, `pair_pattern`).
  - **`h1c_guard`**: `match_arm` patterns call `collect_decision` on guard conditions and `collect_decision_literals` on the pattern (skipping the guard subtree), allowing Rust byte-string literals (`b"..."`) for decision literals while keeping key extraction strict.
- **`ast_shape@1`**: `top`-only edge retention, working rare-shingle fallback, and `;shingles:` suffix in `evidence`.
- **`overlap@8`**: Full 9-tuple tie-breaker (including `score_position` normalization and `has_literals`), clean truncated `evidence`, omitted members preserved in `omitted`, plus `direct_call` and `demote_single_lit` demotions.

### `overlap@8` Ranking Formula

Cross-layer groups merge via cluster-level **complete-link** Jaccard overlap (`>= cross_layer_overlap_min`, postings-indexed when `> 0.0`). Ranking orders by:

1. Evidence tier (`fieldset` or `ast_shape` ahead of `samename`-only)
2. Cross-file groups ahead of same-file groups
3. `rank_strength`:
   ```text
   effective_num_diff = numeric_diff && !producer_consumer && !direct_call && !demote_single_lit
   demote_single_lit  = all_fieldset_single_lit && !has_samename && !has_ast_shape
                        && !(ast_skel_sim >= 0.65 && ast_dec_shared >= 2)

   strength
     - 0.005 * (size - 2)
     + 0.04  * (multi_layer)
     + 0.08  * (effective_num_diff)
     + 0.10  * ast_skel_sim
     - 0.12  * (ast_dec_shared == 0, when AST parsed)
     - 0.08  * (same_base_impl)
     - 0.14  * (producer_consumer)
     - 0.14  * (direct_call)
     - 0.14  * (demote_single_lit)
   ```
4. Tie-breakers: `numeric_diff`, literal presence, `literal_diff`, normalized per-source score, ascending `size`, sorted member strings.

### Default Parameter Table

| Owner | Parameter | Default | Constraint / Notes |
|---|---|---|---|
| `samename@1` | `min_files` | `2` | ≥ 2 |
| `fieldset@8` | `min_shared` | `2` | ≥ 1 (symbol + literal features; Py/TS/Rust lexing) |
| | `max_df` | `0.0002` | ≥ 0 |
| | `max_df_abs` | `500` | ≥ 1 |
| | `df_floor` | `8` | ≥ 1 |
| | `top` | `2000` | ≥ 1 |
| | `max_group` | `30` | ≥ 2 |
| | `ast_gate` | `true` | Drops pure getter / CLI wiring shells when AST parsed ≥ 2 |
| `ast_shape@1` | `min_shingles` / `min_sim` / `max_df` / `max_df_abs` / `df_floor` / `top` / `max_group` | `8` / `0.65` / `0.05` / `200` / `8` / `500` / `20` | Normalized AST 2-gram skeleton |
| `overlap@8` | `cross_layer_overlap_min` | `0.5` | 0..1 (Jaccard) |
| | `max_members` | `30` | ≥ 2 |
| `bundle` | `context` / `member_lines` / `max_members` / `max_lines` / `types` / `limit` | `15` / `120` / `16` / `900` / `true` / `0` | `limit` does not enter fingerprint |
| `diff` | `match_overlap_min` | `0.5` | 0..1 |

### Changing an Algorithm

1. Behavior changed → bump `VERSION` and replace the old version (do not keep legacy versions side by side).
2. In Rust, bump the corresponding `*_IMPL_REV` constant in `rust/src/settings.rs` when semantics change.
3. Schema changed → bump `spec/protocol.json` `versions.*` and update tests/docs in the same PR.

</details>
