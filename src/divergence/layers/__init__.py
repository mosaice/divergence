"""候选层注册表。

「层」= 一种出候选组的口径。每层一个模块 + 一个 `@register` 的类，输出统一格式；
合并去重排序在 divergence/merge.py，加层不用动合并、不用动材料包、不用动判断。

层接口（与 adapters 同一套注册方式）：

    class MyLayer(object):
        NAME = "mylayer"      # 层名，--layers 用它，写进候选的 layers
        ORDER = 3             # 同分时的层次序（小在前）
        TITLE = "…"           # 一句话说明（dv layers 列出来）
        @staticmethod
        def run(ctx):         # 返回组列表

ctx 是 LayerContext：repo（被测仓库根）、scip_json（索引）、cfg（配置）、
out_dir（本次阶段目录）、log；另有 documents()（流式读索引）、kept(path)（手写源码口径）、
layer_dir(name)（本层可写的子目录）。

返回的每个组是 dict：

    {
      "members": ["相对文件:起始行-结束行:名字", ...],   # 至少 2 个
      "score":   0.0 ~ 1.0,      # 层内分数，越大越像同一个事实被写了两份
      "evidence": "证据短串",     # 如 "name:rowHeightPx;files:2" / "fields:heightRule,heightTwips"
    }

行号 1 基、含首尾；「文件:名字」用来跨层判重（行号不参与）。
"""
import os

from .. import indexfile


class LayerContext(object):
    __slots__ = ("repo", "scip_json", "cfg", "out_dir", "log")

    def __init__(self, repo, scip_json, cfg, out_dir, log):
        self.repo = repo
        self.scip_json = scip_json
        self.cfg = cfg
        self.out_dir = out_dir
        self.log = log

    def documents(self):
        """逐个产出 SCIP documents（大索引用 ijson 流式）。"""
        return indexfile.iter_documents(self.scip_json)

    def kept(self, path):
        """这个相对路径算不算手写源码（口径在配置 index.include / exclude）。"""
        return self.cfg.kept(path)

    def layer_dir(self, name):
        d = os.path.join(self.out_dir, name)
        os.makedirs(d, exist_ok=True)
        return d


REGISTRY = {}


def register(cls):
    REGISTRY[cls.NAME] = cls
    return cls


def names():
    return [n for n, _ in sorted(REGISTRY.items(), key=lambda kv: (kv[1].ORDER, kv[0]))]


def resolve(spec):
    """--layers 取值 -> 层名列表（按 ORDER）。未登记的层报错并列出可用层。"""
    if isinstance(spec, str):
        wanted = [x.strip() for x in spec.split(",") if x.strip()]
    else:
        wanted = list(spec or [])
    if not wanted:
        wanted = names()
    for n in wanted:
        if n not in REGISTRY:
            raise ValueError("未知的层 %r；可用层：%s" % (n, ", ".join(names())))
    uniq = list(dict.fromkeys(wanted))
    return sorted(uniq, key=lambda n: (REGISTRY[n].ORDER, n))


def describe():
    return [(n, REGISTRY[n].TITLE) for n in names()]


def run_layer(name, ctx):
    """跑一层并规范化输出：成员去重、至少 2 个、分数夹到 0~1。"""
    groups = REGISTRY[name].run(ctx) or []
    out = []
    for g in groups:
        members = sorted(dict.fromkeys(g.get("members") or []))
        if len(members) < 2:
            continue
        try:
            score = float(g.get("score") or 0.0)
        except (TypeError, ValueError):
            score = 0.0
        out.append({
            "members": members,
            "score": round(max(0.0, min(1.0, score)), 4),
            "evidence": str(g.get("evidence") or "").strip(),
        })
    return out


# 注册内置层（模块里的 @register 在导入时登记；与 adapters 同一套机制）
from . import samename  # noqa: E402,F401
from . import fieldset  # noqa: E402,F401
