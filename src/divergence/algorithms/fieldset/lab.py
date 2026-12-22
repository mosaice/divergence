"""实验层 fieldset_lab@1（opt-in；默认仍是 fieldset@4）：P3 消融专用。

与 fieldset@4 相同特征/过滤/complete-link，但：
- 权重可配：symbol_weight / literal_sim_weight / count_weight / literal_diff_weight；
- 可选 fallback_pairs：把因 complete-link 相干性/组大小被 block 的高分 pair
  作为保底二成员候选输出（最多 fallback_max_pairs 个）。
默认参数复现 fieldset@4 行为；只有显式 --layers fieldset_lab 才启用，不影响默认。
"""
import math
from array import array
from collections import defaultdict

from ...params import Spec
from ...scipdesc import short_name
from .. import register_layer
from . import core

_BASE = {
    "min_shared": Spec(int, 2, min=1, doc="至少共享几个稀有特征"),
    "max_df": Spec(float, 0.0002, min=0.0, doc="常见特征比例阈值"),
    "max_df_abs": Spec(int, 500, min=1, doc="df 绝对上限"),
    "df_floor": Spec(int, 8, min=1, doc="df 阈值下限"),
    "top": Spec(int, 2000, min=1, doc="参与分组的最高分对数"),
    "max_group": Spec(int, 30, min=2, doc="组大小上限"),
    "symbol_weight": Spec(float, 0.45, min=0.0, max=1.0, doc="symbol_sim 权重"),
    "literal_sim_weight": Spec(float, 0.35, min=0.0, max=1.0, doc="literal_sim 权重"),
    "count_weight": Spec(float, 0.10, min=0.0, max=1.0, doc="count_term 权重"),
    "literal_diff_weight": Spec(float, 0.10, min=-1.0, max=1.0,
                                doc="literal_diff_signal 权重（可 0/负）"),
    "fallback_pairs": Spec(bool, False, doc="complete-link 被 block 的高分 pair 是否保底二成员候选"),
    "fallback_min_score": Spec(float, 0.30, min=0.0, max=1.0, doc="保底 pair 的最低 score"),
    "fallback_max_pairs": Spec(int, 20, min=0, doc="每层最多保底 pair 数"),
}


def _score_pairs(data, params):
    """与 core.score_pairs 同逻辑，但分数权重可配。"""
    units = data["units"]; unit_feats = data["unit_feats"]
    feat_name = data["feat_name"]; n = len(units); nfeat = len(feat_name)
    if n == 0 or nfeat == 0:
        return {"pairs": [], "rare": bytearray(nfeat), "candidate_pairs": 0,
                "passing": 0, "units": n, "features_total": nfeat,
                "dropped": 0, "threshold": 0}
    df = array("i", bytes(4 * nfeat))
    for fl in unit_feats:
        for f in fl:
            df[f - 1] += 1
    df_cut = params["max_df"] * n
    thr = min(params["max_df_abs"], max(df_cut, params["df_floor"]))
    rare = bytearray(nfeat); idf = [0.0] * nfeat; dropped = 0
    for i in range(nfeat):
        d = df[i]
        if d == 0:
            continue
        if d > thr:
            dropped += 1; continue
        rare[i] = 1; idf[i] = math.log(float(n) / d) if d < n else 0.0
    feat_kind = data["feat_kind"]
    feat_sets = [set(fl) for fl in unit_feats]
    sym_sets, lit_sets = [], []
    sym_idf_sum = [0.0] * n; lit_idf_sum = [0.0] * n
    for u, fl in enumerate(unit_feats):
        ss, ls = set(), set()
        for f in fl:
            if not rare[f - 1]:
                continue
            if feat_kind[f - 1] == "lit":
                ls.add(f); lit_idf_sum[u] += idf[f - 1]
            else:
                ss.add(f); sym_idf_sum[u] += idf[f - 1]
        sym_sets.append(ss); lit_sets.append(ls)
    post = defaultdict(list)
    unit_rare_idf_sum = [sym_idf_sum[u] + lit_idf_sum[u] for u in range(n)]
    for u, fl in enumerate(unit_feats):
        if not fl:
            continue
        for f in fl:
            if rare[f - 1]:
                post[f].append(u)
    cnt = {}
    for _f, us in post.items():
        L = len(us)
        if L < 2:
            continue
        for i in range(L - 1):
            a = us[i]
            for j in range(i + 1, L):
                b = us[j]
                if a == b:
                    continue
                k = a * n + b if a < b else b * n + a
                cnt[k] = cnt.get(k, 0) + 1
    min_shared = params["min_shared"]; scored = []
    for k, c in cnt.items():
        if c < 1:
            continue
        a, b = divmod(k, n)
        sa, sb = feat_sets[a], feat_sets[b]
        if len(sa) > len(sb):
            sa, sb = sb, sa
        shared, sidf = [], 0.0
        for f in sa:
            if f in sb and rare[f - 1]:
                shared.append(f); sidf += idf[f - 1]
        if not shared or sidf <= 0.0:
            continue
        shared_sym = [f for f in shared if feat_kind[f - 1] != "lit"]
        shared_lit = [f for f in shared if feat_kind[f - 1] == "lit"]
        c_sym, c_lit = len(shared_sym), len(shared_lit)
        if c_sym < 1 and c_lit < 1:
            continue
        lit_a, lit_b = lit_sets[a], lit_sets[b]
        literal_diff = bool(lit_a | lit_b) and lit_a != lit_b
        evidence_count = c_sym + c_lit + (1 if literal_diff else 0)
        if evidence_count < min_shared:
            continue
        sym_sidf = sum(idf[f - 1] for f in shared_sym)
        sym_ta, sym_tb = sym_idf_sum[a], sym_idf_sum[b]
        sym_union = sym_ta + sym_tb - sym_sidf
        symbol_sim = sym_sidf / sym_union if sym_union > 0 else 0.0
        lit_sidf = sum(idf[f - 1] for f in shared_lit)
        lit_union = lit_idf_sum[a] + lit_idf_sum[b] - lit_sidf
        literal_sim = lit_sidf / lit_union if lit_union > 0 else 0.0
        base_sim = symbol_sim if sym_union > 0 else literal_sim
        count_term = (c_sym + c_lit) / float(c_sym + c_lit + 2.0)
        literal_diff_signal = 1.0 if literal_diff else 0.0
        score = min(1.0, max(-1.0,
                             params["symbol_weight"] * base_sim
                             + params["literal_sim_weight"] * literal_sim
                             + params["count_weight"] * count_term
                             + params["literal_diff_weight"] * literal_diff_signal))
        shared.sort(key=lambda f: -idf[f - 1])
        sym_equal = sym_sets[a] == sym_sets[b]
        lit_equal = lit_a == lit_b
        meta = {
            "shared": len(shared), "shared_symbols": c_sym,
            "shared_literals": c_lit, "symbol_sim": round(symbol_sim, 4),
            "literal_diff_signal": round(literal_diff_signal, 4),
            "literal_diff": bool(literal_diff),
            "full_equal": bool(sym_equal and lit_equal),
            "idf": round(sidf, 4), "has_literals": bool(lit_a | lit_b),
        }
        scored.append((score, sidf, a, b, tuple(shared),
                       bool(lit_a | lit_b), meta))
    scored.sort(key=lambda x: (-x[0], -len(x[4]), -x[1]))
    return {"pairs": scored[:params["top"]], "rare": rare, "idf": idf,
            "candidate_pairs": len(cnt), "passing": len(scored),
            "units": n, "features_total": nfeat, "dropped": dropped,
            "threshold": thr, "df_cut": df_cut,
            "unit_rare_idf_sum": unit_rare_idf_sum}


