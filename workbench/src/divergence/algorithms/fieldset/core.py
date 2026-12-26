"""同字段 + 字面量层核心：特征提取、打分、complete-link 聚类。

1. 特征除了「仓库内已定义的符号」以外，还从成员源码里取**字面量**
   （数字 / 字符串，`num:` / `str:` 前缀），同样按 df 稀有度 + IDF 过滤；
   `0` / `1` / 布尔 / null 等极常见值直接忽略。这样
   `if (region === "CN") return 0.13` 与 `… return 0.15` 共享
   `region` + `"CN"` 两个特征，能进候选；纯 `x*0.13` vs `x*0.15` 仍无解。
2. 同文件的两个定义单元也允许配对。
3. 聚类用 **complete-link**：A~B、B~C 时，只有 A~C 也共享 ≥min_shared 个
   稀有特征，三者才会并成一组；避免把不同规则链成一个混合组交给 judge。
"""
import math
import re
from array import array
from collections import defaultdict
from decimal import Decimal

from ...langs import (
    COMMON_IMPL_BASES,
    COMMON_LITERALS,
    REGEX_PREV,
    RS_SUFFIX_RE,
    SIGN_KEYWORDS,
    lang_flags,
    parse_number,
    rs_char_end,
    rs_raw_start,
)
from ...scipdesc import is_feature_desc, is_unit_desc, method_owners, range_lines, short_name, split_sym
from .. import ast_engine


def _is_common_base(sym):
    return any(sym.endswith(suf) for suf in COMMON_IMPL_BASES)

def _is_def(o):
    return bool((o.get("symbol_roles") or 0) & 1)


