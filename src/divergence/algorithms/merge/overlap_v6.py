"""merge @v6：跨层重叠合并 + 分层保覆盖截断（按 member_key 去重）+ Jaccard 阈值 + 证据强度排序。

- 跨层重叠用 **Jaccard**（`|交|/|并|`），避免小组被大组吞并；
- 合并用 **complete-link**（cluster 级）：只有当两个 cluster 里任意两条来源组都互相
  Jaccard ≥ 阈值时才合并，避免 A~B、B~C 把无关的 A/C 串进同一组（组污染）；
- 成员并集超上限时按来源分层轮转保留，并严格按 `member_key` 去重，把被省略成员的
  `文件:行:名字` 写进 evidence 与 `extra.omitted`；
- 排序按**证据强度**：evidence tier（fieldset 0 > 其它 1；仅 samename 的组降后）
  → 跨文件优先（同文件组降权）→ `rank_strength = strength - 0.005*(size-2)
  + 0.03*(fieldset∩samename)`（size 只做弱惩罚）→ 是否含字面量
  → 是否 literal_diff → 来源内归一化分 → size 升序 → 成员串。
- 候选 `extra` 标记 `same_file`、`has_literals`、`literal_diff`、`strength`、`rank_strength`。
- 排序后按稳定 `key` 去重，保留排序最靠前的一条并记 `duplicate_keys_dropped`。
- 按 `member_key` 去重后不足 2 个成员的组直接丢弃（`diagnostics.dropped_small`）。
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
class MergeOverlapV6(object):
    NAME = "overlap"
    VERSION = 6
    TITLE = "跨层合并（Jaccard）+ 分层截断 + 分数归一化"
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
            canon_by_key = {}
            for c in cluster:                       # 先按「文件:名字」去重取并集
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
                for m in all_members:               # 补齐（仍按 member_key 去重）
                    if len(picked) >= params["max_members"]:
                        break
                    mk = member_key(m)
                    if mk not in picked_keys:
                        picked_keys.add(mk)
                        picked.append(m)
                union_members = picked
                omitted = [m for m in all_members if member_key(m) not in picked_keys]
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
            has_fieldset = "fieldset" in names
            has_samename = "samename" in names
            tier = 0 if has_fieldset else 1
            fs_scores = [s["score"] for s in sources if s["name"] == "fieldset"]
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
            cand["_has_literals"] = has_literals
            cand["_literal_diff"] = literal_diff
            out.append(cand)

        out.sort(key=lambda c: (
            c["_tier"],
            1 if c["_same_file"] else 0,
            -c["_rank_strength"],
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
            for k in ("_norm", "_tier", "_same_file", "_strength",
                      "_rank_strength", "_has_literals", "_literal_diff"):
                c.pop(k, None)
        return {
            "candidates": out,
            "diagnostics": {"groups_in": len(items), "candidates": len(out),
                            "truncated": truncated_n,
                            "duplicate_keys_dropped": dropped,
                            "dropped_small": dropped_small},
        }