@register_layer
class FieldsetLabV1(object):
    NAME = "fieldset_lab"
    VERSION = 1
    TITLE = "fieldset 实验层（权重可配 + complete-link 保底二成员候选；opt-in）"
    PARAMS = _BASE
    SOURCES = ("core.py",)

    def run(self, data, params):
        d = core.extract(data.documents, data.kept)
        if data.lines is not None:
            core.extract_literals(d, data.lines)
        core.build_features(d)
        st = _score_pairs(d, params)
        groups, blocked = core.cluster(st["pairs"], d, st, params)
        # fallback：被 complete-link/组上限 block 的 pair 输出二成员候选
        fallback_added = 0
        if params["fallback_pairs"] and params["fallback_max_pairs"] > 0:
            covered = defaultdict(set)
            for gi, g in enumerate(groups):
                for u in g["members"]:
                    covered[u].add(gi)
            pair_seen = set()
            for score, sidf, a, b, shared, has_lit, meta in st["pairs"]:
                if score < params["fallback_min_score"]:
                    break
                if covered[a] & covered[b]:
                    continue
                if (a, b) in pair_seen:
                    continue
                pair_seen.add((a, b))
                groups.append({"score": round(score, 4), "members": [a, b],
                               "feats": list(shared)[:10],
                               "extra": dict(meta, fallback_pair=True)})
                fallback_added += 1
                if fallback_added >= params["fallback_max_pairs"]:
                    break
        files = d["files"]; units = d["units"]
        feat_name = d["feat_name"]; feat_kind = d["feat_kind"]
        res_groups = []
        for g in groups:
            syms, lits = [], []
            for f in g["feats"]:
                target = lits if feat_kind[f - 1] == "lit" else syms
                name = feat_name[f - 1]
                if name not in target and len(target) < 10:
                    target.append(name)
            evidence = ""
            if syms:
                evidence += "fields:" + ",".join(syms)
            if lits:
                evidence += (";" if evidence else "") + "literals:" + ",".join(lits)
            members = ["%s:%d-%d:%s" % (files[units[u][0]], units[u][1] + 1,
                                        units[u][2] + 1, units[u][3]) for u in g["members"]]
            extra = dict(g.get("extra") or {})
            if extra:
                extra["has_literals"] = bool(lits)
            res_groups.append({"members": members, "score": g["score"],
                               "evidence": evidence, "extra": extra})
        return {"groups": res_groups, "diagnostics": {
            "units": st["units"], "groups": len(res_groups),
            "fallback_pairs": fallback_added,
            "merges_blocked_by_cohesion_or_cap": blocked,
        }, "artifacts": {}}
