"""索引适配器：把任意语言的仓库变成一个二进制 `index.scip`（Protobuf）。

接口（子类必须实现）：

    name         str
    help         str
    available(cfg)        -> (bool, 原因)      工具在不在
    version(cfg)          -> str               工具版本（写进快照 meta，用于可比性）
    build(repo, out_dir, cfg, log)
                          -> out_dir 里写出 index.scip 和 meta.json

换语言 = 换适配器；候选层、材料包、判断、快照、对比一行都不用动。
"""
import json
import os
import shutil
import subprocess

from .. import indexfile
from ..jsonio import write_json
from ..layout import WORKDIR_NAME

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
    extensions = ()

    def detect(self, repo, kept_files):
        """判断当前仓库口径内是否包含本适配器负责的源码文件。"""
        return bool(self.extensions) and any(
            f.lower().endswith(self.extensions) for f in kept_files
        )

    def available(self, cfg):
        return True, ""

    def version(self, cfg):
        return ""

    def build(self, repo, out_dir, cfg, log):
        """在 out_dir 里写出 index.scip + meta.json；返回 meta dict。"""
        raise NotImplementedError


_PRUNE_DIRS = frozenset({
    ".git", WORKDIR_NAME, "node_modules", "target", "__pycache__",
    ".venv", "venv", "dist", "build", ".tox", ".mypy_cache", ".pytest_cache",
})


def scan_kept_files(repo, kept_fn):
    """遍历仓库（剪枝大目录）并返回符合 `kept_fn` 口径的相对路径列表（POSIX 斜杠，有序）。"""
    out = []
    root = os.path.abspath(os.path.expanduser(repo))
    if not os.path.isdir(root):
        return out
    for cur_dir, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in _PRUNE_DIRS and not d.startswith("."))
        rel_dir = os.path.relpath(cur_dir, root)
        for fname in files:
            rel = fname if rel_dir == "." else os.path.join(rel_dir, fname)
            rel_posix = rel.replace(os.sep, "/")
            if kept_fn(rel_posix):
                out.append(rel_posix)
    out.sort()
    return out


def supported_extensions():
    exts = set()
    for cls in REGISTRY.values():
        for ext in getattr(cls, "extensions", ()):
            exts.add(ext)
    return sorted(exts)


def detect_adapters(repo, cfg):
    """按 `index.include/exclude` 口径内的源码文件自动探测需要启用的全部适配器（有序）。"""
    kept_files = scan_kept_files(repo, cfg.kept)
    found = []
    for name in names():
        adapter = get(name)
        if adapter.detect(repo, kept_files):
            found.append(name)
    return found


def resolve_names(repo, cfg):
    """解析要运行的适配器列表：支持 prebuilt / auto / 单个 / 逗号分隔多适配器。"""
    if cfg.get("adapter.path"):
        return ["prebuilt"]
    raw = (cfg.get("adapter.name") or "auto").strip()
    if raw == "auto":
        found = detect_adapters(repo, cfg)
        if not found:
            raise AdapterError(
                "auto 未在 index.include/exclude 口径内探测到支持的源码文件"
                "（支持扩展名：%s）；请检查 index.include 或显式指定 --adapter / --index"
                % ", ".join(supported_extensions())
            )
        return found
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if not parts:
        raise AdapterError("adapter.name 不能为空；可用：auto, %s" % ", ".join(names()))
    ordered = list(dict.fromkeys(parts))
    for n in ordered:
        get(n)
    return ordered


def index_scip_paths(index_dir):
    """读取 10-index/ 下的一个或多个 `.scip` 路径（委托 L0 indexfile.resolve_scip_paths）。"""
    return indexfile.resolve_scip_paths(index_dir)


def _clear_dir(path, keep=None):
    os.makedirs(path, exist_ok=True)
    keep_real = os.path.realpath(keep) if keep else None
    for name in os.listdir(path):
        full = os.path.join(path, name)
        if keep_real is not None and os.path.realpath(full) == keep_real:
            continue
        if os.path.isdir(full) and not os.path.islink(full):
            shutil.rmtree(full)
        else:
            os.remove(full)


def _prebuilt_source_in_dir(repo, index_dir, cfg):
    raw = cfg.get("adapter.path") or ""
    src = os.path.abspath(os.path.expanduser(raw)) if raw else os.path.abspath(os.path.join(repo, "index.scip"))
    real_dir = os.path.realpath(index_dir)
    real_src = os.path.realpath(src)
    try:
        inside = os.path.commonpath([real_dir, real_src]) == real_dir
    except ValueError:
        inside = False
    return src if inside else None


