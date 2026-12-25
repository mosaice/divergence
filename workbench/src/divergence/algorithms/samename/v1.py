"""同名层 @v1：同一个名字的顶层定义出现在 ≥2 个文件。

只看手写源码（data.kept），只看顶层定义（scipdesc.top_name），名字相同即归一组。
分数：文件数 2 → 1.0，更多按 2/文件数 递减。
"""
from collections import defaultdict

from ...model import format_member
from ...params import Spec
from ...scipdesc import top_name
from .. import register_layer


@register_layer
class SamenameV1(object):
    NAME = "samename"
    VERSION = 1
    TITLE = "同名顶层定义出现在多个文件"
    PARAMS = {
        "min_files": Spec(int, 2, min=2,
                          doc="同名定义至少出现在几个文件才成组"),
    }

    def run(self, data, params):
        sites = defaultdict(list)        # name -> [(path, start, end)]
        seen = set()                     # (path, name)
        ndocs = 0
        ndefs = 0
        for doc in data.documents():
            ndocs += 1
            path = doc.get("relative_path") or ""
            if not data.kept(path):
                continue
            for o in doc.get("occurrences") or []:
                if not ((o.get("symbol_roles") or 0) & 1):
                    continue
                name = top_name(o.get("symbol") or "")
                if not name:
                    continue
                rng = o.get("enclosing_range") or o.get("range")
                if not rng:
                    continue
                ndefs += 1
                if (path, name) in seen:          # 同一文件同名只留一处
                    continue
                seen.add((path, name))
                start = int(rng[0]) + 1
                end = (int(rng[2]) if len(rng) == 4 else int(rng[0])) + 1
                sites[name].append((path, start, end))

        groups = []
        for name in sorted(sites):
            entries = sorted(sites[name])
            files = {p for p, _s, _e in entries}
            if len(files) < params["min_files"]:
                continue
            groups.append({
                "members": [format_member(p, s, e, name) for p, s, e in entries],
                "score": round(min(1.0, 2.0 / len(files)), 4),
                "evidence": "name:%s;files:%d" % (name, len(files)),
            })
        groups.sort(key=lambda g: (-g["score"], -len(g["members"]), g["members"]))
        return {
            "groups": groups,
            "diagnostics": {"documents": ndocs, "definitions": ndefs,
                            "groups": len(groups)},
            "artifacts": {},
        }
