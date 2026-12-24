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


def _iter_one(path):
    """逐个产出单个 SCIP JSON 的 documents 元素。"""
    if not os.path.exists(path):
        raise IndexError_("索引不存在：%s" % path)
    try:
        import ijson  # pyright: ignore[reportMissingImports]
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


def iter_documents(path):
    """逐个产出单个或多个 SCIP JSON 的 documents 元素。"""
    if isinstance(path, (list, tuple)):
        for item in path:
            yield from _iter_one(item)
        return
    yield from _iter_one(path)


def resolve_scip_paths(index_dir):
    """读取 `10-index/` 下的一个或多个 SCIP JSON 路径（严格校验不逃逸出 `index_dir`）。"""
    meta_path = os.path.join(index_dir, "meta.json")
    meta = {}
    if os.path.exists(meta_path):
        try:
            with open(meta_path, encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                meta = loaded
        except (OSError, ValueError):
            meta = {}
    scip_files = meta.get("scip_files")
    if isinstance(scip_files, list) and scip_files:
        real_root = os.path.realpath(index_dir)
        out = []
        for rel in scip_files:
            if not isinstance(rel, str) or not rel or os.path.isabs(rel):
                return []
            full = os.path.join(index_dir, rel)
            real_full = os.path.realpath(full)
            if os.path.commonpath([real_root, real_full]) != real_root or not os.path.exists(full):
                return []
            out.append(full)
        return out
    single = os.path.join(index_dir, "scip.json")
    return [single] if os.path.exists(single) else []
