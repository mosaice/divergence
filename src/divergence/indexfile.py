"""读索引：SCIP JSON。

SCIP 是跨语言标准（scip-typescript / scip-java / scip-python / scip-clang … 都产出
同一个 schema），所以候选层只需要写一份，换语言只换产出它的适配器。

大索引（几 GB）用 ijson 流式读；没装 ijson 时退回整份加载，并拒绝过大的文件。
"""
import json
import os

# 没有 ijson 时允许整份加载的上限。超过就要求装 ijson（pip install 'divergence[fast]'）。
LARGE_INDEX = 256 * 1024 * 1024


class IndexError_(Exception):
    """索引读不了。"""


def iter_documents(path):
    """逐个产出 SCIP 的 documents 元素。"""
    if not os.path.exists(path):
        raise IndexError_("索引不存在：%s" % path)
    try:
        import ijson
    except ImportError:
        ijson = None
    if ijson is not None:
        with open(path, "rb") as fh:
            for doc in ijson.items(fh, "documents.item", use_float=True):
                yield doc
        return

    size = os.path.getsize(path)
    if size > LARGE_INDEX:
        raise IndexError_(
            "索引 %.1f MB 超过整份加载上限，请先安装 ijson：pip install 'divergence[fast]'"
            % (size / 1024.0 / 1024.0))
    with open(path, encoding="utf-8") as fh:
        try:
            doc = json.load(fh)
        except ValueError as exc:
            raise IndexError_("索引不是合法 JSON：%s（%s）" % (path, exc))
    for d in doc.get("documents") or []:
        yield d


def meta(path):
    """索引的 meta 信息（SCIP 里的 metadata 字段），没有就返回 {}。"""
    try:
        import ijson
    except ImportError:
        ijson = None
    if ijson is None:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
        return doc.get("metadata") or {}
    with open(path, "rb") as fh:
        for m in ijson.items(fh, "metadata"):
            return m or {}
    return {}
