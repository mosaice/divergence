"""merge @v1：跨层重叠合并 + 去重 + 截断 + 排序 + 编号。

输入是各层组 `[{"source": {"name","version"}, "group": <规范化组>}]`；
输出 `{"candidates": [...], "diagnostics": {...}}`，候选格式由 `algorithms.contract` 定义。
"""
from collections import defaultdict

from ...model import cid_of, group_key, member_key
from ...params import Spec
from .. import register_merge


@register_merge
class MergeOverlapV1(object):
    NAME = "overlap"
    VERSION = 1
    TITLE = "跨层重叠合并、成员并集、排序与编号"
    PARAMS = {
        "cross_layer_overlap_min": Spec(float, 0.5, min=0.0, max=1.0,
                                        doc="不同来源的组重叠率 ≥ 此值视为同一批"),
        "max_members": Spec(int, 30, min=2, doc="候选成员并集上限"),
    }

    def run(self, groups, params):
        overlap_min = params["cross_layer_overlap_min"]
        max_members = params["max_members"]

        items = []
        for entry in groups or []:
            if not isinstance(entry, dict) or "source" not in entry or "group" not in entry:
                raise ValueError("merge 输入每组必须是 {source, group}")
            src = entry["source"]
            g = entry["group"]
            members = sorted(dict.fromkeys(g.get("members") or []))
            items.append({
                "source": {"name": src["name"], "version": src["version"]},
                "members": members,
                "keys": frozenset(member_key(m) for m in members),
                "score": round(max(0.0, min(1.0, float(g.get("score") or 0.0))), 4),
                "evidence": (g.get("evidence") or "").strip(),
                "extra": g.get("extra") or {},
            })

        parent = list(range(len(items)))
        order = {}

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(a, b):
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra

        for i in range(len(items)):
            order.setdefault(items[i]["source"]["name"], len(order))
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i], items[j]
                if (a["source"]["name"], a["source"]["version"]) == \
                        (b["source"]["name"], b["source"]["version"]):
                    continue          # 同一算法同一版本的不同组不合并
                inter = len(a["keys"] & b["keys"])
                if not inter:
                    continue
                small = min(len(a["keys"]), len(b["keys"]))
                if small and inter / float(small) >= overlap_min:
                    union(i, j)

        clusters = defaultdict(list)
        for i in range(len(items)):
            clusters[find(i)].append(items[i])

        candidates = []
        for cluster in clusters.values():
            cluster.sort(key=lambda c: (len(c["keys"]), c["source"]["name"], c["source"]["version"]))
            evidence = []
            sources = []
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
            union_members = []
            used = set()
            hits = defaultdict(set)
            extras = {}
            for c in cluster:
                for m in c["members"]:
                    k = member_key(m)
                    hits[k].add((c["source"]["name"], c["source"]["version"]))
                    if k not in used:
                        used.add(k)
                        union_members.append(m)
                if c["extra"]:
                    extras.setdefault(c["source"]["name"], {}).update(c["extra"])
            truncated = False
            if len(union_members) > max_members:
                truncated = True
                total = len(union_members)
                union_members = sorted(union_members,
                                       key=lambda m: -len(hits[member_key(m)]))[:max_members]
                evidence.append("成员并集截断:%d->%d" % (total, max_members))
            names = []
            for s in sources:
                if s["name"] not in names:
                    names.append(s["name"])
            cand = {
                "layers": names,
                "sources": sources,
                "score": max(c["score"] for c in cluster),
                "size": len(union_members),
                "evidence": " | ".join(evidence),
                "members": union_members,
            }
            if extras or truncated:
                cand["extra"] = {"merged": extras, "truncated": truncated}
            candidates.append(cand)

        candidates.sort(key=lambda c: (-len(c["sources"]), -c["score"], -c["size"],
                                       ";".join(c["members"])))
        out = []
        for i, c in enumerate(candidates, 1):
            row = {"cid": cid_of(i), "key": group_key(c["members"])}
            row.update(c)
            out.append(row)
        return {
            "candidates": out,
            "diagnostics": {"groups_in": len(items), "candidates": len(out),
                            "truncated": sum(1 for c in out
                                             if (c.get("extra") or {}).get("truncated"))},
        }
