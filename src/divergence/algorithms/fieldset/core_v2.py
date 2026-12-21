"""同字段 + 字面量推导（fieldset v2 核心；v1 的 core.py 保持不变）。

与 v1 的三点差异：

1. 特征除了「仓库内已定义的符号」以外，还从成员源码里取**字面量**
   （数字 / 字符串，`num:` / `str:` 前缀），同样按 df 稀有度 + IDF 过滤；
   `0` / `1` / 布尔 / null 等极常见值直接忽略。这样
   `if (region === "CN") return 0.13` 与 `… return 0.15` 共享
   `region` + `"CN"` 两个特征，能进候选；纯 `x*0.13` vs `x*0.15` 仍无解。
2. 同文件单元配对可由 `pair_same_file` 开关（默认关，保持 v1 语义）。
3. 聚类改 **complete-link**：A~B、B~C 时，只有 A~C 也共享 ≥min_shared 个
   稀有特征，三者才会并成一组；避免把不同规则链成一个混合组交给 judge。
"""
import math
import re
from array import array
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from ...scipdesc import (is_feature_desc, is_unit_desc, range_lines, short_name, split_sym)

_COMMON_LITERALS = frozenset({
    "0", "1", "true", "false", "null", "undefined", "none", "",
})
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
_MAX_UNIT_LINES = 400


def _is_def(o):
    return bool((o.get("symbol_roles") or 0) & 1)


def extract(iter_docs, keep):
    """流式扫 SCIP：定义单元、单元内引用、仓库内已定义符号（与 v1 同口径）。"""
    units = []                 # (file_id, start0, end0, name, desc)
    ufile = array("i")
    files = []
    file_id = {}
    ref_u = array("i")
    ref_s = array("i")
    sym_id = {}
    sym_desc = []
    defined = set()
    ndocs = 0
    for doc in iter_docs():
        ndocs += 1
        path_rel = doc.get("relative_path") or ""
        occs = doc.get("occurrences") or []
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
            if not stack or _is_def(o):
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
    return {"files": files, "units": units, "ufile": ufile, "ref_u": ref_u,
            "ref_s": ref_s, "sym_id": sym_id, "sym_desc": sym_desc,
            "defined": defined, "ndocs": ndocs}


# ---------- 字面量 ----------

def _norm_number(tok):
    tok = tok.replace("_", "")
    try:
        if "." in tok or "e" in tok.lower():
            val = Decimal(tok)
            if not val.is_finite():
                return None
            return format(val.normalize(), "f")
        return str(int(tok, 0))
    except (InvalidOperation, ValueError):
        return None


def literal_tokens(lines):
    """从一个单元源码行里取数字 / 字符串字面量 token（集合）；忽略注释与模板字符串。"""
    out = set()
    in_block = False
    for line in lines:
        j = 0
        n = len(line)
        while j < n:
            ch = line[j]
            if in_block:
                k = line.find("*/", j)
                if k < 0:
                    break
                in_block = False
                j = k + 2
                continue
            if ch == "/" and j + 1 < n and line[j + 1] == "/":
                break
            if ch == "/" and j + 1 < n and line[j + 1] == "*":
                in_block = True
                j += 2
                continue
            if ch == "#":                       # Python 行注释（JS 私有字段极少出现在字面量位置）
                break
            if ch in "'\"":
                quote = ch
                j += 1
                buf = []
                while j < n:
                    c = line[j]
                    if c == "\\":
                        if j + 1 < n:
                            buf.append(line[j + 1])
                        j += 2
                        continue
                    if c == quote:
                        j += 1
                        break
                    buf.append(c)
                    j += 1
                s = "".join(buf)
                if s and len(s) <= 120 and s.lower() not in _COMMON_LITERALS:
                    out.add("str:" + s)
                continue
            if ch == "`":                       # 模板字符串：动态内容多，整体跳过
                j += 1
                while j < n:
                    if line[j] == "\\":
                        j += 2
                        continue
                    if line[j] == "`":
                        j += 1
                        break
                    j += 1
                continue
            if ch.isdigit() and (j == 0 or not (line[j - 1].isalnum() or line[j - 1] in "_.")):
                m = _NUM_RE.match(line, j)
                if m:
                    val = _norm_number(m.group(0))
                    if val is not None and val not in _COMMON_LITERALS:
                        out.add("num:" + val)
                    j = m.end()
                    continue
            j += 1
    return out


