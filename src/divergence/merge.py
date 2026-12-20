"""合并去重排序：各层的组 -> 候选列表。

规则（与具体层无关）：

1. 组成员按「文件:名字」比对（行号不参与）。
2. 不同层的两组重叠 ≥50%（|交| / min(|A|,|B|)）视为同一个事实，并成一批（可传递）。
3. 一批的候选成员 = 该批所有组成员按「文件:名字」去重的并集（保留先出现的一处行号）；
   命中层、证据与最高分继承整批。并集超过 MAX_MEMBERS 时，按成员出现在几层降序截断，
   并在证据里注明。
4. 排序：命中层数降序 → 最高分降序 → 成员数降序 → 成员串（保证结果稳定）。
"""
from collections import defaultdict

from .model import cid_of, member_key

OVERLAP_MIN = 0.5
MAX_MEMBERS = 30


def merge(layer_groups, layer_order, overlap_min=OVERLAP_MIN, max_members=MAX_MEMBERS):
    """layer_groups: [(层名, 组 dict)]；layer_order: 层名顺序。返回候选列表。"""
    order = {name: i for i, name in enumerate(layer_order)}
    items = []
    for layer, g in layer_groups:
        members = sorted(dict.fromkeys(g.get("members") or []))
        items.append({
            "layer": layer,
            "members": members,
            "keys": frozenset(member_key(m) for m in members),
            "score": round(max(0.0, min(1.0, float(g.get("score") or 0.0))), 4),
            "evidence": (g.get("evidence") or "").strip(),
        })

    parent = list(range(len(items)))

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
        for j in range(i + 1, len(items)):
            if items[i]["layer"] == items[j]["layer"]:
                continue
            inter = len(items[i]["keys"] & items[j]["keys"])
            if not inter:
                continue
            small = min(len(items[i]["keys"]), len(items[j]["keys"]))
            if small and inter / float(small) >= overlap_min:
                union(i, j)

    clusters = defaultdict(list)
    for i in range(len(items)):
        clusters[find(i)].append(items[i])

    out = []
    for cluster in clusters.values():
        cluster.sort(key=lambda c: (len(c["keys"]), order.get(c["layer"], 99), c["members"]))
        layers = sorted({c["layer"] for c in cluster}, key=lambda n: (order.get(n, 99), n))
        evidence = []
        for c in cluster:
            tag = "%s:%s" % (c["layer"], c["evidence"] or "-")
            if tag not in evidence:
                evidence.append(tag)
        union_members = []
        used = set()
        hits = defaultdict(set)
        for c in cluster:
            for m in c["members"]:
                key = member_key(m)
                hits[key].add(c["layer"])
                if key not in used:
                    used.add(key)
                    union_members.append(m)
        if len(union_members) > max_members:
            total = len(union_members)
            union_members = sorted(union_members, key=lambda m: -len(hits[member_key(m)]))[:max_members]
            evidence.append("成员并集截断:%d->%d" % (total, max_members))
        out.append({
            "layers": layers,
            "members": union_members,
            "score": max(c["score"] for c in cluster),
            "evidence": " | ".join(evidence),
        })

    out.sort(key=lambda c: (-len(c["layers"]), -c["score"], -len(c["members"]),
                            ";".join(c["members"])))
    for i, c in enumerate(out, 1):
        c["cid"] = cid_of(i)
        c["size"] = len(c["members"])
    return out
