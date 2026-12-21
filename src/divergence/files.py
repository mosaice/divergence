"""仓库内源码读取（内核，纯 IO 小工具）：读不到返回 None，不抛错。"""
import os


def read_lines(repo, path):
    """读仓库内相对路径的源码行；读不到返回 None。"""
    try:
        with open(os.path.join(repo, path), encoding="utf-8", errors="replace") as fh:
            return fh.read().splitlines()
    except OSError:
        return None
