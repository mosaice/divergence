"""标识符相似度层 @v2：候选生成器（class 方法尾名 + containment + 频次截断 + 锚点）。

v2 变更（历史基准 R1/P1）：
- 覆盖 **class 方法**（v1 已用 is_unit_desc；v2 明确同一文件/跨文件都可）；
- 高频 token 截断（df 阈值，默认 max_df_ratio=0.01 / max_df_abs=100 / df_floor=8），
  避免 `perform_mutation` 等通用词把候选打爆；
- 只作为候选生成器：除名字相似外，必须有锚点之一：
  * 同路径（same_path），或
  * 源码至少共享 1 个 literal 或 field/identifier，或
  * body token-shape 4-shingle Jaccard >= anchor_shape_min（默认 0.75，min_tokens=16）。
  （源码不可读时锚点视为 unknown 放行，仅用于离线 fixture。）
默认仍 **不进默认 layers**（opt-in）。"""
import math
import re
from collections import defaultdict

from ...model import format_member
from ...params import Spec
from ...scipdesc import is_unit_desc, range_lines, short_name, split_sym
from .. import register_layer
from ..fieldset.core import literal_tokens

_TOKEN_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|\d+")
_ID_RE = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")
_STOP = frozenset({"get", "set", "is", "has", "to", "from", "with", "for",
                   "the", "and", "init", "main"})
_KEYWORDS = frozenset('''if else for while return def class function const let var new await async
try except catch finally raise throw import from as in of not and or is none null true
false this self super switch case break continue yield lambda with assert del global
nonlocal pass do typeof instanceof extends implements interface type enum public private
protected static readonly export default local func end var let'''.split())
_SHAPE_KW = frozenset('''if else for while return def class function const let var new await
async try except catch finally raise throw import from as in of not and or is none null
true false this self super switch case break continue yield lambda with assert del global
nonlocal pass do typeof instanceof extends implements interface type enum public private
protected static readonly export default'''.split())
_SHAPE_RE = re.compile(r'''"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|
    \d+(?:\.\d+)?|[A-Za-z_$][A-Za-z0-9_$]*|
    ===|!==|==|!=|>=|<=|&&|\|\||=>|\+=|-=|\*=|/=|\*\*|\+\+|--|\?\.|\?\?|::|->|<<|>>|\S''',
    re.X)


def _tokens(name):
    return frozenset(t for t in (x.lower() for x in _TOKEN_RE.findall(name))
                     if len(t) >= 2 and t not in _STOP)


def _shape_tokens(lines):
    """归一化 token 流：字符串/数字/布尔/标识符 -> 占位，保留关键字与运算符。"""
    if not lines:
        return []
    src = "\n".join(lines)
    src = re.sub(r"/\*.*?\*/", " ", src, flags=re.S)
    src = re.sub(r"//.*", " ", src)
    out = []
    for m in _SHAPE_RE.finditer(src):
        tok = m.group(0)
        if tok[0] in "\"'`":
            out.append("<str>")
        elif tok[0].isdigit():
            out.append("<num>")
        elif tok in ("true", "false", "True", "False"):
            out.append("<bool>")
        elif re.match(r"^[A-Za-z_$]", tok):
            out.append(tok if tok in _SHAPE_KW else "<id>")
        else:
            out.append(tok)
    return out


def _shingles(toks, k):
    if len(toks) < k:
        return set()
    return {tuple(toks[i:i + k]) for i in range(len(toks) - k + 1)}


def _shape_sim(a_lines, b_lines, k=4, min_tokens=16):
    ta, tb = _shape_tokens(a_lines), _shape_tokens(b_lines)
    if len(ta) < min_tokens or len(tb) < min_tokens:
        return 0.0
    sa, sb = _shingles(ta, k), _shingles(tb, k)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / float(len(sa | sb))


def _unit_info(data, unit, params, cache):
    """懒加载单成员锚点信息（源码缺失时 unknown=True）。"""
    key = id(unit)
    if key in cache:
        return cache[key]
    lines = data.lines(unit["path"])
    if lines is not None:
        lines = lines[unit["start"] - 1:unit["end"]]
    if not lines:
        info = {"known": False}
    else:
        lits = literal_tokens(lines)
        idents = {x for x in _ID_RE.findall("\n".join(lines))
                  if len(x) >= 2 and x not in _KEYWORDS}
        toks = _shape_tokens(lines)
        k = params["anchor_shape_shingle"]
        info = {"known": True, "literals": lits, "idents": idents,
                "ntokens": len(toks), "shingles": _shingles(toks, k)}
    cache[key] = info
    return info


def _anchors(path_a, info_a, path_b, info_b, params):
    """返回 (ok, anchor_kinds)。same_path 直接通过；源码缺失(unknown)时放行。"""
    kinds = []
    if path_a == path_b:
        return True, ["same_path"]
    if not info_a.get("known") or not info_b.get("known"):
        return True, ["unknown"]
    if info_a["literals"] & info_b["literals"]:
        kinds.append("literal")
    if info_a["idents"] & info_b["idents"]:
        kinds.append("field")
    sa, sb = info_a["shingles"], info_b["shingles"]
    if (info_a["ntokens"] >= params["anchor_shape_min_tokens"]
            and info_b["ntokens"] >= params["anchor_shape_min_tokens"]
            and sa and sb):
        sim = len(sa & sb) / float(len(sa | sb))
        if sim >= params["anchor_shape_min"]:
            kinds.append("shape")
    return bool(kinds), kinds


