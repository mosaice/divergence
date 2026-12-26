"""merge @v8：跨层重叠合并（倒排 postings + Jaccard）+ 分层保覆盖截断 + AST/SCIP 结构信号排序。

v8 改动（`combo_no_h3a`）：
- `h3_perf`：`cross_layer_overlap_min > 0` 时用成员倒排索引构建跨层边（`<= 0` 回退全对枚举），
  排序口径与全对算法逐位等价；
- `h1a_strict`：透传 `direct_call`（仅 `True` 时输出键），触发 `-0.14` 软罚并关闭 `effective_num_diff`；
- `h2a_soft2`：透传 `single_lit_only`（全 `fieldset` 来源均为单字面量且仅 `True` 时输出键）；
  若未被多来源或 AST（`ast_skel_sim >= 0.65` 且 `ast_dec_shared >= 2`）印证，则降权 `-0.14`
  并关闭 `effective_num_diff`。
"""
from collections import defaultdict

from ...model import cid_of, group_key, member_key, parse_member
from ...params import Spec
from .. import register_merge

_DEFAULTS = {
    "cross_layer_overlap_min": Spec(float, 0.5, min=0.0, max=1.0,
                                    doc="不同来源的组至少重叠多少（Jaccard）才并成一批"),
    "max_members": Spec(int, 30, min=2, doc="候选成员并集上限"),
}


def _ratio(a, b):
    inter = len(a & b)
    if not inter:
        return 0.0
    return inter / float(len(a | b))


_MIN_GROUPS_FOR_PERCENTILE = 5


def _score_position(score, ordered, index=None):
    """score 在该来源所有分数里的归一化分（0~1）。"""
    if len(ordered) <= 1:
        return score
    pos = index.get(score) if index is not None else ordered.index(score)
    pct = pos / float(len(ordered) - 1)
    if len(ordered) < _MIN_GROUPS_FOR_PERCENTILE:
        return round(0.5 * pct + 0.5 * score, 4)
    return pct


