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
import os
import re

from . import indexfile

MAX_DEF_LINES = 60
MAX_SECTION_LINES = 400

_KIND_RE = re.compile(
    r"^\s*(?:export\s+)?(?:declare\s+)?(?:default\s+)?(?:const\s+)?(?:abstract\s+)?"
    r"(interface|type|enum|class)\s+([A-Za-z_$][\w$]*)")
_MEMBER_CHARS = "#.:/()"
_LANG = {"ts": "ts", "tsx": "tsx", "js": "js", "jsx": "jsx", "mjs": "js",
         "cjs": "js", "py": "python", "java": "java", "scala": "scala"}
_FILE_CACHE_MAX = 256


def _lang(path):
    return _LANG.get(os.path.splitext(path)[1].lstrip(".").lower(), "")


def _symbol_desc(sym):
    """SCIP 符号 -> 描述符（去掉包/文件路径前缀）。"""
    if "`/" in sym:
        return sym.split("`/", 1)[-1]
    return sym.rsplit(" ", 1)[-1]


def _type_name(sym):
    """SCIP 符号是「文件下第一层的类型定义」时返回短名，否则 None。"""
    if not sym or sym.startswith("local "):
        return None
    desc = _symbol_desc(sym)
    if not desc.endswith("#"):
        return None
    inner = desc[:-1]
    if not inner or inner.endswith("/"):
        return None
    if any(ch in inner for ch in _MEMBER_CHARS) or any(ch.isspace() for ch in inner):
        return None
    return inner.strip("`") or None


def _decl_kind(text):
    """源码行 -> (种类, 名字)；不是类型声明返回 (None, None)。"""
    m = _KIND_RE.match(text or "")
    if not m:
        return None, None
    return m.group(1), m.group(2)


def _range_lines(rng):
    """occurrence 的 range -> (起行, 止行)，1 基、含首尾。"""
    if not rng:
        return None
    start = int(rng[0]) + 1
    end = int(rng[2]) + 1 if len(rng) >= 4 else start
    return start, max(start, end)


