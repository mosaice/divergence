"""算法看到的输入：索引文档流 + 源码口径 + 只读源码行（纯数据访问，无配置文件写）。"""
from collections import OrderedDict

from . import indexfile
from .files import read_lines

_CACHE_MAX = 256


def _get_cached_lines(cache, repo, path):
    if path in cache:
        cache.move_to_end(path)
        return cache[path]
    if len(cache) >= _CACHE_MAX:
        cache.popitem(last=False)
    lines = read_lines(repo, path) if repo else None
    cache[path] = lines
    return lines


class Dataset(object):
    """一个可重复迭代的 SCIP 文档源。

    `documents()` 每次调用返回新的迭代器（算法可以读多趟）；
    `kept(path)` 表示该相对路径是否算「手写源码」（口径已由调用方从配置解析）；
    `lines(path)` 只读源码行（读不到返回 None；带缓存）；算法不直接碰文件系统。
    """

    __slots__ = ("scip_json", "_kept", "repo", "_cache")

    def __init__(self, scip_json, kept, repo=None):
        self.scip_json = scip_json
        self._kept = kept
        self.repo = repo
        self._cache = OrderedDict()

    def documents(self):
        return indexfile.iter_documents(self.scip_json)

    def kept(self, path):
        return bool(self._kept(path))

    def lines(self, path):
        return _get_cached_lines(self._cache, self.repo, path)


class ListDataset(object):
    """内存里的文档列表 + 可选源码映射（bench/测试用）。"""

    __slots__ = ("_docs", "_kept", "repo", "_sources", "_cache")

    def __init__(self, docs, kept, repo=None, sources=None):
        self._docs = list(docs)
        self._kept = kept
        self.repo = repo
        self._sources = dict(sources or {})
        self._cache = OrderedDict()

    def documents(self):
        return iter(self._docs)

    def kept(self, path):
        return bool(self._kept(path))

    def lines(self, path):
        if path in self._sources:
            return self._sources[path]
        return _get_cached_lines(self._cache, self.repo, path)
