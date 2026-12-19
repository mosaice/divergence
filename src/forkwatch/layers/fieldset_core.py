"""同字段推导核心算法：给跨文件的定义单元按「共享稀有字段」配对、成组。

定义单元 = 函数 / 方法（SCIP 描述符以 ``().`` 结尾）或箭头函数常量（term）。
特征 = 单元读到的仓库内定义：字段 / 属性、枚举成员、模块级常量（描述符以 ``.`` 结尾且
不是调用）。按文档频率（df）过滤常见特征，剩下的稀有特征用 IDF 加权给跨文件单元对打分，
前 top 对做连通分量成组。

本模块只依赖 SCIP 的符号字符串与 occurrence（跨语言），路径口径由 keep 回调注入。
"""
import json
import math
import os
import time
from array import array
from collections import defaultdict


def split_sym(sym):
    """SCIP 符号 -> 描述符；local 符号或格式异常返回 None。"""
    if sym.startswith("local "):
        return None
    parts = sym.split(" ", 4)
    if len(parts) != 5:
        return None
    return parts[4]


def is_unit_desc(desc):
    """定义单元：函数/方法（`().`）或 term（`.`，含箭头函数常量）。"""
    if desc.endswith("()."):
        return True
    return desc.endswith(".") and not desc.endswith(").")


def is_feature_desc(desc):
    """特征：字段/属性（`Type#member.`）、枚举成员、模块级常量（term）。函数调用不算。

    不含 ':' 的才算：含 ':' 的描述符是 SCIP 的 meta 描述符（匿名对象类型/字面量的成员），
    名字里带调用点信息，跨文件不可能重合，只会给同一调用点的单元制造噪声。
    """
    return desc.endswith(".") and not desc.endswith(").")


def short_name(desc):
    """描述符 -> 短名（去掉路径与 '#' 前缀、尾部 '.' / '()'）。"""
    body = desc[:-1] if desc.endswith(".") else desc
    if body.endswith("()"):
        body = body[:-2]
    tok = body.rsplit("/", 1)[-1]
    tok = tok.rsplit("#", 1)[-1]
    return tok.strip("`") or body


def range_lines(rng):
    """SCIP range -> (起始行, 结束行)，0 基。"""
    if len(rng) >= 4:
        return rng[0], rng[2]
    return rng[0], rng[0]


def _is_def(o):
    return bool((o.get("symbol_roles") or 0) & 1)


def load(iter_docs, keep, log=None):
    """单次流式扫描：收集定义单元、单元->特征引用、仓库内已定义符号。"""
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
    t0 = time.time()
    for doc in iter_docs():
        ndocs += 1
        if log and ndocs % 2000 == 0:
            log.info("  docs=%d units=%d refs=%d %.0fs"
                     % (ndocs, len(units), len(ref_u), time.time() - t0))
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
        "sym_desc": sym_desc, "defined": defined,
        "ndocs": ndocs, "elapsed": time.time() - t0,
    }


def build_features(data):
    """把引用过滤成特征（仓库内定义 + term 类），并按单元去重。"""
    sym_desc = data["sym_desc"]
    sym_id = data["sym_id"]
    feat_id = {}
    feat_desc = []      # featid-1 -> 描述符
    feat_name = []      # featid-1 -> 短名
    sym_feat = array("i", bytes(4 * len(sym_desc)))  # 0 表示无
    for sym, sid in sym_id.items():
        if sym not in data["defined"]:
            continue          # 外部包 / 非仓库内定义
        d = sym_desc[sid]
        fid = feat_id.get(d)
        if fid is None:
            fid = len(feat_desc) + 1   # 0 保留给「无」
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
    data["unit_feats"] = [array("i", sorted(set(fl))) if fl else array("i") for fl in unit_feats]
    return data