def _read_lines(repo, path, cache):
    if path in cache:
        return cache[path]
    if len(cache) >= _FILE_CACHE_MAX:
        cache.clear()
    try:
        with open(os.path.join(repo, path), encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except OSError:
        lines = None
    cache[path] = lines
    return lines


def _index_defs(repo, iter_docs, keep, log=None):
    """第一趟：本仓库内类型定义 -> {symbol: {path, start, end, name, kind}}。"""
    defs = {}
    tried = set()
    cache = {}
    ndocs = 0
    for doc in iter_docs():
        ndocs += 1
        path = doc.get("relative_path") or ""
        if not keep(path):
            continue
        for o in doc.get("occurrences") or []:
            if not ((o.get("symbol_roles") or 0) & 1):
                continue
            sym = o.get("symbol") or ""
            name = _type_name(sym)
            if not name or sym in tried:
                continue
            tried.add(sym)
            rng = o.get("enclosing_range") or o.get("range")
            span = _range_lines(rng)
            lines = _read_lines(repo, path, cache)
            if not span or not lines or span[0] > len(lines):
                continue
            kind, decl_name = _decl_kind(lines[span[0] - 1])
            if not kind or decl_name != name:
                continue
            defs[sym] = {"path": path, "start": span[0],
                         "end": min(span[1], len(lines)),
                         "name": name, "kind": kind}
    if log:
        log.info("[types] docs=%d 本仓库类型定义=%d" % (ndocs, len(defs)))
    return defs


def _field_owners(sym):
    """字段/属性符号 -> 可能声明它的类型符号（由内到外）。"""
    if not sym or sym.startswith("local "):
        return []
    desc = _symbol_desc(sym)
    if not desc.endswith(".") or desc.endswith(").") or "#" not in desc:
        return []
    prefix = sym[:len(sym) - len(desc)]
    body = desc[:-1]
    owners = []
    while "#" in body:
        body = body.rsplit("#", 1)[0]
        owners.append(prefix + body + "#")
    return owners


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
                owner = next((s for s in _field_owners(sym) if s in defs), None)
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


def _scan_signature(lines, start, end):
    """扫签名区：返回 (行, 列) 结束位置（0 基，不含）。"""
    last = min(end - 1, len(lines) - 1)
    i = max(0, start)
    while i <= last:
        line = lines[i]
        j = 0
        depth_p = depth_b = depth_c = 0
        while j < len(line):
            ch = line[j]
            if ch in "'\"`":
                quote = ch
                j += 1
                while j < len(line):
                    if line[j] == "\\":
                        j += 2
                        continue
                    if line[j] == quote:
                        j += 1
                        break
                    j += 1
                continue
            if ch == "/" and j + 1 < len(line) and line[j + 1] == "/":
                break
            if ch == "/" and j + 1 < len(line) and line[j + 1] == "*":
                k = line.find("*/", j + 2)
                j = len(line) if k < 0 else k + 2
                continue
            if ch == "(":
                depth_p += 1
            elif ch == ")":
                depth_p = max(0, depth_p - 1)
            elif ch == "[":
                depth_b += 1
            elif ch == "]":
                depth_b = max(0, depth_b - 1)
            elif ch == "{":
                if depth_p == 0 and depth_b == 0 and depth_c == 0:
                    return i, j
                depth_c += 1
            elif ch == "}":
                depth_c = max(0, depth_c - 1)
            elif ch == "=" and j + 1 < len(line) and line[j + 1] == ">" \
                    and depth_p == 0 and depth_b == 0 and depth_c == 0:
                return i, j
            elif ch == ";" and depth_p == 0 and depth_b == 0 and depth_c == 0:
                return i, j
            j += 1
        i += 1
    return last, len(lines[last])


class TypeIndex(object):
    """类型定义 + 相关 occurrence 的只读索引。"""

    __slots__ = ("repo", "defs", "occ", "owners", "_cache")

    def __init__(self, repo, defs, occ, owners=None):
        self.repo = repo
        self.defs = defs
        self.occ = occ
        self.owners = owners or {}
        self._cache = {}

    def lines(self, path):
        return _read_lines(self.repo, path, self._cache)

    def refs_in(self, path, lo, hi):
        out = set()
        for line, col, sym in self.occ.get(path) or []:
            if sym in self.defs and (line, col) >= lo and (line, col) <= hi:
                out.add(sym)
        return out

    def field_refs_in(self, path, lo, hi):
        out = set()
        for line, col, sym in self.occ.get(path) or []:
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
        kind, _ = _decl_kind(lines[start_line])
        if kind == "type":
            last = min(end, len(lines)) - 1
            hi = (last, len(lines[last]))
        else:
            hi = _scan_signature(lines, start_line, min(end, len(lines)))
        return self.refs_in(path, (start_line, 0), hi)


def build(repo, scip_json, member_paths, keep, iter_docs=None, log=None):
    """建索引：成员文件 + type alias 定义文件的 occurrence 才留。"""
    if iter_docs is None:
        iter_docs = lambda: indexfile.iter_documents(scip_json)  # noqa: E731
    defs = _index_defs(repo, iter_docs, keep, log=log)
    watch = set(member_paths)
    watch.update(d["path"] for d in defs.values() if d["kind"] == "type")
    occ, owners = _index_occurrences(iter_docs, watch, defs)
    return TypeIndex(repo, defs, occ, owners)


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
            ""] + note + ["```%s" % _lang(d["path"])] + body + ["```", ""]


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
    for i, sym in enumerate(ranked):
        block = _block(index, index.defs[sym], counts[sym])
        if block is None:
            continue
        if used + len(block) > limit:
            dropped = len(ranked) - i
            break
        out.extend(block)
        used += len(block)
    if dropped:
        if used >= limit:
            out = out[:limit - 1]
        out.append("（类型定义截断：还有 %d 个未列出）" % dropped)
    return out
