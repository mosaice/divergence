"""环境自检：缺什么、怎么补。"""
import os
import shutil
import subprocess
import sys

from . import adapters, algorithms, settings as settings_mod
from .layout import Layout
from .params import ParamError
from .profiles import ProfileError
from .store import commit_info

MIN_PY = (3, 9)


def check(repo, cfg):
    """返回 [(name, ok, detail)]；ok 可以是 True / False / None（可选，缺了只提示）。"""
    rows = []

    try:
        st = settings_mod.resolve(cfg)
        rows.append(("config", True, "算法/参数/口径可解析（fingerprint %s）" % st.fingerprint))
    except (ParamError, ProfileError, settings_mod.SettingsError,
            algorithms.AlgorithmError) as exc:
        rows.append(("config", False, str(exc)))

    py = sys.version_info
    rows.append(("python", py >= MIN_PY,
                 "%d.%d.%d（需要 ≥ %d.%d）" % (py[0], py[1], py[2], MIN_PY[0], MIN_PY[1])))

    rows.append(("git", bool(shutil.which("git") or commit_info(repo)),
                 "git 在不在（按提交存档要用）"))

    try:
        import ijson  # noqa: F401
        rows.append(("ijson", True, "已安装（大索引流式读取）"))
    except ImportError:
        rows.append(("ijson", None,
                     "可选：没装也能跑小索引；几 GB 的索引请 pip install 'divergence[fast]'"))

    name = cfg.get("adapter.name") or "scip-typescript"
    if cfg.get("adapter.path"):
        name = "prebuilt"
    try:
        adapter = adapters.get(name)
    except adapters.AdapterError as exc:
        rows.append(("adapter", False, str(exc)))
        return rows
    ok, reason = adapter.available(cfg)
    rows.append(("adapter", ok, "%s：%s" % (name, reason or "就绪")))
    if ok:
        rows.append(("adapter.version", True, adapter.version(cfg) or "(无版本)"))

    rows.append(("repo", True, repo))
    meta = commit_info(repo)
    rows.append(("repo.git", bool(meta),
                 ("HEAD %s %s" % (meta["short"], meta["subject"])) if meta
                 else "不是 git 仓库（或还没有提交）：能扫描，但 --snapshot 不行"))
    return rows


def failed(rows):
    return [r for r in rows if r[1] is False]


def has_warning(rows):
    return [r for r in rows if r[1] is None]
