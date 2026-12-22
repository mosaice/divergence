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
import shutil
import subprocess

from .. import indexfile
from ..jsonio import write_json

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
    write_json(os.path.join(out_dir, "meta.json"), meta)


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


def find_tool(cfg, name, rel):
    """先查工具链目录里的相对路径，再退回 PATH。"""
    root = cfg.toolchain
    if root:
        path = os.path.join(root, rel)
        if os.path.exists(path):
            return path
    return shutil.which(name) or ""


def toolchain_bins(cfg, indexer, indexer_rel, indexer_hint):
    """索引器 + scip 两个可执行文件：(indexer_path, scip_path, missing_list)。"""
    idx = find_tool(cfg, indexer, indexer_rel)
    scip = find_tool(cfg, "scip", os.path.join("bin", "scip"))
    missing = []
    if not idx:
        missing.append(indexer_hint)
    if not scip:
        missing.append("scip（GitHub release 的 scip 二进制；放 <toolchain>/bin/scip 或 PATH）")
    return idx, scip, missing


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
from . import scip_typescript  # noqa: E402,F401
from . import scip_python      # noqa: E402,F401
from . import prebuilt         # noqa: E402,F401
