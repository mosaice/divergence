"""环境自检：缺什么、怎么补。"""
import shutil
import sys

from . import adapters, algorithms
from . import settings as settings_mod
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

    rows.append(("git", bool(shutil.which("git")),
                 "git 在不在（按提交存档要用）"))

    try:
        import ijson  # pyright: ignore[reportMissingImports]  # noqa: F401
        rows.append(("ijson", True, "已安装（大索引流式读取）"))
    except ImportError:
        rows.append(("ijson", None,
                     "可选：没装也能跑小索引；几 GB 的索引请 pip install 'divergence[fast]'"))

    try:
        from .algorithms import ast_engine
        backends = ast_engine.active_backends()
        if any(v == "tree-sitter" for v in backends.values()):
            detail = "已启用：%s" % ", ".join("%s=%s" % (k, v) for k, v in sorted(backends.items()))
            rows.append(("tree-sitter", True, detail))
        else:
            rows.append(("tree-sitter", None,
                         "可选：没装时 Python 自动回退标准库 ast；"
                         "跨语言统一 AST 请 pip install 'divergence[ast]'（Python ≥ 3.10）"))
    except Exception as exc:
        rows.append(("tree-sitter", None, "可选：探测失败（%s）" % exc))

    configured = (cfg.get("adapter.name") or "auto").strip()
    if cfg.get("adapter.path"):
        configured = "prebuilt"
    try:
        adapter_names = adapters.resolve_names(repo, cfg)
    except adapters.AdapterError as exc:
        if configured == "auto" and "未在" in str(exc):
            rows.append(("adapter", None, str(exc)))
        else:
            rows.append(("adapter", False, str(exc)))
        return rows
    all_ok = True
    details = []
    versions = []
    for name in adapter_names:
        adapter = adapters.get(name)
        ok, reason = adapter.available(cfg)
        if not ok:
            all_ok = False
        details.append("%s：%s" % (name, reason or "就绪"))
        if ok:
            versions.append("%s[%s]" % (name, adapter.version(cfg) or "无版本"))
    rows.append(("adapter", all_ok, "；".join(details)))
    if versions:
        rows.append(("adapter.version", True, "; ".join(versions)))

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
