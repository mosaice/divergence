"""仓库内源码读取（内核，纯 IO 小工具）：读不到返回 None，不抛错。"""
import os


def read_lines(repo, path):
    """读仓库内相对路径的源码行；越界或读不到返回 None。"""
    if not isinstance(path, str) or not path or os.path.isabs(path):
        return None
    try:
        real_repo = os.path.realpath(repo)
        real_full = os.path.realpath(os.path.join(real_repo, path))
        if os.path.commonpath([real_repo, real_full]) != real_repo:
            return None
        with open(real_full, encoding="utf-8", errors="replace") as fh:
            return fh.read().splitlines()
    except (OSError, ValueError):
        return None
