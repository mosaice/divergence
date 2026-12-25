"""ast_shape @v1：归一化 AST 2-gram 骨架相似（专治全变量/字段改名副本）。

可选层（默认不进 config.DEFAULTS["layers"]），按需启用：
  dv scan --layers samename,fieldset,ast_shape

规模保护：
- 仅索引 `has_rule_logic=True` 且骨架 2-gram 数 ≥ `min_shingles` 的单元；
- 倒排索引 + df 上限（含小仓库 `df_floor`）过滤超高频通用 2-gram；
- 数学长度剪枝（`[min_sim * L, L / min_sim]`）+ `heapq` Top-K；
- complete-link 聚类防串链。
"""
import heapq
from collections import defaultdict

from ...params import Spec
from ...scipdesc import is_unit_desc, range_lines, short_name, split_sym
from .. import ast_engine, register_layer

_PARAMS = {
    "min_shingles": Spec(int, 8, min=2, doc="参与匹配的最小归一化骨架 2-gram 数"),
    "min_sim": Spec(float, 0.65, min=0.1, max=1.0, doc="骨架 Jaccard 相似度下限"),
    "max_df": Spec(float, 0.05, min=0.0, max=1.0, doc="常见 2-gram 比例上限"),
    "max_df_abs": Spec(int, 200, min=1, doc="常见 2-gram 绝对上限"),
    "df_floor": Spec(int, 8, min=1, doc="小仓库 df 下限"),
    "top": Spec(int, 500, min=1, doc="最多保留的高分对数"),
    "max_group": Spec(int, 20, min=2, doc="组大小上限"),
}


def _collect_units(data, min_shingles):
    """返回 [(member_str, feat), ...] 与文档数。"""
    units = []
    ndocs = 0
    for doc in data.documents():
        ndocs += 1
        rel = doc.get("relative_path") or ""
        if not data.kept(rel):
            continue
        occs = doc.get("occurrences") or []
        if not occs:
            continue
        src_lines = data.lines(rel)
        if not src_lines:
            continue
        for o in occs:
            if not ((o.get("symbol_roles") or 0) & 1):
                continue
            desc = split_sym(o.get("symbol") or "")
            if not desc or not is_unit_desc(desc):
                continue
            er = o.get("enclosing_range")
            if not er:
                continue
            s0, e0 = range_lines(er)
            name = short_name(desc)
            feat = ast_engine.extract_function(rel, src_lines, s0 + 1, e0 + 1, name)
            if feat is None or not feat["has_rule_logic"]:
                continue
            if len(feat["skel"]) < min_shingles:
                continue
            member = "%s:%d-%d:%s" % (rel, s0 + 1, e0 + 1, name)
            units.append((member, feat))
    units.sort(key=lambda it: it[0])
    return units, ndocs


