"""merge lab@1（opt-in；默认仍是 overlap@5）：tier 硬排序 vs tier 弱惩罚消融。

- 跨层重叠用 **Jaccard**（`|交|/|并|`），避免小组被大组吞并；
- 合并用 **complete-link**（cluster 级）：只有当两个 cluster 里任意两条来源组都互相
  Jaccard ≥ 阈值时才合并，避免 A~B、B~C 把无关的 A/C 串进同一组（组污染）；
- 成员并集超上限时按来源分层轮转保留（每个来源的成员都有份），并把被省略成员的
  `文件:行:名字` 写进 evidence 与 `extra.omitted`，不让 judge 在不知情下判断；
- 排序按**证据强度**：evidence tier（fieldset∩samename > fieldset > 其它；
  仅 samename 的组降后）→ 跨文件优先（同文件组降权）→ 组内最强 pair 的
  `rank_strength = strength - 0.02*(size-2)`（size 只做弱惩罚）→ 是否含字面量
  → 是否 literal_diff → 来源内归一化分 → size 升序 → 成员串。
  来源内归一化仍保留在 `extra.norm_score`，原始来源分在 `sources[].score`；
  候选 `score` 为证据强度（有 fieldset 来源时取 fieldset 分，否则取来源最高分）。
- 候选 `extra` 标记 `same_file`、`has_literals`、`strength`，供 eval 分层统计。
- 排序后按稳定 `key` 去重：真实仓库里同一文件可能有多个同名定义（如多个类的
  `__post_init__`），`member_key` 只按「文件:名字」不看行号，会把它们归成同一个
  `key`；保留排序最靠前的一条并记 `duplicate_keys_dropped`，保证候选 key 唯一。
- 按 `member_key` 去重后不足 2 个成员的组直接丢弃（`diagnostics.dropped_small`），
  不产出违反合同（成员至少 2 个）的候选。
"""
from collections import defaultdict

from ...model import cid_of, group_key, member_key, parse_member
from ...params import Spec
from .. import register_merge

_DEFAULTS = {
    "cross_layer_overlap_min": Spec(float, 0.5, min=0.0, max=1.0,
                                    doc="不同来源的组至少重叠多少（Jaccard）才并成一批"),
    "max_members": Spec(int, 30, min=2, doc="候选成员并集上限"),
    "tier_mode": Spec(str, "hard", choices=("hard", "penalty", "name_mix"),
                      doc="hard=有 fieldset 排前；penalty=无 fieldset 扣分；name_mix=fieldset/name_sim 混合排序，samename-only 仍排后"),
    "tier_penalty": Spec(float, 0.05, min=0.0, max=1.0,
                         doc="tier_mode=penalty 时无 fieldset 组的 rank_strength 惩罚"),
}


def _ratio(a, b):
    inter = len(a & b)
    if not inter:
        return 0.0
    return inter / float(len(a | b))


_MIN_GROUPS_FOR_PERCENTILE = 5


def _score_position(score, ordered, index=None):
    """score 在该来源所有分数里的归一化分（0~1）。

    - 单组来源：直接返回绝对分（避免恒为 1.0 把 0.2 抬到 0.98 前面）；
    - 来源组数 < 5：百分位与绝对分各半，避免小样本里百分位过度放大；
    - 组数足够：用百分位（`index` 映射 O(1)）。
    """
    if len(ordered) <= 1:
        return score
    pos = index.get(score) if index is not None else ordered.index(score)
    pct = pos / float(len(ordered) - 1)
    if len(ordered) < _MIN_GROUPS_FOR_PERCENTILE:
        return round(0.5 * pct + 0.5 * score, 4)
    return pct