def extract(iter_docs, keep):
    """流式扫 SCIP：定义单元、单元内引用、仓库内已定义符号与 is_implementation 关系。"""
    units = []                 # (file_id, start0, end0, name, desc)
    unit_syms = []             # 与 units 等长：完整 SCIP symbol（零碰撞归属）
    files = []
    file_id = {}
    ref_u = array("i")
    ref_s = array("i")
    sym_id = {}
    sym_desc = []
    defined = set()
    impl_bases = defaultdict(set)   # class_sym/method_sym -> {base_sym, ...}
    ndocs = 0
    for doc in iter_docs():
        ndocs += 1
        path_rel = doc.get("relative_path") or ""
        for sym_info in doc.get("symbols") or ():
            s_sym = sym_info.get("symbol") or ""
            if not s_sym:
                continue
            for rel in sym_info.get("relationships") or ():
                if rel.get("is_implementation") and rel.get("symbol"):
                    target = rel["symbol"]
                    if not _is_common_base(target):
                        impl_bases[s_sym].add(target)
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
            full_sym = o.get("symbol", "")
            desc = split_sym(full_sym)
            if not desc or not is_unit_desc(desc):
                continue
            er = o.get("enclosing_range")
            if not er:
                continue
            s0, e0 = range_lines(er)
            local_units.append((s0, e0, len(units)))
            units.append((fid, s0, e0, short_name(desc), desc))
            unit_syms.append(full_sym)
        if not local_units:
            continue
        local_units.sort(key=lambda u: (u[0], -u[1]))
        order = sorted(
            (i for i in range(len(occs)) if occs[i].get("range")),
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
    call_edges = set()
    if units:
        unit_by_sym = {}
        units_by_file = [[] for _ in range(len(files))]
        for uid, (fid, s0, e0, _name, _desc) in enumerate(units):
            unit_by_sym.setdefault(unit_syms[uid], uid)
            units_by_file[fid].append((max(0, s0), max(0, s0, e0), uid))
        for local in units_by_file:
            local.sort(key=lambda u: (u[0], -u[1]))
        for doc in iter_docs():
            path_rel = doc.get("relative_path") or ""
            fid = file_id.get(path_rel)
            if fid is None:
                continue
            local_units = units_by_file[fid]
            if not local_units:
                continue
            occs = doc.get("occurrences") or []
            order = sorted(
                (i for i in range(len(occs)) if occs[i].get("range") and not _is_def(occs[i])),
                key=lambda i: (occs[i]["range"][0],
                               occs[i]["range"][1] if len(occs[i]["range"]) > 1 else 0),
            )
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
                caller_u = stack[-1][2]
                callee_u = unit_by_sym.get(o.get("symbol", ""))
                if callee_u is not None and callee_u != caller_u:
                    call_edges.add((caller_u, callee_u))
    return {"files": files, "units": units, "unit_syms": unit_syms,
            "impl_bases": impl_bases, "call_edges": call_edges, "ref_u": ref_u,
            "ref_s": ref_s, "sym_id": sym_id, "sym_desc": sym_desc,
            "defined": defined, "ndocs": ndocs, "unit_literals": []}


# ---------- 字面量 ----------

_NUM_RE = re.compile(
    r"0[xX][0-9a-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|"
    r"(?:\d[\d_]*(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?"
)
_MAX_UNIT_LINES = 400
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", "'": "'", '"': '"'}
_MAX_DECIMAL_EXP = 30


def _fmt_decimal(val):
    if val.is_zero():
        return "0"
    norm = val.normalize()
    if -_MAX_DECIMAL_EXP <= norm.adjusted() <= _MAX_DECIMAL_EXP:
        return format(norm, "f")
    return str(norm)


def _norm_number(tok):
    val = parse_number(tok)
    if val is None:
        return None
    if isinstance(val, Decimal):
        return _fmt_decimal(val)
    return str(val)


def bump_number(tok):
    """把数值 token 改成另一个非平凡值（0/1 加 2，其他加 1）；不合法返回 None。

    bench 用它生成 `const_change` 变异，口径与 `_norm_number` 保持一致。
    """
    val = parse_number(tok)
    if val is None:
        return None
    out = val + (2 if val in (0, 1) else 1)
    if isinstance(out, Decimal):
        return _fmt_decimal(out)
    return str(out)


def literal_tokens(lines, hash_comments=False, rust=False):
    """从一个单元源码行里取数字 / 字符串字面量集合。

    - `hash_comments=True`（Python 文件）时 `#` 才是行注释，并跳过三引号 docstring/字符串；
      TS 的 `this.#priv` 不当注释
    - `rust=True`（Rust 文件）时：禁用 JS 正则扫描、支持嵌套块注释 `/* /* */ */`、
      跳过 `#[...]`/`#![...]` 属性、支持原始串 `r#"..."#`/`br#"..."#`、区分生命周期 `'a` 与字符字面量、
      支持区间 `1..10` 与数值类型后缀（`0.13_f64` / `100u32`）
    - 跳过正则字面量 `/.../`（避免 `/"/` 吞掉整行）
    - 支持 0xFF / 1_000 / 1e3 / .5；保留负号（`-0.13` 与 `0.13` 不同；`a-1` 不误判为 -1）
    - 模板字符串（含跨行）整体跳过，口径一致
    """
    out = set()
    in_block = False
    block_depth = 0
    in_template = False
    in_triple = None
    in_raw_hashes = None
    raw_buf = []
    attr_depth = 0
    for line in lines:
        j = 0
        n = len(line)
        # Rust 跨行原始字符串
        if in_raw_hashes is not None:
            closer = '"' + ("#" * in_raw_hashes)
            k = line.find(closer, 0)
            if k < 0:
                raw_buf.append(line)
                continue
            raw_buf.append(line[:k])
            s = "\n".join(raw_buf)
            if s and len(s) <= 120 and s.lower() not in COMMON_LITERALS:
                out.add("str:" + s)
            raw_buf = []
            in_raw_hashes = None
            j = k + len(closer)
        # Python 跨行三引号字符串 / docstring：直接跳过
        if in_triple is not None:
            k = 0
            while k < n:
                if line[k] == "\\":
                    k += 2
                    continue
                if line.startswith(in_triple, k):
                    j = k + 3
                    in_triple = None
                    break
                k += 1
            if in_triple is not None:
                continue
        # 跨行模板字符串：找到收尾的反引号前都跳过
        if in_template:
            k = 0
            while k < n:
                if line[k] == "\\":
                    k += 2
                    continue
                if line[k] == "`":
                    in_template = False
                    j = k + 1
                    break
                k += 1
            if in_template:
                continue
        while j < n:
            ch = line[j]
            if rust and attr_depth > 0:
                if ch == "[":
                    attr_depth += 1
                elif ch == "]":
                    attr_depth -= 1
                j += 1
                continue
            if rust and block_depth > 0:
                if j + 1 < n and ch == "/" and line[j + 1] == "*":
                    block_depth += 1
                    j += 2
                    continue
                if j + 1 < n and ch == "*" and line[j + 1] == "/":
                    block_depth -= 1
                    j += 2
                    continue
                j += 1
                continue
            if in_block:
                k = line.find("*/", j)
                if k < 0:
                    break
                in_block = False
                j = k + 2
                continue
            if not hash_comments and ch == "/" and j + 1 < n and line[j + 1] == "/":
                break
            if not hash_comments and ch == "/" and j + 1 < n and line[j + 1] == "*":
                if rust:
                    block_depth = 1
                else:
                    in_block = True
                j += 2
                continue
            if not hash_comments and not rust and ch == "/":
                # 可能是正则字面量：看前一个非空白字符是否像表达式开头
                k = j - 1
                while k >= 0 and line[k] in " \t":
                    k -= 1
                if k < 0 or line[k] in REGEX_PREV:
                    j += 1
                    in_class = False
                    closed = False
                    while j < n:
                        c = line[j]
                        if c == "\\":
                            j += 2
                            continue
                        if c == "[":
                            in_class = True
                        elif c == "]":
                            in_class = False
                        elif c == "/" and not in_class:
                            closed = True
                            j += 1
                            break
                        j += 1
                    if closed:
                        while j < n and line[j].isalpha():
                            j += 1
                        continue
                    continue
            if rust and ch == "#" and j + 1 < n and (
                line[j + 1] == "[" or (line[j + 1] == "!" and j + 2 < n and line[j + 2] == "[")
            ):
                attr_depth = 1
                j += 2 if line[j + 1] == "[" else 3
                continue
            if ch == "#":
                if hash_comments:
                    break
                # TS 私有成员 `#name` 在标识符前：跳过 `#` 继续扫
                j += 1
                continue
            if rust:
                raw_info = rs_raw_start(line, j)
                if raw_info is not None:
                    start_content, hashes = raw_info
                    closer = '"' + ("#" * hashes)
                    k = line.find(closer, start_content)
                    if k >= 0:
                        s = line[start_content:k]
                        if s and len(s) <= 120 and s.lower() not in COMMON_LITERALS:
                            out.add("str:" + s)
                        j = k + len(closer)
                        continue
                    in_raw_hashes = hashes
                    raw_buf = [line[start_content:]]
                    break
                if ch == "'":
                    ce = rs_char_end(line, j)
                    j = ce if ce is not None else (j + 1)
                    continue
            if hash_comments and ch in "'\"" and line.startswith(ch * 3, j):
                delim = ch * 3
                j += 3
                closed = False
                while j < n:
                    if line[j] == "\\":
                        j += 2
                        continue
                    if line.startswith(delim, j):
                        j += 3
                        closed = True
                        break
                    j += 1
                if not closed:
                    in_triple = delim
                    break
                continue
            if ch in "'\"":
                quote = ch
                j += 1
                buf = []
                while j < n:
                    c = line[j]
                    if c == "\\":
                        if j + 1 < n:
                            nxt = line[j + 1]
                            buf.append(_ESCAPES.get(nxt, nxt))
                        j += 2
                        continue
                    if c == quote:
                        j += 1
                        break
                    buf.append(c)
                    j += 1
                s = "".join(buf)
                if s and len(s) <= 120 and s.lower() not in COMMON_LITERALS:
                    out.add("str:" + s)
                continue
            if ch == "`" and not rust:
                j += 1
                closed = False
                while j < n:
                    if line[j] == "\\":
                        j += 2
                        continue
                    if line[j] == "`":
                        j += 1
                        closed = True
                        break
                    j += 1
                if not closed:
                    in_template = True          # 跨行模板字符串：后续行继续跳过
                    break
                continue
            is_dot_num = (ch == "." and j + 1 < n and line[j + 1].isdigit()
                          and (j == 0 or not (line[j - 1].isalnum() or line[j - 1] in "_$")))
            is_neg_num = (ch == "-" and j + 1 < n and (
                line[j + 1].isdigit()
                or (line[j + 1] == "." and j + 2 < n and line[j + 2].isdigit())))
            if ch.isdigit() or is_dot_num or is_neg_num:
                start_j = j
                neg = False
                if ch == "-":
                    # 只有前面像表达式开头时才把 `-` 当负号（`a-1` / `a - 1` 不算）
                    k = j - 1
                    while k >= 0 and line[k] in " \t":
                        k -= 1
                    ok = k < 0 or line[k] in REGEX_PREV
                    if not ok and line[k].isalpha():
                        w = k
                        while w >= 0 and (line[w].isalnum() or line[w] in "_$"):
                            w -= 1
                        ok = line[w + 1:k + 1] in SIGN_KEYWORDS
                    if not ok:
                        j += 1
                        continue
                    neg = True
                    j += 1
                prev_is_range = rust and j >= 2 and line[j - 2:j] == ".."
                if j > 0 and start_j == j and not prev_is_range and (
                    line[j - 1].isalnum() or line[j - 1] in "_."
                ):
                    j += 1
                    continue
                m = _NUM_RE.match(line, j)
                if m:
                    val = _norm_number(m.group(0))
                    if val is not None and val not in COMMON_LITERALS:
                        prefix = "-" if neg and val != "0" else ""
                        out.add("num:" + prefix + val)
                    j = m.end()
                    if rust:
                        sm = RS_SUFFIX_RE.match(line, j)
                        if sm:
                            j = sm.end()
                    continue
                j += 1
                continue
            j += 1
    return out


def extract_literals(data, lines_fn):
    """按单元源码范围提取字面量；记录缺失文件与截断单元（写进 diagnostics）。"""
    files = data["files"]
    units = data["units"]
    by_file = defaultdict(list)
    for u, (fid, s0, e0, _name, _desc) in enumerate(units):
        by_file[fid].append((u, s0, e0))
    out = [() for _ in units]
    missing_files = []
    truncated_units = 0
    for fid, rows in by_file.items():
        path = files[fid]
        lines = lines_fn(path)
        if lines is None:
            missing_files.append(path)
            continue
        hash_comments, rust = lang_flags(path)
        for u, s0, e0 in rows:
            lo = max(0, min(s0, len(lines)))
            if e0 + 1 - lo > _MAX_UNIT_LINES:
                truncated_units += 1
            hi = min(len(lines), max(lo, e0 + 1), lo + _MAX_UNIT_LINES)
            out[u] = tuple(sorted(literal_tokens(lines[lo:hi], hash_comments=hash_comments, rust=rust)))
    data["unit_literals"] = out
    data["literal_missing_files"] = missing_files
    data["literal_truncated_units"] = truncated_units
    return data


# ---------- 特征 / 打分 / 聚类 ----------

def build_features(data):
    """符号特征 + 字面量特征，统一编号；feat_kind 标记来源。"""
    sym_desc = data["sym_desc"]
    sym_id = data["sym_id"]
    feat_id = {}
    feat_name = []
    feat_kind = []
    sym_feat = array("i", bytes(4 * len(sym_desc)))      # 0 表示无
    for sym, sid in sorted(sym_id.items()):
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
    for u, lits in enumerate(data.get("unit_literals") or ()):
        for tok in lits:  # pyright: ignore[reportGeneralTypeIssues]
            key = "l:" + tok
            fid = feat_id.get(key)
            if fid is None:
                fid = len(feat_name) + 1
                feat_id[key] = fid
                feat_name.append(tok)              # 保留 num:/str: 前缀，避免 13 与 "13" 混淆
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

    feat_kind = data["feat_kind"]
    feat_sets = [set(fl) for fl in unit_feats]
    sym_sets, lit_sets = [], []
    sym_idf_sum = [0.0] * n
    lit_idf_sum = [0.0] * n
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
    min_shared = params["min_shared"]
    scored = []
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
                shared.append(f)
                sidf += idf[f - 1]
        if not shared or sidf <= 0.0:
            continue
        shared_sym = [f for f in shared if feat_kind[f - 1] != "lit"]
        shared_lit = [f for f in shared if feat_kind[f - 1] == "lit"]
        c_sym, c_lit = len(shared_sym), len(shared_lit)
        if c_sym < 1 and c_lit < 1:
            continue
        lit_a, lit_b = lit_sets[a], lit_sets[b]
        literal_diff = bool(lit_a) and bool(lit_b) and lit_a != lit_b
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
        count_term = (c_sym + c_lit) / float(c_sym + c_lit + 2.0)
        literal_diff_signal = 1.0 if literal_diff else 0.0
        if sym_union > 0:
            score = min(1.0, 0.45 * symbol_sim + 0.35 * literal_sim
                        + 0.10 * count_term + 0.10 * literal_diff_signal)
        else:
            score = min(1.0, 0.55 * literal_sim + 0.15 * count_term
                        + 0.10 * literal_diff_signal)
        shared.sort(key=lambda f: (-idf[f - 1], feat_name[f - 1], f))
        sym_equal = sym_sets[a] == sym_sets[b]
        lit_equal = lit_a == lit_b
        meta = {
            "shared": len(shared),
            "shared_symbols": c_sym,
            "shared_literals": c_lit,
            "symbol_sim": round(symbol_sim, 4),
            "literal_diff_signal": round(literal_diff_signal, 4),
            "literal_diff": bool(literal_diff),
            "full_equal": bool(sym_equal and lit_equal),
            "idf": round(sidf, 4),
            "has_literals": bool(lit_a | lit_b),
        }
        scored.append((score, sidf, a, b, tuple(shared), bool(lit_a | lit_b), meta))
    scored.sort(key=lambda x: (-x[0], -len(x[4]), -x[1], x[2], x[3]))
    pairs = scored[:params["top"]]
    return {"pairs": pairs, "rare": rare, "idf": idf,
            "candidate_pairs": len(cnt), "passing": len(scored),
            "units": n, "features_total": nfeat, "dropped": dropped,
            "threshold": thr, "df_cut": df_cut}


def cluster(pairs, data, st, params):
    """complete-link 并查集：跨组任意一对成员都得有 ≥min_shared 个共享稀有特征。"""
    min_shared = params["min_shared"]
    max_group = params["max_group"]
    rare = st["rare"]
    unit_feats = data["unit_feats"]
    feat_kind = data["feat_kind"]
    sym_sets = [{int(f) for f in fl if rare[int(f) - 1] and feat_kind[int(f) - 1] != "lit"}
                for fl in unit_feats]
    lit_sets = [{int(f) for f in fl if rare[int(f) - 1] and feat_kind[int(f) - 1] == "lit"}
                for fl in unit_feats]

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
            su, lu = sym_sets[u], lit_sets[u]
            for v in b:
                sv, lv = sym_sets[v], lit_sets[v]
                c_sym = len(su & sv)
                c_lit = len(lu & lv)
                if c_sym < 1 and c_lit < 1:
                    return False
                diff = bool(lu) and bool(lv) and lu != lv
                if c_sym + c_lit + (1 if diff else 0) < min_shared:
                    return False
        return True

    accepted = []
    blocked = 0
    for score, sidf, a, b, shared, has_lit, meta in pairs:
        for u in (a, b):
            parent.setdefault(u, u)
            members.setdefault(u, [u])
        ra, rb = find(a), find(b)
        if ra == rb:
            accepted.append((score, sidf, a, b, shared, has_lit, meta))
            continue
        ma, mb = members[ra], members[rb]
        if len(ma) + len(mb) > max_group or not coherent(ma, mb):
            blocked += 1
            continue
        parent[rb] = ra
        members[ra] = ma + mb
        members.pop(rb, None)
        accepted.append((score, sidf, a, b, shared, has_lit, meta))

    best = {}
    best_meta = {}
    comp_feats = defaultdict(lambda: defaultdict(int))
    shared_sample = {}
    for score, _sidf, a, _b, shared, _has_lit, meta in accepted:
        r = find(a)
        if score > best.get(r, -1.0):
            best[r] = score
            best_meta[r] = dict(meta)
        shared_sample.setdefault(r, shared)
        for f in shared:
            comp_feats[r][f] += 1

    feat_name = data["feat_name"]
    out = []
    for r, mem in members.items():
        if len(mem) < 2:
            continue
        feats = [f for f, c in sorted(
            comp_feats[r].items(),
            key=lambda kv: (-kv[1], -st["idf"][kv[0] - 1], feat_name[kv[0] - 1], kv[0]))
            if c >= 2][:10]
        if not feats:
            feats = list(shared_sample.get(r, ()))[:10]
        out.append({"score": round(best.get(r, 0.0), 4), "members": sorted(mem),
                    "feats": feats, "extra": dict(best_meta.get(r) or {})})
    out.sort(key=lambda g: (-g["score"], -len(g["members"]), g["members"]))
    return out, blocked


def _unit_impl_info(unit_sym, impl_bases):
    """返回 (owner_class_sym, frozenset(base_syms))。"""
    bases = set(impl_bases.get(unit_sym) or ())
    owners = method_owners(unit_sym)
    owner = owners[0] if owners else ""
    for own in owners:
        bases.update(impl_bases.get(own) or ())
    return owner, frozenset(bases)


def has_direct_call(call_edges, u_indices):
    """判定成员组内是否存在占半数及以上配对的严格单向直接调用关系（互调/互相递归不算）。"""
    n = len(u_indices)
    if not call_edges or n < 2:
        return False
    total_pairs = n * (n - 1) // 2
    unidir_pairs = 0
    for i in range(n):
        ui = u_indices[i]
        for j in range(i + 1, n):
            uj = u_indices[j]
            if ((ui, uj) in call_edges) != ((uj, ui) in call_edges):
                unidir_pairs += 1
    return unidir_pairs > 0 and unidir_pairs * 2 >= total_pairs


def _group_numeric_diff(group_units, unit_feats, feat_name, feat_kind):
    """组内双边数值字面量分歧：至少 2 个成员含 `num:` 字面量且集合不相同。"""
    num_sets = []
    for u in group_units:
        nums = {feat_name[f - 1][4:] for f in (unit_feats[u] or ())
                if feat_kind[f - 1] == "lit" and feat_name[f - 1].startswith("num:")}
        if nums:
            num_sets.append(nums)
    if len(num_sets) < 2:
        return False, []
    first = num_sets[0]
    if all(s == first for s in num_sets[1:]):
        return False, []
    union = set().union(*num_sets)
    inter = set.intersection(*num_sets)
    return True, sorted(union - inter)[:6]


def run(iter_docs, keep, params, lines=None):
    data = extract(iter_docs, keep)
    if lines is not None:
        extract_literals(data, lines)
    build_features(data)
    st = score_pairs(data, params)
    groups, blocked = cluster(st["pairs"], data, st, params)
    files = data["files"]
    units = data["units"]
    unit_syms = data.get("unit_syms") or [""] * len(units)
    impl_bases = data.get("impl_bases") or {}
    call_edges = data.get("call_edges") or set()
    unit_feats = data["unit_feats"]
    feat_name = data["feat_name"]
    feat_kind = data["feat_kind"]
    ast_gate = params["ast_gate"]

    res_groups = []
    ast_gate_dropped = 0
    ast_parsed_groups = 0
    same_base_groups = 0
    pc_groups = 0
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
        single_lit_only = (not syms) and (len(lits) == 1)
        u_indices = g["members"]
        members = ["%s:%d-%d:%s" % (files[units[u][0]], units[u][1] + 1,
                                    units[u][2] + 1, units[u][3]) for u in u_indices]
        extra = dict(g.get("extra") or {})
        if extra:
            extra["has_literals"] = bool(lits)
        if single_lit_only:
            extra["single_lit_only"] = True
        if has_direct_call(call_edges, u_indices):
            extra["direct_call"] = True

        # SCIP is_implementation 软信号（不硬删）
        same_base_impl = False
        if impl_bases:
            infos = [_unit_impl_info(unit_syms[u], impl_bases) for u in u_indices]
            for i in range(len(infos)):
                o1, b1 = infos[i]
                if not b1:
                    continue
                for j in range(i + 1, len(infos)):
                    o2, b2 = infos[j]
                    if b2 and (b1 & b2) and (not o1 or not o2 or o1 != o2):
                        same_base_impl = True
                        break
                if same_base_impl:
                    break
        extra["same_base_impl"] = same_base_impl
        if same_base_impl:
            same_base_groups += 1

        # 严格数值常量分歧（保留原有 literal_diff / literal_diff_signal 兼容）
        num_diff, diff_nums = _group_numeric_diff(u_indices, unit_feats, feat_name, feat_kind)

        # 候选级按需 AST 规则门控与结构特征（无源码或解析失败不触发门控，不写 0）
        if lines is not None:
            parsed_feats = []
            for u in u_indices:
                rel = files[units[u][0]]
                src_lines = lines(rel)
                if not src_lines:
                    continue
                feat = ast_engine.extract_function(
                    rel, src_lines, units[u][1] + 1, units[u][2] + 1, units[u][3])
                if feat is not None:
                    parsed_feats.append(feat)
            if len(parsed_feats) >= 2:
                ast_parsed_groups += 1
                rule_members = sum(1 for ft in parsed_feats if ft["has_rule_logic"])
                if ast_gate and rule_members < 2:
                    ast_gate_dropped += 1
                    continue
                best_skel = 0.0
                best_dec = 0
                ast_num_diff = False
                ast_diff_nums = []
                for i in range(len(parsed_feats)):
                    for j in range(i + 1, len(parsed_feats)):
                        dec_s, skel_s, nd, dn = ast_engine.pair_ast_metrics(
                            parsed_feats[i], parsed_feats[j])
                        if skel_s > best_skel:
                            best_skel = skel_s
                        if dec_s > best_dec:
                            best_dec = dec_s
                        if nd:
                            ast_num_diff = True
                            for item in dn:
                                if item not in ast_diff_nums and len(ast_diff_nums) < 6:
                                    ast_diff_nums.append(item)
                pc = ast_engine.group_producer_consumer(parsed_feats)
                if pc:
                    pc_groups += 1
                extra["ast_parsed"] = len(parsed_feats)
                extra["rule_members"] = rule_members
                extra["ast_skel_sim"] = best_skel
                extra["ast_dec_shared"] = best_dec
                extra["ast_num_diff"] = ast_num_diff
                extra["producer_consumer"] = pc
                if ast_num_diff:
                    num_diff = True
                    for item in ast_diff_nums:
                        if item not in diff_nums and len(diff_nums) < 6:
                            diff_nums.append(item)

        extra["numeric_diff"] = num_diff
        if diff_nums:
            extra["diff_numbers"] = diff_nums
        res_groups.append({"members": members, "score": g["score"],
                           "evidence": evidence, "extra": extra})

    diagnostics = {
        "documents": data["ndocs"],
        "units": st["units"],
        "units_with_features": sum(1 for fl in data["unit_feats"] if fl),
        "features_total": st["features_total"],
        "features_rare": st["features_total"] - st["dropped"],
        "literal_features": sum(1 for k in feat_kind if k == "lit"),
        "literals_missing_files": sorted(set(data.get("literal_missing_files") or [])),
        "literals_truncated_units": data.get("literal_truncated_units", 0),
        "dropped_common_features": st["dropped"],
        "df_threshold": st["threshold"],
        "candidate_pairs": st["candidate_pairs"],
        "pairs_passing_min_shared": st["passing"],
        "output_pairs": len(st["pairs"]),
        "groups": len(res_groups),
        "merges_blocked_by_cohesion_or_cap": blocked,
        "ast_backends": ast_engine.active_backends(),
        "ast_parsed_groups": ast_parsed_groups,
        "ast_gate_dropped": ast_gate_dropped,
        "same_base_impl_groups": same_base_groups,
        "producer_consumer_groups": pc_groups,
    }
    return {"groups": res_groups, "diagnostics": diagnostics, "artifacts": {}}