def extract_literals(data, lines_fn):
    """按单元源码范围提取字面量；lines_fn(path) 只读且可返回 None。"""
    files = data["files"]
    units = data["units"]
    by_file = defaultdict(list)
    for u, (fid, s0, e0, _name, _desc) in enumerate(units):
        by_file[fid].append((u, s0, e0))
    out = [() for _ in units]
    for fid, rows in by_file.items():
        lines = lines_fn(files[fid]) or []
        for u, s0, e0 in rows:
            lo = max(0, min(s0, len(lines)))
            hi = min(len(lines), max(lo, e0 + 1), lo + _MAX_UNIT_LINES)
            out[u] = tuple(sorted(literal_tokens(lines[lo:hi])))
    data["unit_literals"] = out
    return data


# ---------- 特征 / 打分 / 聚类 ----------

def build_features(data, use_literals=False):
    """符号特征 + （可选）字面量特征，统一编号；feat_kind 标记来源。"""
    sym_desc = data["sym_desc"]
    sym_id = data["sym_id"]
    feat_id = {}
    feat_name = []
    feat_kind = []
    sym_feat = array("i", bytes(4 * len(sym_desc)))      # 0 表示无
    for sym, sid in sym_id.items():
        if sym not in data["defined"]:
            continue
        d = sym_desc[sid]
        key = "s:" + d
        fid = feat_id.get(key)
        if fid is None:
            fid = len(feat_name) + 1
            feat_id[key] = fid
            feat_name.append(short_name(d))
            feat_kind.append("sym")
        sym_feat[sid] = fid
    unit_feats = [set() for _ in data["units"]]
    for u, s in zip(data["ref_u"], data["ref_s"]):
        f = sym_feat[s]
        if f:
            unit_feats[u].add(f)
    if use_literals:
        for u, lits in enumerate(data.get("unit_literals") or ()):
            for tok in lits:
                key = "l:" + tok
                fid = feat_id.get(key)
                if fid is None:
                    fid = len(feat_name) + 1
                    feat_id[key] = fid
                    feat_name.append(tok.split(":", 1)[1])
                    feat_kind.append("lit")
                unit_feats[u].add(fid)
    data["feat_name"] = feat_name
    data["feat_kind"] = feat_kind
    data["unit_feats"] = [array("i", sorted(fl)) if fl else array("i") for fl in unit_feats]
    return data


def score_pairs(data, params):
    units = data["units"]
    unit_feats = data["unit_feats"]
    feat_name = data["feat_name"]
    ufile = data["ufile"]
    n = len(units)
    nfeat = len(feat_name)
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
    rare = bytearray(nfeat)
    idf = [0.0] * nfeat
    dropped = 0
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
                if not params["pair_same_file"] and fa == ufile[b]:
                    continue
                k = a * n + b if a < b else b * n + a
                cnt[k] = cnt.get(k, 0) + 1
    min_shared = params["min_shared"]
    feat_sets = [set(fl) for fl in unit_feats]
    scored = []
    for k, c in cnt.items():
        if c < min_shared:
            continue
        a, b = divmod(k, n)
        sa, sb = feat_sets[a], feat_sets[b]
        if len(sa) > len(sb):
            sa, sb = sb, sa
        shared, sidf = [], 0.0
        for f in sa:
            if f in sb and rare[f - 1]:
                shared.append(f)
                sidf += idf[f - 1]
        if len(shared) < min_shared or sidf <= 0.0:
            continue
        ta, tb = unit_rare_idf_sum[a], unit_rare_idf_sum[b]
        if ta <= 0.0 or tb <= 0.0:
            continue
        score = min(sidf / ta, sidf / tb)
        shared.sort(key=lambda f: -idf[f - 1])
        scored.append((score, sidf, a, b, tuple(shared)))
    scored.sort(key=lambda x: (-x[0], -len(x[4]), -x[1]))
    pairs = scored[:params["top"]]
    return {"pairs": pairs, "rare": rare, "idf": idf,
            "candidate_pairs": len(cnt), "passing": len(scored),
            "units": n, "features_total": nfeat, "dropped": dropped,
            "threshold": thr, "df_cut": df_cut,
            "unit_rare_idf_sum": unit_rare_idf_sum}