@register_merge
class MergeOverlapLabV1(object):
    NAME = "overlap_lab"
    VERSION = 1
    TITLE = "merge 实验（tier 弱惩罚；opt-in）"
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
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i], items[j]
                if a["source"] == b["source"]:
                    continue
                ratio = _ratio(a["keys"], b["keys"])
                if ratio >= params["cross_layer_overlap_min"]:
                    edge[(i, j)] = ratio
                    edges.append((ratio, i, j))
        edges.sort(key=lambda x: (-x[0], x[1], x[2]))
        for _ratio_v, i, j in edges:
            ra, rb = find(i), find(j)
            if ra == rb:
                continue
            # complete-link: 两个 cluster 的任意来源组必须两两有足够重叠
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

            union_members, used = [], set()
            for c in cluster:                       # 先按「文件:名字」去重取并集
                for m in c["members"]:
                    key = member_key(m)
                    if key not in used:
                        used.add(key)
                        union_members.append(m)
            if len(union_members) < 2:
                # 同一文件同名定义（行号不同）在 member_key 下会合成一个成员；
                # 去重后不足 2 个成员无法构成候选，丢弃而不是产出非法候选
                dropped_small += 1
                continue
            omitted = []
            if len(union_members) > params["max_members"]:
                truncated_n += 1
                all_members = list(union_members)
                buckets = [list(c["members"]) for c in cluster]
                picked = []
                row = 0
                while len(picked) < params["max_members"] and any(buckets):
                    for b in buckets:
                        if row < len(b):
                            picked.append(b[row])
                        if len(picked) >= params["max_members"]:
                            break
                    row += 1
                union_members = list(dict.fromkeys(picked))
                for m in all_members:               # 去重导致不足时补齐
                    if len(union_members) >= params["max_members"]:
                        break
                    if m not in union_members:
                        union_members.append(m)
                omitted = [m for m in all_members if m not in union_members]
                note = "成员并集截断:%d->%d;省略:%s" % (
                    len(all_members), len(union_members), ",".join(omitted[:50]))
                if len(omitted) > 50:
                    note += "…共%d个" % len(omitted)
                evidence.append(note)

            names = []
            for s in sources:
                if s["name"] not in names:
                    names.append(s["name"])
            norm = max(it["norm"] for it in cluster)
            has_fieldset = ("fieldset" in names or "fieldset_lab" in names)
            has_samename = "samename" in names
            has_name_sim = "name_sim" in names
            samename_only = has_samename and not has_fieldset and not has_name_sim
            tier = 0 if has_fieldset else 1
            fs_scores = [s["score"] for s in sources
                         if s["name"] in ("fieldset", "fieldset_lab")]
            strength = max(fs_scores) if fs_scores else max(s["score"] for s in cluster)
            has_literals = any(
                "literals:" in (s.get("evidence") or "")
                or bool((s.get("extra") or {}).get("has_literals"))
                for s in sources)
            literal_diff = any(bool((s.get("extra") or {}).get("literal_diff"))
                               for s in sources)
            same_file = len({parse_member(m)[0] for m in union_members}) == 1
            rank_strength = (strength - 0.005 * max(0, len(union_members) - 2)
                             + (0.03 if (has_fieldset and has_samename) else 0.0))
            tier_penalty = 0.0
            if params["tier_mode"] == "penalty" and tier:
                tier_penalty = params["tier_penalty"]
            elif (params["tier_mode"] == "name_mix" and not has_fieldset
                  and has_name_sim):
                tier_penalty = params["tier_penalty"]
            extra = {"merged": extras, "truncated": bool(omitted),
                     "norm_score": round(norm, 4),
                     "strength": round(strength, 4),
                     "rank_strength": round(rank_strength, 4),
                     "same_file": same_file,
                     "has_literals": has_literals,
                     "literal_diff": literal_diff}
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
            cand["_strength"] = strength
            cand["_rank_strength"] = rank_strength
            cand["_tier_penalty"] = tier_penalty
            cand["_samename_only"] = samename_only
            cand["_has_literals"] = has_literals
            cand["_literal_diff"] = literal_diff
            out.append(cand)

        if params["tier_mode"] == "penalty":
            out.sort(key=lambda c: (
                1 if c["_same_file"] else 0,
                -(c["_rank_strength"] - c["_tier_penalty"]),
                -int(c["_has_literals"]),
                -c["_norm"],
                c["size"],
                ";".join(c["members"]),
            ))
        elif params["tier_mode"] == "name_mix":
            out.sort(key=lambda c: (
                1 if c["_samename_only"] else 0,
                1 if c["_same_file"] else 0,
                -(c["_rank_strength"] - c["_tier_penalty"]),
                -int(c["_has_literals"]),
                -c["_norm"],
                c["size"],
                ";".join(c["members"]),
            ))
        else:
            out.sort(key=lambda c: (
                c["_tier"],
                1 if c["_same_file"] else 0,
                -c["_rank_strength"],
                -int(c["_has_literals"]),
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
            for k in ("_norm", "_tier", "_same_file", "_strength",
                      "_rank_strength", "_has_literals", "_literal_diff",
                      "_tier_penalty", "_samename_only"):
                c.pop(k, None)
        return {
            "candidates": out,
            "diagnostics": {"groups_in": len(items), "candidates": len(out),
                            "truncated": truncated_n,
                            "duplicate_keys_dropped": dropped,
                            "dropped_small": dropped_small},
        }
