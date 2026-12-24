"""标识符相似度层 @v2：按顶层名字的 token 集合找「改名线索」。

v2 改动：增加 `max_token_df` 上限，跳过高频通用词，避免大仓库 O(N²) 配对爆炸。
默认**不进默认 layers**（误报偏多，需人工/bench 确认后再启用）。
"""
import re
from collections import defaultdict

from ...model import format_member
from ...params import Spec
from ...scipdesc import is_unit_desc, range_lines, short_name, split_sym
from .. import register_layer

_TOKEN_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|\d+")
_STOP = frozenset({"get", "set", "is", "has", "to", "from", "with", "for",
                   "the", "and", "init", "main"})


def _tokens(name):
    return frozenset(t for t in (x.lower() for x in _TOKEN_RE.findall(name))
                     if len(t) >= 2 and t not in _STOP)


@register_layer
class NameSimV2(object):
    NAME = "name_sim"
    VERSION = 2
    ORDER = 3
    TITLE = "标识符 token 相似（改名线索）"
    PARAMS = {
        "min_score": Spec(float, 0.5, min=0.0, max=1.0,
                          doc="两个名字 token 集合的最小 containment（|交|/min(|A|,|B|)）"),
        "min_shared_tokens": Spec(int, 1, min=1, doc="至少共享几个 token"),
        "min_name_len": Spec(int, 4, min=2, doc="名字短于该长度不参与"),
        "max_token_df": Spec(int, 100, min=2, doc="高频 token 上限（跳过出现过多的通用词）"),
        "max_group": Spec(int, 10, min=2, doc="连通组大小上限"),
        "top_pairs": Spec(int, 500, min=1, doc="最多保留多少对"),
    }

    def run(self, data, params):
        units = []
        for doc in data.documents():
            path = doc.get("relative_path") or ""
            if not data.kept(path):
                continue
            for o in doc.get("occurrences") or []:
                if not ((o.get("symbol_roles") or 0) & 1):
                    continue
                desc = split_sym(o.get("symbol") or "")
                if not desc or not is_unit_desc(desc):
                    continue
                name = short_name(desc)
                if len(name) < params["min_name_len"]:
                    continue
                toks = _tokens(name)
                if not toks:
                    continue
                rng = o.get("enclosing_range") or o.get("range") or [0, 0, 0]
                s0, e0 = range_lines(rng)
                units.append({"path": path, "start": s0 + 1, "end": e0 + 1,
                              "name": name, "tokens": toks})

        by_token = defaultdict(list)
        for i, u in enumerate(units):
            for tok in u["tokens"]:
                by_token[tok].append(i)
        max_df = params["max_token_df"]
        pairs = {}
        dropped_tokens = 0
        for _tok, idxs in by_token.items():
            if len(idxs) > max_df:
                dropped_tokens += 1
                continue
            for i in range(len(idxs) - 1):
                a = idxs[i]
                for j in range(i + 1, len(idxs)):
                    b = idxs[j]
                    if (a, b) in pairs or units[a]["path"] == units[b]["path"]:
                        continue
                    shared = units[a]["tokens"] & units[b]["tokens"]
                    if len(shared) < params["min_shared_tokens"]:
                        continue
                    score = len(shared) / float(min(len(units[a]["tokens"]),
                                                    len(units[b]["tokens"])))
                    if score >= params["min_score"]:
                        pairs[(a, b)] = (round(score, 4), tuple(sorted(shared)))
        ranked = sorted(pairs.items(), key=lambda kv: (-kv[1][0], -len(kv[1][1]), kv[0]))
        ranked = ranked[:params["top_pairs"]]

        parent = list(range(len(units)))

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        groups = defaultdict(set)
        best = {}
        shared_by = defaultdict(set)
        for (a, b), (score, shared) in ranked:
            ra, rb = find(a), find(b)
            if ra == rb:
                groups[ra].update((a, b))
                continue
            merged_size = len(groups[ra] | groups[rb] | {a, b})
            if merged_size > params["max_group"]:
                continue
            parent[rb] = ra
            groups[ra] = groups[ra] | groups[rb] | {a, b}
            groups.pop(rb, None)
            best[ra] = max(best.get(ra, 0.0), best.pop(rb, 0.0), score)
            shared_by[ra] = shared_by[ra] | shared_by.pop(rb, set()) | set(shared)

        res = []
        for root, idxs in groups.items():
            uniq = sorted(set(idxs))
            if len(uniq) < 2:
                continue
            members = [format_member(units[i]["path"], units[i]["start"],
                                     units[i]["end"], units[i]["name"]) for i in uniq]
            toks = sorted(shared_by[root])[:10]
            res.append({"members": members, "score": best[root],
                        "evidence": "tokens:" + ",".join(toks)})
        res.sort(key=lambda g: (-g["score"], -len(g["members"]), g["members"]))
        return {"groups": res, "diagnostics": {"units": len(units),
                                               "pairs": len(ranked),
                                               "groups": len(res),
                                               "dropped_common_tokens": dropped_tokens},
                "artifacts": {}}