def cluster(pairs, data, st, params):
    """complete-link 并查集：跨组任意一对成员都得有 ≥min_shared 个共享稀有特征。"""
    min_shared = params["min_shared"]
    max_group = params["max_group"]
    rare = st["rare"]
    unit_feats = data["unit_feats"]
    rare_sets = [{int(f) for f in fl if rare[int(f) - 1]} for fl in unit_feats]

    parent = {}
    members = {}

    def find(x):
        r = x
        while parent.get(r, r) != r:
            r = parent[r]
        while parent.get(x, x) != r:
            nxt = parent[x]
            parent[x] = r
            x = nxt
        return r

    def coherent(a, b):
        for u in a:
            su = rare_sets[u]
            for v in b:
                if len(su & rare_sets[v]) < min_shared:
                    return False
        return True

    accepted = []
    blocked = 0
    for score, sidf, a, b, shared in pairs:
        for u in (a, b):
            parent.setdefault(u, u)
            members.setdefault(u, [u])
        ra, rb = find(a), find(b)
        if ra == rb:
            accepted.append((score, sidf, a, b, shared))
            continue
        ma, mb = members[ra], members[rb]
        if len(ma) + len(mb) > max_group or not coherent(ma, mb):
            blocked += 1
            continue
        parent[rb] = ra
        members[ra] = ma + mb
        members.pop(rb, None)
        accepted.append((score, sidf, a, b, shared))

    best = {}
    comp_feats = defaultdict(lambda: defaultdict(int))
    shared_sample = {}
    for score, _sidf, a, _b, shared in accepted:
        r = find(a)
        if score > best.get(r, -1.0):
            best[r] = score
        shared_sample.setdefault(r, shared)
        for f in shared:
            comp_feats[r][f] += 1

    out = []
    for r, mem in members.items():
        if len(mem) < 2:
            continue
        feats = [f for f, c in sorted(comp_feats[r].items(),
                                      key=lambda kv: (-kv[1], -st["idf"][kv[0] - 1]))
                 if c >= 2][:10]
        if not feats:
            feats = list(shared_sample.get(r, ()))[:10]
        out.append({"score": round(best.get(r, 0.0), 4), "members": sorted(mem), "feats": feats})
    out.sort(key=lambda g: (-g["score"], -len(g["members"]), g["members"]))
    return out, blocked


def run(iter_docs, keep, params, lines=None):
    data = extract(iter_docs, keep)
    use_literals = bool(params["use_literals"])
    if use_literals and lines is not None:
        extract_literals(data, lines)
    build_features(data, use_literals)
    st = score_pairs(data, params)
    groups, blocked = cluster(st["pairs"], data, st, params)
    files = data["files"]
    units = data["units"]
    feat_name = data["feat_name"]
    feat_kind = data["feat_kind"]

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
        res_groups.append({"members": members, "score": g["score"], "evidence": evidence})

    diagnostics = {
        "documents": data["ndocs"],
        "units": st["units"],
        "units_with_features": sum(1 for fl in data["unit_feats"] if fl),
        "features_total": st["features_total"],
        "features_rare": st["features_total"] - st["dropped"],
        "literal_features": sum(1 for k in feat_kind if k == "lit"),
        "dropped_common_features": st["dropped"],
        "df_threshold": st["threshold"],
        "candidate_pairs": st["candidate_pairs"],
        "pairs_passing_min_shared": st["passing"],
        "output_pairs": len(st["pairs"]),
        "groups": len(res_groups),
        "merges_blocked_by_cohesion_or_cap": blocked,
    }
    return {"groups": res_groups, "diagnostics": diagnostics, "artifacts": {}}
