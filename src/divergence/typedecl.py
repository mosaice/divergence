"""材料包末尾的「类型定义」一节：成员签名里引用到的**本仓库类型**。

口径：

- 从索引取出本仓库内定义的 interface / type alias / enum / class（定义位置取自定义
  occurrence 的 enclosing_range），按定义位置读源码。
- 成员的签名 = 从定义行到函数体 ``{`` / 箭头 ``=>`` / 声明 ``;`` 之前；签名范围内
  occurrence 指向的类型定义算「被这个成员引用」。成员本身是 type alias 时取整个定义范围。
- 追一层：引用的类型是 type alias 时，再把该 alias 定义范围内直接引用的本仓库类型带上。
- 成员读到的字段（同字段层用的字段/属性符号）：从符号直接找到声明它的类型，这类定义排最前。
- 同一类型只放一次；先按「字段声明优先、再按被几个成员引用」降序排序；
  单个定义最多 MAX_DEF_LINES 行，整节最多 MAX_SECTION_LINES 行。

索引读两趟：第一趟只收集类型定义，第二趟只留成员文件与 type alias 定义文件里的
occurrence（避免把几百万个 occurrence 全放内存）。
"""

from collections import OrderedDict

from . import indexfile, profiles
from .files import read_lines as _read_lines_raw
from .langs import fence_lang
from .scipdesc import field_owners, range_lines, type_name

MAX_DEF_LINES = 60
MAX_SECTION_LINES = 400

_FILE_CACHE_MAX = 256








def _span(rng):
    """SCIP range -> (起行, 止行)，1 基含首尾；无 range 返回 None。"""
    if not rng:
        return None
    s0, e0 = range_lines(rng)
    return s0 + 1, max(s0, e0) + 1


def _cached_lines(repo, path, cache):
    if path in cache:
        if isinstance(cache, OrderedDict):
            cache.move_to_end(path)
        return cache[path]
    if len(cache) >= _FILE_CACHE_MAX:
        if isinstance(cache, OrderedDict):
            cache.popitem(last=False)
        else:
            cache.clear()
    lines = _read_lines_raw(repo, path)
    cache[path] = lines
    return lines


def _for_path(prof, path):
    if isinstance(prof, profiles.AutoProfile):
        return prof.for_path(path)
    return prof


def _match_decl(file_prof, lines, start, end, name):
    """在定义起点附近匹配类型声明（兼容 Rust 属性 `#[derive(...)]` / 文档注释 `///` 写在定义行上方）。"""
    lo = max(1, start)
    hi = min(len(lines), max(lo, end), lo + 8)
    for ln in range(lo, hi + 1):
        text = lines[ln - 1]
        kind, decl_name = file_prof.type_decl(text)
        if kind and decl_name == name:
            return kind, decl_name
        stripped = text.strip()
        if not stripped or stripped.startswith(("#[", "#![", "///", "//!", "//")):
            continue
        break
    return None, None


def _index_defs(repo, iter_docs, keep, profile, log=None):
    """第一趟：本仓库内类型定义 -> {symbol: {path, start, end, name, kind}}。"""
    defs = {}
    tried = set()
    cache = OrderedDict()
    ndocs = 0
    for doc in iter_docs():
        ndocs += 1
        path = doc.get("relative_path") or ""
        if not keep(path):
            continue
        file_prof = _for_path(profile, path)
        for o in doc.get("occurrences") or []:
            if not ((o.get("symbol_roles") or 0) & 1):
                continue
            sym = o.get("symbol") or ""
            name = type_name(sym)
            if not name or sym in tried:
                continue
            tried.add(sym)
            rng = o.get("enclosing_range") or o.get("range")
            span = _span(rng)
            lines = _cached_lines(repo, path, cache)
            if not span or not lines or span[0] > len(lines):
                continue
            kind, decl_name = _match_decl(file_prof, lines, span[0], span[1], name)
            if not kind or decl_name != name:
                continue
            defs[sym] = {"path": path, "start": span[0],
                         "end": min(span[1], len(lines)),
                         "name": name, "kind": kind}
    if log:
        log.info("[types] docs=%d 本仓库类型定义=%d" % (ndocs, len(defs)))
    return defs




def _index_occurrences(iter_docs, watch, defs):
    """第二趟：只留 watch 文件里指向类型定义 / 字段声明的 occurrence。"""
    occ = {}
    owners = {}
    for doc in iter_docs():
        path = doc.get("relative_path") or ""
        if path not in watch:
            continue
        rows = set()
        for o in doc.get("occurrences") or []:
            sym = o.get("symbol") or ""
            if sym not in defs:
                owner = next((s for s in field_owners(sym) if s in defs), None)
                if not owner:
                    continue
                owners.setdefault(sym, owner)
            rng = o.get("range") or []
            if not rng:
                continue
            rows.add((int(rng[0]), int(rng[1]) if len(rng) > 1 else 0, sym))
        if rows:
            occ[path] = sorted(rows)
    return occ, owners


