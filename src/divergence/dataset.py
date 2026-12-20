"""算法看到的输入：索引文档流 + 源码口径（纯数据访问，无配置/无文件写）。"""
from . import indexfile


class Dataset(object):
    """一个可重复迭代的 SCIP 文档源。

    `documents()` 每次调用返回新的迭代器（算法可以读多趟）；
    `kept(path)` 表示该相对路径是否算「手写源码」（口径已由调用方从配置解析）。
    """

    __slots__ = ("scip_json", "_kept")

    def __init__(self, scip_json, kept):
        self.scip_json = scip_json
        self._kept = kept

    def documents(self):
        return indexfile.iter_documents(self.scip_json)

    def kept(self, path):
        return bool(self._kept(path))


class ListDataset(object):
    """内存里的文档列表（bench/测试用）。"""

    __slots__ = ("_docs", "_kept")

    def __init__(self, docs, kept):
        self._docs = list(docs)
        self._kept = kept

    def documents(self):
        return iter(self._docs)

    def kept(self, path):
        return bool(self._kept(path))
