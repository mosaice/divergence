"""同字段推导（fieldset）核心：三段纯函数。

    extract(iter_docs, kept)       SCIP 文档 -> 定义单元 / 引用 / 仓库内已定义符号
    score_pairs(data, params)      df 过滤 + IDF 加权 -> 候选对（含共享特征）
    cluster(pairs, data, max_group) 连通分量 -> 组（超大组记入 dropped）

对外入口 `run(iter_docs, kept, params)` 串起来并返回
`{"groups", "diagnostics", "artifacts"}`（不写文件：artifacts 是文本内容，由编排层落盘）。
"""
import math
from array import array
from collections import defaultdict

from ...scipdesc import (is_feature_desc, is_unit_desc, range_lines, short_name,
                         split_sym)

# 单元 = 函数/方法（().）或 term（.）；特征 = 字段/属性/枚举成员/模块级常量（. 且不含 :）


def _is_def(o):
    return bool((o.get("symbol_roles") or 0) & 1)


def extract(iter_docs, keep):
    """流式扫描：收集定义单元、单元->特征引用、仓库内已定义符号。"""
    units = []          # (file_id, start0, end0, name, desc)
    ufile = array("i")
    files = []
    file_id = {}
    ref_u = array("i")   # 引用所属单元
    ref_s = array("i")   # 引用的符号 id
    sym_id = {}
    sym_desc = []
    defined = set()
    ndocs = 0
    for doc in iter_docs():
        ndocs += 1
        path_rel = doc.get("relative_path") or ""
        occs = doc.get("occurrences") or []
        # 1) 仓库内已定义符号（含被过滤的路径，用于排除外部包）
        for o in occs:
            if not _is_def(o):
                continue
            s = o.get("symbol", "")
            if s.startswith("local "):
                continue
            defined.add(s)
        if not keep(path_rel) or not occs:
            continue
        fid = file_id.get(path_rel)
        if fid is None:
            fid = len(files)
            file_id[path_rel] = fid
            files.append(path_rel)
        # 2) 本文件的定义单元
        local_units = []
        for o in occs:
            if not _is_def(o):
                continue
            desc = split_sym(o.get("symbol", ""))
            if not desc or not is_unit_desc(desc):
                continue
            er = o.get("enclosing_range")
            if not er:
                continue
            s0, e0 = range_lines(er)
            local_units.append((s0, e0, len(units)))
            units.append((fid, s0, e0, short_name(desc), desc))
            ufile.append(fid)
        if not local_units:
            continue
        local_units.sort(key=lambda u: (u[0], -u[1]))
        # 3) 引用归属：最内层包含该 occurrence 的单元
        order = sorted(range(len(occs)),
                       key=lambda i: (occs[i]["range"][0],
                                      occs[i]["range"][1] if len(occs[i]["range"]) > 1 else 0))
        stack = []
        ui = 0
        nu = len(local_units)
        for i in order:
            o = occs[i]
            line = o["range"][0]
            while ui < nu and local_units[ui][0] <= line:
                u = local_units[ui]
                while stack and stack[-1][1] < u[0]:
                    stack.pop()
                stack.append(u)
                ui += 1
            while stack and stack[-1][1] < line:
                stack.pop()
            if not stack:
                continue
            if _is_def(o):
                continue
            sym = o.get("symbol", "")
            desc = split_sym(sym)
            if not desc or not is_feature_desc(desc):
                continue
            sid = sym_id.get(sym)
            if sid is None:
                sid = len(sym_desc)
                sym_id[sym] = sid
                sym_desc.append(desc)
            ref_u.append(stack[-1][2])
            ref_s.append(sid)
    return {
        "files": files, "units": units, "ufile": ufile,
        "ref_u": ref_u, "ref_s": ref_s, "sym_id": sym_id,
        "sym_desc": sym_desc, "defined": defined, "ndocs": ndocs,
    }


def build_features(data):
    """把引用过滤成特征（仓库内定义 + term 类），并按单元去重。"""
    sym_desc = data["sym_desc"]
    sym_id = data["sym_id"]
    feat_id = {}
    feat_desc = []
    feat_name = []
    sym_feat = array("i", bytes(4 * len(sym_desc)))   # 0 表示无
    for sym, sid in sym_id.items():
        if sym not in data["defined"]:
            continue
        d = sym_desc[sid]
        fid = feat_id.get(d)
        if fid is None:
            fid = len(feat_desc) + 1                  # 0 保留给「无」
            feat_id[d] = fid
            feat_desc.append(d)
            feat_name.append(short_name(d))
        sym_feat[sid] = fid
    unit_feats = [[] for _ in data["units"]]
    for u, s in zip(data["ref_u"], data["ref_s"]):
        f = sym_feat[s]
        if f:
            unit_feats[u].append(f)
    data["feat_desc"] = feat_desc
    data["feat_name"] = feat_name
    data["unit_feats"] = [array("i", sorted(set(fl))) if fl else array("i")
                          for fl in unit_feats]
    return data