class TypeIndex(object):
    """类型定义 + 相关 occurrence 的只读索引。"""

    __slots__ = ("repo", "defs", "occ", "owners", "profile", "_cache")

    def __init__(self, repo, defs, occ, owners=None, profile=None):
        self.repo = repo
        self.defs = defs
        self.occ = occ
        self.owners = owners or {}
        self.profile = profile or profiles.get("auto")
        self._cache = OrderedDict()

    def lines(self, path):
        return _cached_lines(self.repo, path, self._cache)

    def refs_in(self, path, lo, hi):
        out = set()
        for line, col, sym in self.occ.get(path) or []:
            if sym in self.defs and (line, col) >= lo and (line, col) <= hi:
                out.add(sym)
        return out

    def field_refs_in(self, path, lo, hi):
        out = set()
        for line, _col, sym in self.occ.get(path) or []:
            if lo <= line + 1 <= hi:
                owner = self.owners.get(sym)
                if owner:
                    out.add(owner)
        return out

    def signature_refs(self, path, start, end):
        lines = self.lines(path)
        if not lines or start > len(lines):
            return set()
        start_line = start - 1
        file_prof = _for_path(self.profile, path)
        kind, _ = file_prof.type_decl(lines[start_line])
        if kind == "type":
            last = min(end, len(lines)) - 1
            hi = (last, len(lines[last]))
        else:
            hi = file_prof.scan_signature(lines, start_line, min(end, len(lines)))
        return self.refs_in(path, (start_line, 0), hi)


def build(repo, scip_json, member_paths, keep, iter_docs=None, log=None, profile=None):
    """建索引：成员文件 + type alias 定义文件的 occurrence 才留。"""
    if iter_docs is None:
        iter_docs = lambda: indexfile.iter_documents(scip_json)  # noqa: E731
    prof = profile or profiles.get("auto")
    defs = _index_defs(repo, iter_docs, keep, prof, log=log)
    watch = set(member_paths)
    watch.update(d["path"] for d in defs.values() if d["kind"] == "type")
    occ, owners = _index_occurrences(iter_docs, watch, defs)
    return TypeIndex(repo, defs, occ, owners, profile=prof)


def _block(index, d, count):
    lines = index.lines(d["path"])
    if not lines:
        return None
    body = lines[d["start"] - 1:d["end"]]
    note = []
    if len(body) > MAX_DEF_LINES:
        note = ["（定义共 %d 行，已截断为前 %d 行）" % (len(body), MAX_DEF_LINES)]
        body = body[:MAX_DEF_LINES]
    return ["### `%s:%d-%d` %s（%s，%d 个成员引用）"
            % (d["path"], d["start"], d["end"], d["name"], d["kind"], count),
            ""] + note + ["```%s" % fence_lang(d["path"])] + body + ["```", ""]


def render_section(members, index, max_lines=None):
    """候选成员（[(文件, 起, 止, 名字)]）-> 材料包末尾的类型定义行；没有类型时返回 []。"""
    limit = MAX_SECTION_LINES if max_lines is None else max(0, int(max_lines))
    counts = {}
    field_syms = set()
    for path, start, end, _ in members:
        got = set(index.field_refs_in(path, start, end))
        field_syms |= got
        got |= set(index.signature_refs(path, start, end))
        extra = set()
        for sym in got:
            d = index.defs.get(sym)
            if not d or d["kind"] != "type":
                continue
            for sub in index.refs_in(d["path"], (d["start"] - 1, 0),
                                     (d["end"] - 1, 10 ** 9)):
                if sub != sym:
                    extra.add(sub)
        got |= extra
        for sym in got:
            counts[sym] = counts.get(sym, 0) + 1
    if not counts:
        return []
    key = lambda sym: (-counts[sym], index.defs[sym]["path"], index.defs[sym]["start"])  # noqa: E731
    ranked = sorted((s for s in counts if s in field_syms), key=key)
    ranked += sorted((s for s in counts if s not in field_syms), key=key)
    out = ["", "## 类型定义", ""]
    used = len(out)
    dropped = 0
    for _i, sym in enumerate(ranked):
        block = _block(index, index.defs[sym], counts[sym])
        if block is None:
            continue
        if used + len(block) > limit - 1:
            dropped += 1
            continue
        out.extend(block)
        used += len(block)
    if dropped:
        out.append("（类型定义截断：还有 %d 个未列出）" % dropped)
    return out