def run(scip, outdir, *, keep, iter_docs=None, min_shared=2, max_df=0.0002,
        max_df_abs=500, df_floor=8, top=2000, max_group=30, log=None):
    """同字段推导：出候选对与分组。

    返回 {"groups": [{"score","shared","members"}], "pairs": [...], "stats": {...}}。
    outdir 里写 pairs.tsv / groups.tsv / units.tsv / stats.json（可复现用）。
    """
    if iter_docs is None:
        from .. import indexfile
        iter_docs = lambda: indexfile.iter_documents(scip)  # noqa: E731
    os.makedirs(outdir, exist_ok=True)
    t_all = time.time()

    data = load(iter_docs, keep, log=log)
    if log:
        log.info("扫描完成 docs=%d units=%d refs=%d %.0fs"
                 % (data["ndocs"], len(data["units"]), len(data["ref_u"]), data["elapsed"]))
    build_features(data)
    units = data["units"]
    files = data["files"]
    ufile = data["ufile"]
    unit_feats = data["unit_feats"]
    feat_name = data["feat_name"]
    n = len(units)
    nfeat = len(feat_name)
    if n == 0 or nfeat == 0:
        stats = {"documents": data["ndocs"], "units": n, "features_total": nfeat,
                 "candidate_pairs": 0, "output_pairs": 0, "groups": 0,
                 "elapsed_sec": round(time.time() - t_all, 1)}
        with open(os.path.join(outdir, "stats.json"), "w") as w:
            json.dump(stats, w, ensure_ascii=False, indent=1)
        return {"groups": [], "pairs": [], "stats": stats}

    # 文档频率 df = 引用该特征的定义单元数
    df = array("i", bytes(4 * nfeat))
    for fl in unit_feats:
        for f in fl:
            df[f - 1] += 1

    # 稀有度阈值：df > min(max_df_abs, max(max_df*N, df_floor)) 视为常见
    df_cut = max_df * n
    thr = min(max_df_abs, max(df_cut, df_floor))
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

    # 倒排索引 -> 候选对（只累计共有特征计数，最小内存）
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
    uf = ufile
    for f, us in post.items():
        L = len(us)
        if L < 2:
            continue
        for i in range(L - 1):
            a = us[i]
            fa = uf[a]
            for j in range(i + 1, L):
                b = us[j]
                if fa == uf[b]:
                    continue
                k = a * n + b if a < b else b * n + a
                cnt[k] = cnt.get(k, 0) + 1
    cand_pairs = len(cnt)
    if log:
        log.info("候选对=%d 特征=%d(稀有 %d) %.0fs"
                 % (cand_pairs, nfeat, nfeat - dropped, time.time() - t_all))

    # 过 min_shared 阈值的对：共享特征与加权重叠系数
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
    del cnt, feat_sets
    scored.sort(key=lambda x: (-x[0], -len(x[4]), -x[1]))
    pairs = scored[:top]
    if log:
        log.info("过阈值对=%d 输出=%d %.0fs" % (len(scored), len(pairs), time.time() - t_all))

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

    with open(os.path.join(outdir, "pairs.tsv"), "w") as w:
        w.write("score\tshared_idf\tshared\ta\tb\n")
        for score, sidf, a, b, shared in pairs:
            w.write("%.4f\t%.3f\t%s\t%s\t%s\n"
                    % (score, sidf, names_of(shared), label(a), label(b)))

    # 分组：前 top 对做连通分量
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
    for score, _sidf, a, b, shared in pairs:
        r = find(a)
        if score > best.get(r, -1.0):
            best[r] = score
        for f in shared:
            comp_feats[r][f] += 1
    groups = []
    split = []
    for r, mem in comp.items():
        if len(mem) < 2:
            continue
        if len(mem) > max_group:
            split.append({"size": len(mem), "files": len({uf[u] for u in mem})})
            continue
        groups.append((best.get(r, 0.0), r, mem))
    groups.sort(key=lambda g: -g[0])

    res_groups = []
    with open(os.path.join(outdir, "groups.tsv"), "w") as w:
        w.write("gid\tsize\tfiles\tbest_score\tshared\tmembers\n")
        for i, (bs, r, mem) in enumerate(groups, 1):
            fc = comp_feats[r]
            top_feats = [f for f, c in sorted(fc.items(), key=lambda kv: (-kv[1], -idf[kv[0] - 1]))
                         if c >= 2][:10]
            if not top_feats:
                for score, _sidf, a, _b, shared in pairs:
                    if find(a) == r:
                        top_feats = list(shared)
                        break
            mem_sorted = sorted(mem, key=label)
            w.write("g%d\t%d\t%d\t%.4f\t%s\t%s\n"
                    % (i, len(mem), len({uf[u] for u in mem}), bs,
                       names_of(top_feats),
                       ";".join("%s:%d-%d:%s" % (files[units[u][0]], units[u][1] + 1,
                                                 units[u][2] + 1, units[u][3])
                                for u in mem_sorted)))
            res_groups.append({
                "score": round(bs, 4),
                "shared": [feat_name[f - 1] for f in top_feats],
                "members": [(files[units[u][0]], units[u][1] + 1, units[u][2] + 1, units[u][3])
                            for u in mem_sorted],
            })

    with open(os.path.join(outdir, "units.tsv"), "w") as w:
        w.write("uid\tfile\tstart\tend\tname\n")
        for u, (fid, s0, e0, name, _desc) in enumerate(units):
            w.write("%d\t%s\t%d\t%d\t%s\n" % (u, files[fid], s0 + 1, e0 + 1, name))

    stats = {
        "scip": os.path.basename(scip),
        "documents": data["ndocs"],
        "units": n,
        "units_with_features": sum(1 for fl in unit_feats if fl),
        "features_total": nfeat,
        "features_rare": nfeat - dropped,
        "common_feature_rule": "df > min(max_df_abs, max(max_df*units, df_floor))",
        "max_df": max_df,
        "max_df_abs": max_df_abs,
        "df_floor": df_floor,
        "df_threshold": thr,
        "max_df_x_units": round(df_cut, 2),
        "dropped_common_features": dropped,
        "min_shared": min_shared,
        "candidate_pairs": cand_pairs,
        "pairs_passing_min_shared": len(scored),
        "output_pairs": len(pairs),
        "top": top,
        "groups": len(groups),
        "groups_split_too_big": split,
        "elapsed_sec": round(time.time() - t_all, 1),
    }
    with open(os.path.join(outdir, "stats.json"), "w") as w:
        json.dump(stats, w, ensure_ascii=False, indent=1)
    return {"groups": res_groups, "pairs": pairs, "stats": stats}