@register_layer
class NameSimV2(object):
    NAME = "name_sim"
    VERSION = 2
    ORDER = 3
    TITLE = "标识符 token 相似 + 方法名 + 频次截断 + 锚点（候选生成器）"
    PARAMS = {
        "min_score": Spec(float, 0.5, min=0.0, max=1.0,
                          doc="名字 token containment（|交|/min(|A|,|B|)）最小分"),
        "min_shared_tokens": Spec(int, 1, min=1, doc="至少共享几个非高频 token"),
        "min_name_len": Spec(int, 4, min=2, doc="名字短于该长度不参与"),
        "max_group": Spec(int, 10, min=2, doc="组大小上限"),
        "top_pairs": Spec(int, 500, min=1, doc="最多保留多少候选对"),
        "max_df_ratio": Spec(float, 0.01, min=0.0,
                             doc="token 频次比例阈值（df <= max_df_ratio*units 才可用）"),
        "max_df_abs": Spec(int, 100, min=1, doc="token df 绝对上限"),
        "df_floor": Spec(int, 8, min=1, doc="token df 阈值下限"),
        "anchor_shape_min": Spec(float, 0.75, min=0.0, max=1.0,
                                 doc="body token-shape Jaccard 锚点阈值"),
        "anchor_shape_shingle": Spec(int, 4, min=1, doc="shape shingle 长度"),
        "anchor_shape_min_tokens": Spec(int, 16, min=1,
                                        doc="shape 锚点要求的最小 token 数"),
        "rarity_weight": Spec(float, 0.4, min=0.0, max=1.0,
                              doc="组/配对分中 token-IDF 稀有度权重（其余为 containment）"),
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
        n = len(units)
        df = defaultdict(int)
        for u in units:
            for t in u["tokens"]:
                df[t] += 1
        thr = min(params["max_df_abs"],
                  max(params["df_floor"], params["max_df_ratio"] * n))
        rare_tokens = {t for t, c in df.items() if c <= thr}
        idf = {t: math.log((n + 1.0) / (c + 1.0)) + 0.1 for t, c in df.items()}
        by_token = defaultdict(list)
        for i, u in enumerate(units):
            for tok in (u["tokens"] & rare_tokens):
                by_token[tok].append(i)
        raw_pairs = {}
        for _tok, idxs in by_token.items():
            for a in idxs:
                for b in idxs:
                    if a >= b:
                        continue
                    ua, ub = units[a], units[b]
                    if (ua["path"], ua["name"]) == (ub["path"], ub["name"]):
                        continue
                    shared_all = ua["tokens"] & ub["tokens"]
                    shared_rare = shared_all & rare_tokens
                    if len(shared_all) < params["min_shared_tokens"] or not shared_rare:
                        continue
                    containment = len(shared_all) / float(
                        min(len(ua["tokens"]), len(ub["tokens"])))
                    if containment < params["min_score"]:
                        continue
                    shared_idf = sum(idf[t] for t in shared_all)
                    den_a = sum(idf[t] for t in ua["tokens"])
                    den_b = sum(idf[t] for t in ub["tokens"])
                    rarity_sim = shared_idf / max(1e-9, min(den_a, den_b))
                    score = ((1.0 - params["rarity_weight"]) * containment
                             + params["rarity_weight"] * rarity_sim)
                    raw_pairs[(a, b)] = (round(score, 4),
                                         tuple(sorted(shared_all)))
        ranked = sorted(raw_pairs.items(), key=lambda kv: (-kv[1][0], -len(kv[1][1]), kv[0]))
        # 锚点过滤后再截断 top_pairs（成员锚点信息懒加载并缓存）
        info_cache = {}
        kept = []
        for (a, b), (score, shared) in ranked:
            ua, ub = units[a], units[b]
            if ua["path"] == ub["path"]:
                kinds = ["same_path"]
            else:
                ok, kinds = _anchors(ua["path"], _unit_info(data, ua, params, info_cache),
                                     ub["path"], _unit_info(data, ub, params, info_cache),
                                     params)
                if not ok:
                    continue
            kept.append(((a, b), (score, shared), kinds))
            if len(kept) >= params["top_pairs"]:
                break

        parent = list(range(n))

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        groups = defaultdict(set)
        best = {}
        shared_by = defaultdict(set)
        kinds_by = defaultdict(set)
        for (a, b), (score, shared), kinds in kept:
            ra, rb = find(a), find(b)
            if ra == rb:
                groups[ra].update((a, b))
                kinds_by[ra].update(kinds)
                continue
            merged_size = len(groups[ra] | groups[rb] | {a, b})
            if merged_size > params["max_group"]:
                continue
            parent[rb] = ra
            groups[ra] = groups[ra] | groups[rb] | {a, b}
            groups.pop(rb, None)
            best[ra] = max(best.get(ra, 0.0), best.pop(rb, 0.0), score)
            shared_by[ra] = shared_by[ra] | shared_by.pop(rb, set()) | set(shared)
            kinds_by[ra] = kinds_by[ra] | kinds_by.pop(rb, set()) | set(kinds)

        res = []
        for root, idxs in groups.items():
            uniq = sorted(set(idxs))
            if len(uniq) < 2:
                continue
            members = [format_member(units[i]["path"], units[i]["start"],
                                     units[i]["end"], units[i]["name"]) for i in uniq]
            toks = sorted(shared_by[root])[:10]
            anchors = sorted(kinds_by[root])
            res.append({"members": members, "score": best[root],
                        "evidence": "tokens:" + ",".join(toks),
                        "extra": {"name_tokens": toks, "anchors": anchors}})
        res.sort(key=lambda g: (-g["score"], -len(g["members"]), g["members"]))
        return {"groups": res, "diagnostics": {"units": n,
                                               "df_threshold": thr,
                                               "raw_pairs": len(raw_pairs),
                                               "pairs": len(kept),
                                               "groups": len(res)}, "artifacts": {}}