def build_all(repo, index_dir, adapter_names, cfg, log):
    """构建一个或多个适配器索引；多适配器按规范排序写入 `10-index/<name>/index.scip`。"""
    ordered = sorted(dict.fromkeys(adapter_names))
    if not ordered:
        raise AdapterError("没有指定任何适配器")
    keep = _prebuilt_source_in_dir(repo, index_dir, cfg) if ordered == ["prebuilt"] else None
    _clear_dir(index_dir, keep=keep)
    if len(ordered) == 1:
        return get(ordered[0]).build(repo, index_dir, cfg, log)
    sub_metas = []
    scip_files = []
    total_sec = 0.0
    for name in ordered:
        sub_dir = os.path.join(index_dir, name)
        os.makedirs(sub_dir, exist_ok=True)
        log.info("  - 构建子索引：%s" % name)
        m = get(name).build(repo, sub_dir, cfg, log)
        sub_metas.append(m)
        scip_files.append("%s/index.scip" % name)
        total_sec += float(m.get("elapsed_sec") or 0.0)
    merged_meta = {
        "adapter": "+".join(ordered),
        "adapter_version": "; ".join(
            "%s[%s]" % (m.get("adapter") or "?", m.get("adapter_version") or "?")
            for m in sub_metas
        ),
        "adapters": sub_metas,
        "scip_files": scip_files,
        "elapsed_sec": round(total_sec, 1),
    }
    write_meta(index_dir, merged_meta)
    return merged_meta


def write_meta(out_dir, meta):
    write_json(os.path.join(out_dir, "meta.json"), meta)


def read_meta(out_dir):
    path = os.path.join(out_dir, "meta.json")
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def check_scip(path):
    """产出的二进制 `.scip` 索引至少得是一个带 documents 的合法文件。"""
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        raise AdapterError("索引没有产出：%s" % path)
    first = None
    try:
        for doc in indexfile.iter_documents(path):
            first = doc
            break
    except indexfile.IndexError_ as exc:
        raise AdapterError("索引不合法：%s（%s）" % (path, exc))
    if first is None:
        raise AdapterError("索引里没有任何 documents：%s" % path)
    return first


def find_tool(cfg, name, rel):
    """先查工具链目录里的相对路径，再退回 PATH。"""
    root = cfg.toolchain
    if root:
        path = os.path.join(root, rel)
        if os.path.exists(path):
            return path
    return shutil.which(name) or ""


def toolchain_bins(cfg, indexer, indexer_rel, indexer_hint):
    """查找对应语言索引器可执行文件（不再需要外部 `scip` CLI）：`(indexer_path, "", missing_list)`。"""
    idx = find_tool(cfg, indexer, indexer_rel)
    missing = []
    if not idx:
        missing.append(indexer_hint)
    return idx, "", missing


def node_env(cfg):
    """Node 系工具（scip-typescript / scip-python）的环境：默认加大堆上限。"""
    env = cfg.env()
    node_opts = env.get("NODE_OPTIONS", "")
    if "max-old-space-size" not in node_opts:
        heap = cfg.get("adapter.node_heap_mb") or 8192
        env["NODE_OPTIONS"] = (node_opts + " " if node_opts else "") + \
            "--max-old-space-size=%d" % int(heap)
    return env


def run_tool(cmd, cwd, env, log, timeout, stdout_path=None):
    """跑一条外部工具命令；stdout 可落文件。失败抛 AdapterError（带退出码与末尾输出）。"""
    log.info("+ %s" % " ".join(cmd))
    proc = None
    try:
        if stdout_path:
            with open(stdout_path, "wb") as out:
                proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=out,
                                        stderr=subprocess.PIPE)
                proc.communicate(timeout=timeout)
        else:
            proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT)
            out_bytes, _ = proc.communicate(timeout=timeout)
            for line in out_bytes.decode("utf-8", "replace").splitlines()[-15:]:
                log.info("  " + line[:300])
    except OSError as exc:
        raise AdapterError("调用 %s 失败：%s" % (cmd[0], exc))
    except subprocess.TimeoutExpired:
        if proc is not None:
            proc.kill()
            proc.wait()
        raise AdapterError("%s 超时（%ds）" % (os.path.basename(cmd[0]), timeout))
    if proc.returncode != 0:
        tail = ""
        if stdout_path and os.path.exists(stdout_path):
            with open(stdout_path, "rb") as fh:
                fh.seek(0, os.SEEK_END)
                size = fh.tell()
                fh.seek(max(0, size - 8192))
                lines = fh.read().decode("utf-8", "replace").splitlines()
            tail = lines[-1][:300] if lines else ""
        raise AdapterError("%s 退出码 %d %s"
                           % (os.path.basename(cmd[0]), proc.returncode, tail))


# 注册内置适配器（导入即登记）
from . import (  # noqa: E402
    prebuilt,  # noqa: F401
    scip_python,  # noqa: F401
    scip_rust,  # noqa: F401
    scip_typescript,  # noqa: F401
)
