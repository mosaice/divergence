"""merge @v2：跨层重叠合并 + 分层保覆盖截断 + Jaccard 阈值 + 分数归一化。

与 v1 的差异（v1 保留在 overlap_v1.py，可用 version=1 选回）：

- 跨层重叠默认用 **Jaccard**（`|交|/|并|`），避免一个小组被大组按 `交/min` 吞并；
- 成员并集超上限时**按来源分层轮转保留**（每个来源的成员都有份），并把被省略成员的
  `文件:行:名字` 写进 evidence 与 `extra.omitted`，不让 judge 在不知情下判断；
- 排序用「每个来源内部的分数归一化」而不是直接比较不同算法不同尺度的原始分：
  组数 ≥5 用百分位；组数 <5 与绝对分各半；单组直接用绝对分（避免恒 1.0 误排序）。
  原始分仍保留在 `sources[].score` / `score`。
"""
from collections import defaultdict

from ...model import cid_of, group_key, member_key
from ...params import Spec
from .. import register_merge

_DEFAULTS = {
    "cross_layer_overlap_min": Spec(float, 0.5, min=0.0, max=1.0,
                                    doc="不同来源的组至少重叠多少才并成一批"),
    "max_members": Spec(int, 30, min=2, doc="候选成员并集上限"),
    "overlap_mode": Spec(str, "jaccard", choices=("jaccard", "min"),
                         doc="jaccard=|交|/|并|（默认）；min=|交|/min(两侧成员数)（v1 口径）"),
    "truncate_policy": Spec(str, "balanced", choices=("balanced", "layer_hits"),
                            doc="balanced=按来源轮转保覆盖；layer_hits=v1 口径（命中层数优先）"),
}


def _ratio(a, b, mode):
    inter = len(a & b)
    if not inter:
        return 0.0
    if mode == "jaccard":
        return inter / float(len(a | b))
    return inter / float(min(len(a), len(b)))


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
class MergeOverlapV2(object):
    NAME = "overlap"
    VERSION = 2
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
                a, b = items[i], items[j]
                if a["source"] == b["source"]:
                    continue
                ratio = _ratio(a["keys"], b["keys"], params["overlap_mode"])
                if ratio >= params["cross_layer_overlap_min"]:
                    union(i, j)

        clusters = defaultdict(list)
        for i in range(len(items)):
            clusters[find(i)].append(items[i])

        out = []
        truncated_n = 0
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
            omitted = []
            if len(union_members) > params["max_members"]:
                truncated_n += 1
                all_members = list(union_members)
                if params["truncate_policy"] == "balanced":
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
                    for m in all_members:           # 去重导致不足时补齐
                        if len(union_members) >= params["max_members"]:
                            break
                        if m not in union_members:
                            union_members.append(m)
                else:                                # v1 口径：命中来源数优先
                    hits = defaultdict(set)
                    for c in cluster:
                        for m in c["members"]:
                            hits[member_key(m)].add((c["source"]["name"],
                                                     c["source"]["version"]))
                    union_members = sorted(all_members,
                                           key=lambda m: -len(hits[member_key(m)]))[
                        :params["max_members"]]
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
            extra = {"merged": extras, "truncated": bool(omitted),
                     "norm_score": round(norm, 4)}
            if omitted:
                extra["omitted"] = omitted
            cand = {
                "cid": "", "key": group_key(union_members), "layers": names,
                "sources": sources, "score": max(c["score"] for c in cluster),
                "size": len(union_members), "evidence": " | ".join(evidence),
                "members": union_members, "extra": extra,
            }
            cand["_norm"] = norm
            out.append(cand)

        out.sort(key=lambda c: (-len({(s["name"], s["version"]) for s in c["sources"]}),
                                -c["_norm"], -c["score"], -c["size"],
                                ";".join(c["members"])))
        for i, c in enumerate(out, 1):
            c["cid"] = cid_of(i)
            c.pop("_norm", None)
        return {
            "candidates": out,
            "diagnostics": {"groups_in": len(items), "candidates": len(out),
                            "truncated": truncated_n,
                            "overlap_mode": params["overlap_mode"]},
        }
