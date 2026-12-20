"""索引适配器：把任意语言的仓库变成一个 SCIP JSON。

接口（子类必须实现）：

    name         str
    help         str
    available(cfg)        -> (bool, 原因)      工具在不在
    version(cfg)          -> str               工具版本（写进快照 meta，用于可比性）
    build(repo, out_dir, cfg, log)
                          -> out_dir 里写出 scip.json 和 meta.json

换语言 = 换适配器；候选层、材料包、判断、快照、对比一行都不用动。
"""
import json
import os

from .. import indexfile

REGISTRY = {}


def register(cls):
    REGISTRY[cls.name] = cls
    return cls


def names():
    return sorted(REGISTRY)


def get(name):
    if name not in REGISTRY:
        raise AdapterError("未知适配器 %r；可用：%s" % (name, ", ".join(names())))
    return REGISTRY[name]()


class AdapterError(Exception):
    """适配器不可用或产出失败。"""


class Adapter(object):
    name = ""
    help = ""

    def available(self, cfg):
        return True, ""

    def version(self, cfg):
        return ""

    def build(self, repo, out_dir, cfg, log):
        """在 out_dir 里写出 scip.json + meta.json；返回 meta dict。"""
        raise NotImplementedError


def write_meta(out_dir, meta):
    with open(os.path.join(out_dir, "meta.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=1)


def read_meta(out_dir):
    path = os.path.join(out_dir, "meta.json")
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def check_scip(path):
    """产出的 SCIP JSON 至少得是一个带 documents 的合法文件。"""
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        raise AdapterError("索引没有产出：%s" % path)
    first = None
    for doc in indexfile.iter_documents(path):
        first = doc
        break
    if first is None:
        raise AdapterError("索引里没有任何 documents：%s" % path)
    return first


# 注册内置适配器（导入即登记）
from . import scip_typescript  # noqa: E402,F401
from . import prebuilt        # noqa: E402,F401