def score_pairs(data, params):
    """df 过滤 + IDF 加权：产出候选对与稀有特征统计。"""
    units = data["units"]
    unit_feats = data["unit_feats"]
    feat_name = data["feat_name"]
    ufile = data["ufile"]
    n = len(units)
    nfeat = len(feat_name)
    if n == 0 or nfeat == 0:
        return {"pairs": [], "rare": bytearray(nfeat), "idf": [0.0] * nfeat,
                "candidate_pairs": 0, "passing": 0, "dropped": 0, "threshold": 0,
                "units": n, "features_total": nfeat}

    df = array("i", bytes(4 * nfeat))
    for fl in unit_feats:
        for f in fl:
            df[f - 1] += 1

    df_cut = params["max_df"] * n
    thr = min(params["max_df_abs"], max(df_cut, params["df_floor"]))
    dropped = 0
    idf = [0.0] * nfeat
    rare = bytearray(nfeat)
    for i in range(nfeat):
        d = df[i]
        if d == 0:
            continue
        if d > thr:
            dropped += 1
            continue
        rare[i] = 1
        idf[i] = math.log(float(n) / d) if d < n else 0.0

    post = defaultdict(list)
    unit_rare_idf_sum = [0.0] * n
    for u, fl in enumerate(unit_feats):
        if not fl:
            continue
        s = 0.0
        for f in fl:
            if rare[f - 1]:
                post[f].append(u)
                s += idf[f - 1]
        unit_rare_idf_sum[u] = s

    cnt = {}
    for _f, us in post.items():
        L = len(us)
        if L < 2:
            continue
        for i in range(L - 1):
            a = us[i]
            fa = ufile[a]
            for j in range(i + 1, L):
                b = us[j]
                if fa == ufile[b]:
                    continue
                k = a * n + b if a < b else b * n + a
                cnt[k] = cnt.get(k, 0) + 1
    cand_pairs = len(cnt)

    min_shared = params["min_shared"]
    feat_sets = [set(fl) for fl in unit_feats]
    scored = []
    for k, c in cnt.items():
        if c < min_shared:
            continue
        a, b = divmod(k, n)
        sa = feat_sets[a]
        sb = feat_sets[b]
        if len(sa) > len(sb):
            sa, sb = sb, sa
        shared = []
        sidf = 0.0
        for f in sa:
            if f in sb and rare[f - 1]:
                shared.append(f)
                sidf += idf[f - 1]
        if len(shared) < min_shared or sidf <= 0.0:
            continue
        ta = unit_rare_idf_sum[a]
        tb = unit_rare_idf_sum[b]
        if ta <= 0.0 or tb <= 0.0:
            continue
        score = min(sidf / ta, sidf / tb)
        shared.sort(key=lambda f: -idf[f - 1])
        scored.append((score, sidf, a, b, tuple(shared)))
    scored.sort(key=lambda x: (-x[0], -len(x[4]), -x[1]))
    pairs = scored[:params["top"]]
    return {"pairs": pairs, "rare": rare, "idf": idf, "df": df,
            "candidate_pairs": cand_pairs, "passing": len(scored),
            "dropped": dropped, "threshold": thr, "units": n,
            "features_total": nfeat, "df_cut": df_cut,
            "unit_rare_idf_sum": unit_rare_idf_sum}


