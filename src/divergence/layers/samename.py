"""同名层：同一个名字的顶层定义出现在 ≥2 个文件。

只看手写源码（ctx.kept），只看顶层定义（描述符里没有 '.'/'#'/'/'/':' 分隔符），
名字相同即归一组，不看内容。同一文件里同名只留一处。

层内分数：文件数 2 → 1.0，更多文件按 2/文件数 递减（同名出现在很多文件里更像
命名约定而不是分叉）。证据 = 名字与文件数。
"""
import re
from collections import defaultdict

from . import register

_SPLIT = re.compile(r"[#.:/]|\(\)\.?")


def _symbol_desc(sym):
    """SCIP 符号 -> 描述符（去掉包/文件路径前缀）。"""
    if "`/" in sym:
        return sym.split("`/", 1)[-1]
    return sym.rsplit(" ", 1)[-1]


def _top_name(sym):
    """顶层定义的短名；不是顶层定义返回 None。"""
    if not sym or sym.startswith("local "):
        return None
    desc = _symbol_desc(sym)
    # 以 '/' 结尾是模块符号，以 ':' 结尾是 SCIP meta 描述符（匿名成员），都不是定义
    if not desc or desc.endswith("/") or desc.endswith(":"):
        return None
    parts = [x for x in _SPLIT.split(desc) if x]
    if len(parts) != 1:      # 有命名空间/成员层级 -> 不是顶层定义
        return None
    name = parts[0].strip("`")
    return name or None


@register
class Samename(object):
    NAME = "samename"
    ORDER = 1
    TITLE = "同名顶层定义出现在多个文件"

    @staticmethod
    def run(ctx):
        sites = defaultdict(list)        # name -> [(path, start, end)]
        seen = set()                     # (path, name)
        ndocs = 0
        ndefs = 0
        for doc in ctx.documents():
            ndocs += 1
            path = doc.get("relative_path") or ""
            if not ctx.kept(path):
                continue
            for o in doc.get("occurrences") or []:
                if not ((o.get("symbol_roles") or 0) & 1):
                    continue
                name = _top_name(o.get("symbol") or "")
                if not name:
                    continue
                rng = o.get("enclosing_range") or o.get("range")
                if not rng:
                    continue
                ndefs += 1
                if (path, name) in seen:      # 同一文件同名只留一处
                    continue
                seen.add((path, name))
                start = rng[0] + 1
                end = (rng[2] if len(rng) == 4 else rng[0]) + 1
                sites[name].append((path, start, end))

        groups = []
        for name in sorted(sites):
            entries = sites[name]
            files = {p for p, _, _ in entries}
            if len(files) < 2:
                continue
            entries.sort()
            groups.append({
                "members": ["%s:%d-%d:%s" % (p, s, e, name) for p, s, e in entries],
                "score": round(min(1.0, 2.0 / len(files)), 4),
                "evidence": "name:%s;files:%d" % (name, len(files)),
            })
        ctx.log.info("[samename] docs=%d 顶层定义=%d 同名多文件组=%d"
                     % (ndocs, ndefs, len(groups)))
        return groups