@register_layer
class AstShapeV1(object):
    NAME = "ast_shape"
    VERSION = 1
    TITLE = "归一化 AST 结构骨架相似（抗变量/字段改名）"
    PARAMS = _PARAMS
    SOURCES = ("../ast_engine.py",)

    def run(self, data, params):
        min_shingles = params["min_shingles"]
        min_sim = params["min_sim"]
        max_group = params["max_group"]
        top = params["top"]

        units, ndocs = _collect_units(data, min_shingles)
        n = len(units)
        if n < 2:
            return {
                "groups": [],
                "diagnostics": {
                    "documents": ndocs, "units_indexed": n, "candidate_pairs": 0,
                    "groups": 0, "ast_backends": ast_engine.active_backends(),
                },
                "artifacts": {},
            }

        df = defaultdict(int)
        for _m, feat in units:
            for sh in feat["skel"]:
                df[sh] += 1
        df_cut = max(params["df_floor"], min(params["max_df_abs"], int(params["max_df"] * n)))
        rare = {sh for sh, c in df.items() if 2 <= c <= df_cut}
        # 对小仓库/全同构夹具：若 df 过滤后空，退回使用出现 >=2 次的所有 2-gram
        fallback = False
        if not rare:
            rare = {sh for sh, c in df.items() if c >= 2}
            fallback = True

        posting = defaultdict(list)
        skels = []
        lengths = []
        for idx, (_m, feat) in enumerate(units):
            sk = feat["skel"]
            skels.append(sk)
            lengths.append(len(sk))
            for sh in sk:
                if sh in rare:
                    posting[sh].append(idx)

        seen_pairs = set()
        heap = []
        cand_pairs = 0
        for _sh, us in posting.items():
            if len(us) < 2 or (not fallback and len(us) > df_cut):
                continue
            for i in range(len(us) - 1):
                a = us[i]
                la = lengths[a]
                min_lb = min_sim * la
                max_lb = la / min_sim
                for j in range(i + 1, len(us)):
                    b = us[j]
                    lb = lengths[b]
                    if lb < min_lb or lb > max_lb:
                        continue
                    key = (a, b) if a < b else (b, a)
                    if key in seen_pairs:
                        continue
                    seen_pairs.add(key)
                    cand_pairs += 1
                    inter = len(skels[key[0]] & skels[key[1]])
                    union = la + lb - inter
                    if union <= 0:
                        continue
                    sim = inter / float(union)
                    if sim < min_sim:
                        continue
                    item = (sim, -key[0], -key[1], key[0], key[1])
                    if len(heap) < top:
                        heapq.heappush(heap, item)
                    elif item > heap[0]:
                        heapq.heapreplace(heap, item)

        pairs = sorted(((it[0], it[3], it[4]) for it in heap), key=lambda x: (-x[0], x[1], x[2]))
        edge_set = {(a, b): sim for sim, a, b in pairs}

        parent = {}
        members = {}

        def find(x):
            while parent.get(x, x) != x:
                parent[x] = parent.get(parent[x], parent[x])
                x = parent[x]
            return x

        for _sim, a, b in pairs:
            for u in (a, b):
                parent.setdefault(u, u)
                members.setdefault(u, [u])
            ra, rb = find(a), find(b)
            if ra == rb:
                continue
            ma, mb = members[ra], members[rb]
            if len(ma) + len(mb) > max_group:
                continue
            ok = True
            for x in ma:
                for y in mb:
                    k = (x, y) if x < y else (y, x)
                    if k not in edge_set:
                        ok = False
                        break
                if not ok:
                    break
            if not ok:
                continue
            parent[rb] = ra
            members[ra] = ma + mb
            members.pop(rb, None)

        groups = []
        for _root, us in members.items():
            if len(us) < 2:
                continue
            us = sorted(us)
            best_sim = 0.0
            best_dec = 0
            any_nd = False
            diff_nums = []
            for i in range(len(us)):
                for j in range(i + 1, len(us)):
                    dec_s, skel_s, nd, dn = ast_engine.pair_ast_metrics(units[us[i]][1], units[us[j]][1])
                    if skel_s > best_sim:
                        best_sim = skel_s
                    if dec_s > best_dec:
                        best_dec = dec_s
                    if nd:
                        any_nd = True
                        for num in dn:
                            if num not in diff_nums and len(diff_nums) < 6:
                                diff_nums.append(num)
            min_sh = min(lengths[u] for u in us)
            pc = ast_engine.group_producer_consumer([units[u][1] for u in us])
            extra = {
                "ast_parsed": len(us),
                "rule_members": len(us),
                "ast_skel_sim": round(best_sim, 4),
                "ast_dec_shared": best_dec,
                "ast_num_diff": any_nd,
                "numeric_diff": any_nd,
                "producer_consumer": pc,
            }
            if diff_nums:
                extra["diff_numbers"] = diff_nums
            groups.append({
                "members": [units[u][0] for u in us],
                "score": round(best_sim, 4),
                "evidence": "ast_skel:%.2f;shingles:%d" % (best_sim, min_sh),
                "extra": extra,
            })
        groups.sort(key=lambda g: (-g["score"], -len(g["members"]), g["members"]))
        return {
            "groups": groups,
            "diagnostics": {
                "documents": ndocs,
                "units_indexed": n,
                "df_threshold": df_cut,
                "candidate_pairs": cand_pairs,
                "groups": len(groups),
                "ast_backends": ast_engine.active_backends(),
            },
            "artifacts": {},
        }