@register_merge
class MergeOverlapV8(object):
    NAME = "overlap"
    VERSION = 8
    TITLE = "跨层合并（倒排 Jaccard）+ 分层截断 + AST/SCIP 信号排序"
    PARAMS = _DEFAULTS

    def run(self, groups, params):
        items = []
        score_pool = defaultdict(set)
        for entry in groups or []:
            if not isinstance(entry, dict) or "source" not in entry or "group" not in entry:
                raise ValueError("merge 输入每组必须是 {source, group}")
            src = entry["source"]
            g = entry["group"]
            label = (src["name"], src["version"])
            members = sorted(dict.fromkeys(g.get("members") or []))
            score = round(max(0.0, min(1.0, float(g.get("score") or 0.0))), 4)
            score_pool[label].add(score)
            items.append({
                "source": {"name": src["name"], "version": src["version"]},
                "members": members,
                "keys": frozenset(member_key(m) for m in members),
                "score": score,
                "evidence": (g.get("evidence") or "").strip(),
                "extra": g.get("extra") or {},
            })
        items.sort(key=lambda it: (
            it["source"]["name"],
            it["source"]["version"],
            -it["score"],
            it["members"],
            it["evidence"],
        ))
        ordered_scores = {k: sorted(v) for k, v in score_pool.items()}
        score_index = {k: {sc: i for i, sc in enumerate(v)}
                       for k, v in ordered_scores.items()}
        for it in items:
            label = (it["source"]["name"], it["source"]["version"])
            it["norm"] = _score_position(it["score"], ordered_scores[label],
                                         score_index[label])

        parent = list(range(len(items)))
        members = {i: [i] for i in range(len(items))}

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        edge = {}
        edges = []
        min_overlap = params["cross_layer_overlap_min"]
        if min_overlap > 0.0:
            postings = defaultdict(list)
            for idx, it in enumerate(items):
                for k in it["keys"]:
                    postings[k].append(idx)
            seen = set()
            for group_idxs in postings.values():
                if len(group_idxs) < 2:
                    continue
                for a_pos in range(len(group_idxs)):
                    i = group_idxs[a_pos]
                    for b_pos in range(a_pos + 1, len(group_idxs)):
                        j = group_idxs[b_pos]
                        if items[i]["source"] == items[j]["source"]:
                            continue
                        pair = (i, j) if i < j else (j, i)
                        if pair in seen:
                            continue
                        seen.add(pair)
                        ratio = _ratio(items[pair[0]]["keys"], items[pair[1]]["keys"])
                        if ratio >= min_overlap:
                            edge[pair] = ratio
                            edges.append((ratio, pair[0], pair[1]))
        else:
            for i in range(len(items)):
                for j in range(i + 1, len(items)):
                    a, b = items[i], items[j]
                    if a["source"] == b["source"]:
                        continue
                    ratio = _ratio(a["keys"], b["keys"])
                    if ratio >= min_overlap:
                        edge[(i, j)] = ratio
                        edges.append((ratio, i, j))
        edges.sort(key=lambda x: (-x[0], x[1], x[2]))
        for _ratio_v, i, j in edges:
            ra, rb = find(i), find(j)
            if ra == rb:
                continue
            ok = True
            for x in members[ra]:
                for y in members[rb]:
                    if x > y:
                        x, y = y, x
                    if (x, y) not in edge:
                        ok = False
                        break
                if not ok:
                    break
            if not ok:
                continue
            parent[rb] = ra
            members[ra].extend(members.pop(rb))

        clusters = defaultdict(list)
        for i in range(len(items)):
            clusters[find(i)].append(items[i])

        out = []
        truncated_n = 0
        dropped_small = 0
        for cluster in clusters.values():
            cluster.sort(key=lambda c: (len(c["keys"]), c["source"]["name"],
                                        c["source"]["version"]))
            evidence, sources, extras = [], [], {}
            for c in cluster:
                tag = "%s:%s" % (c["source"]["name"], c["evidence"] or "-")
                if tag not in evidence:
                    evidence.append(tag)
                src = {"kind": "layer", "name": c["source"]["name"],
                       "version": c["source"]["version"], "score": c["score"],
                       "evidence": c["evidence"]}
                if c["extra"]:
                    src["extra"] = c["extra"]
                sources.append(src)
                if c["extra"]:
                    extras.setdefault(c["source"]["name"], {}).update(c["extra"])
            sources.sort(key=lambda s: (s["name"], s["version"]))

            union_members, used = [], set()
            canon_by_key = {}
            for c in cluster:
                for m in c["members"]:
                    key = member_key(m)
                    if key not in used:
                        used.add(key)
                        canon_by_key[key] = m
                        union_members.append(m)
            if len(union_members) < 2:
                dropped_small += 1
                continue
            omitted = []
            if len(union_members) > params["max_members"]:
                truncated_n += 1
                all_members = list(union_members)
                buckets = [list(c["members"]) for c in cluster]
                picked, picked_keys = [], set()
                row = 0
                while len(picked) < params["max_members"] and any(row < len(b) for b in buckets):
                    for b in buckets:
                        if row < len(b):
                            mk = member_key(b[row])
                            if mk not in picked_keys:
                                picked_keys.add(mk)
                                picked.append(canon_by_key[mk])
                        if len(picked) >= params["max_members"]:
                            break
                    row += 1
                for m in all_members:
                    if len(picked) >= params["max_members"]:
                        break
                    mk = member_key(m)
                    if mk not in picked_keys:
                        picked_keys.add(mk)
                        picked.append(m)
                union_members = picked
                omitted = [m for m in all_members if member_key(m) not in picked_keys]
            union_members.sort()

            names = []
            for s in sources:
                if s["name"] not in names:
                    names.append(s["name"])
            norm = max(it["norm"] for it in cluster)
            has_fieldset = "fieldset" in names
            has_samename = "samename" in names
            has_ast_shape = "ast_shape" in names
            tier = 0 if (has_fieldset or has_ast_shape) else 1
            fs_scores = [s["score"] for s in sources if s["name"] in ("fieldset", "ast_shape")]
            strength = max(fs_scores) if fs_scores else max(s["score"] for s in cluster)
            has_literals = any(
                "literals:" in (s.get("evidence") or "")
                or bool((s.get("extra") or {}).get("has_literals"))
                for s in sources)
            literal_diff = any(bool((s.get("extra") or {}).get("literal_diff"))
                               for s in sources)
            numeric_diff = any(
                bool((s.get("extra") or {}).get("numeric_diff"))
                or bool((s.get("extra") or {}).get("ast_num_diff"))
                for s in sources)
            diff_numbers = []
            for c in cluster:
                for num in ((c.get("extra") or {}).get("diff_numbers") or []):
                    if num not in diff_numbers and len(diff_numbers) < 6:
                        diff_numbers.append(num)
            same_base_impl = any(bool((s.get("extra") or {}).get("same_base_impl"))
                                 for s in sources)
            producer_consumer = any(bool((s.get("extra") or {}).get("producer_consumer"))
                                    for s in sources)
            direct_call = any(bool((s.get("extra") or {}).get("direct_call"))
                              for s in sources)
            skel_vals = [float(v) for s in sources
                         for v in [(s.get("extra") or {}).get("ast_skel_sim")]
                         if v is not None]
            ast_skel_sim = round(max(skel_vals), 4) if skel_vals else None
            dec_vals = [int(v) for s in sources
                        for v in [(s.get("extra") or {}).get("ast_dec_shared")]
                        if v is not None]
            ast_dec_shared = max(dec_vals) if dec_vals else None

            all_fieldset_single_lit = has_fieldset and all(
                (s.get("extra") or {}).get("single_lit_only") is True
                for s in sources if s["name"] == "fieldset"
            )
            single_lit_corroborated = (
                ast_skel_sim is not None and ast_skel_sim >= 0.65
                and ast_dec_shared is not None and ast_dec_shared >= 2
            )
            demote_single_lit = (
                all_fieldset_single_lit
                and not has_samename
                and not has_ast_shape
                and not single_lit_corroborated
            )
            effective_num_diff = (
                numeric_diff
                and not producer_consumer
                and not direct_call
                and not demote_single_lit
            )

            same_file = len({parse_member(m)[0] for m in union_members}) == 1
            multi_layer = (
                (has_fieldset and (has_samename or has_ast_shape))
                or (has_ast_shape and has_samename)
            )
            rank_strength = (
                strength
                - 0.005 * max(0, len(union_members) - 2)
                + (0.04 if multi_layer else 0.0)
                + (0.08 if effective_num_diff else 0.0)
                + (0.10 * ast_skel_sim if ast_skel_sim is not None else 0.0)
                - (0.12 if (ast_dec_shared is not None and ast_dec_shared == 0) else 0.0)
                - (0.08 if same_base_impl else 0.0)
                - (0.14 if producer_consumer else 0.0)
                - (0.14 if direct_call else 0.0)
                - (0.14 if demote_single_lit else 0.0)
            )
            extra = {"merged": extras, "truncated": bool(omitted),
                     "norm_score": round(norm, 4),
                     "strength": round(strength, 4),
                     "rank_strength": round(rank_strength, 4),
                     "same_file": same_file,
                     "has_literals": has_literals,
                     "literal_diff": literal_diff,
                     "numeric_diff": numeric_diff,
                     "same_base_impl": same_base_impl,
                     "producer_consumer": producer_consumer}
            if diff_numbers:
                extra["diff_numbers"] = diff_numbers
            if ast_skel_sim is not None:
                extra["ast_skel_sim"] = ast_skel_sim
            if ast_dec_shared is not None:
                extra["ast_dec_shared"] = ast_dec_shared
            if all_fieldset_single_lit:
                extra["single_lit_only"] = True
            if direct_call:
                extra["direct_call"] = True
            if omitted:
                extra["omitted"] = omitted
            cand = {
                "cid": "", "key": group_key(union_members), "layers": names,
                "sources": sources, "score": round(strength, 4),
                "size": len(union_members), "evidence": " | ".join(evidence),
                "members": union_members, "extra": extra,
            }
            cand["_norm"] = norm
            cand["_tier"] = tier
            cand["_same_file"] = same_file
            cand["_rank_strength"] = rank_strength
            cand["_numeric_diff"] = effective_num_diff
            cand["_has_literals"] = has_literals
            cand["_literal_diff"] = literal_diff
            out.append(cand)

        out.sort(key=lambda c: (
            c["_tier"],
            1 if c["_same_file"] else 0,
            -c["_rank_strength"],
            -int(c["_numeric_diff"]),
            -int(c["_has_literals"]),
            -int(c["_literal_diff"]),
            -c["_norm"],
            c["size"],
            ";".join(c["members"]),
        ))
        deduped, seen_keys = [], set()
        dropped = 0
        for c in out:
            if c["key"] in seen_keys:
                dropped += 1
                continue
            seen_keys.add(c["key"])
            deduped.append(c)
        out = deduped
        for i, c in enumerate(out, 1):
            c["cid"] = cid_of(i)
            for k in ("_norm", "_tier", "_same_file", "_rank_strength",
                      "_numeric_diff", "_has_literals", "_literal_diff"):
                c.pop(k, None)
        return {
            "candidates": out,
            "diagnostics": {"groups_in": len(items), "candidates": len(out),
                            "truncated": truncated_n,
                            "duplicate_keys_dropped": dropped,
                            "dropped_small": dropped_small},
        }