def cluster(pairs, data, max_group):
    """前 top 对做连通分量 -> 组；超大组丢弃并计数。"""
    parent = {}

    def find(x):
        r = x
        while parent.get(r, r) != r:
            r = parent[r]
        while parent.get(x, x) != r:
            nxt = parent[x]
            parent[x] = r
            x = nxt
        return r

    def union(x, y):
        rx, ry = find(x), find(y)
        if rx != ry:
            parent[rx] = ry

    for _score, _sidf, a, b, _shared in pairs:
        parent.setdefault(a, a)
        parent.setdefault(b, b)
        union(a, b)
    comp = defaultdict(list)
    for u in parent:
        comp[find(u)].append(u)
    best = {}
    comp_feats = defaultdict(lambda: defaultdict(int))
    for score, _sidf, a, _b, shared in pairs:
        r = find(a)
        if score > best.get(r, -1.0):
            best[r] = score
        for f in shared:
            comp_feats[r][f] += 1
    groups = []
    dropped = []
    for r, mem in comp.items():
        if len(mem) < 2:
            continue
        if len(mem) > max_group:
            dropped.append({"size": len(mem),
                            "files": len({data["ufile"][u] for u in mem})})
            continue
        groups.append((best.get(r, 0.0), r, mem))
    groups.sort(key=lambda g: -g[0])
    return groups, comp_feats, dropped


def run(iter_docs, keep, params):
    """三段串联，返回 groups / diagnostics / artifacts。"""
    data = extract(iter_docs, keep)
    build_features(data)
    st = score_pairs(data, params)
    units = data["units"]
    files = data["files"]
    ufile = data["ufile"]
    feat_name = data["feat_name"]
    idf = st["idf"]
    rare = st["rare"]
    pairs = st["pairs"]
    groups, comp_feats, dropped = cluster(pairs, data, params["max_group"])

    def label(u):
        fid, s0, _e0, name, _desc = units[u]
        return "%s:%d:%s" % (files[fid], s0 + 1, name)

    def names_of(feats):
        out, seen = [], set()
        for f in feats:
            nm = feat_name[f - 1]
            if nm in seen:
                continue
            seen.add(nm)
            out.append(nm)
        return ",".join(out)

    res_groups = []
    group_lines = ["gid\tsize\tfiles\tbest_score\tshared\tmembers"]
    for i, (bs, r, mem) in enumerate(groups, 1):
        fc = comp_feats[r]
        top_feats = [f for f, c in sorted(fc.items(), key=lambda kv: (-kv[1], -idf[kv[0] - 1]))
                     if c >= 2][:10]
        if not top_feats:
            for _score, _sidf, a, _b, shared in pairs:
                if a in mem:
                    top_feats = list(shared)
                    break
        mem_sorted = sorted(mem, key=label)
        group_lines.append("g%d\t%d\t%d\t%.4f\t%s\t%s" % (
            i, len(mem), len({ufile[u] for u in mem}), bs, names_of(top_feats),
            ";".join("%s:%d-%d:%s" % (files[units[u][0]], units[u][1] + 1,
                                      units[u][2] + 1, units[u][3])
                     for u in mem_sorted)))
        res_groups.append({
            "score": round(bs, 4),
            "shared": [feat_name[f - 1] for f in top_feats],
            "members": [(files[units[u][0]], units[u][1] + 1, units[u][2] + 1, units[u][3])
                        for u in mem_sorted],
        })

    pair_lines = ["score\tshared_idf\tshared\ta\tb"]
    for score, sidf, a, b, shared in pairs:
        pair_lines.append("%.4f\t%.3f\t%s\t%s\t%s"
                          % (score, sidf, names_of(shared), label(a), label(b)))
    unit_lines = ["uid\tfile\tstart\tend\tname"]
    for u, (fid, s0, e0, name, _desc) in enumerate(units):
        unit_lines.append("%d\t%s\t%d\t%d\t%s" % (u, files[fid], s0 + 1, e0 + 1, name))

    diagnostics = {
        "documents": data["ndocs"],
        "units": st["units"],
        "units_with_features": sum(1 for fl in data["unit_feats"] if fl),
        "features_total": st["features_total"],
        "features_rare": st["features_total"] - st["dropped"],
        "dropped_common_features": st["dropped"],
        "df_threshold": st["threshold"],
        "candidate_pairs": st["candidate_pairs"],
        "pairs_passing_min_shared": st["passing"],
        "output_pairs": len(pairs),
        "groups": len(res_groups),
        "groups_split_too_big": dropped,
    }
    groups_out = [{
        "members": ["%s:%d-%d:%s" % (p_, s, e, n) for p_, s, e, n in g["members"]],
        "score": g["score"],
        "evidence": "fields:" + ",".join(list(dict.fromkeys(g["shared"]))[:10]),
    } for g in res_groups]
    return {
        "groups": groups_out,
        "diagnostics": diagnostics,
        "artifacts": {
            "pairs.tsv": "\n".join(pair_lines) + "\n",
            "groups.tsv": "\n".join(group_lines) + "\n",
            "units.tsv": "\n".join(unit_lines) + "\n",
        },
    }
