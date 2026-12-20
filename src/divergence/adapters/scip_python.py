"""适配器：scip-python（Python）。

需要两个外部工具：
  scip-python（索引器）：`pnpm add -g @sourcegraph/scip-python`
  scip（导出 JSON）：GitHub release 的 `scip` 二进制（如 scip-darwin-arm64）

查找顺序：先看工具链目录 `<toolchain>/node/node_modules/.bin/scip-python` 与
`<toolchain>/bin/scip`，找不到则退回 PATH（pnpm 全局安装默认就在 PATH 上）。
"""
import os
import shutil
import subprocess
import time

from . import Adapter, AdapterError, check_scip, register, run_tool, write_meta


def _find(cfg, name, rel):
    root = cfg.toolchain
    if root:
        path = os.path.join(root, rel)
        if os.path.exists(path):
            return path
    return shutil.which(name) or ""


class _Tool(object):
    def __init__(self, cfg):
        self.cfg = cfg
        self.scip_python = _find(cfg, "scip-python",
                                 os.path.join("node", "node_modules", ".bin",
                                              "scip-python"))
        self.scip = _find(cfg, "scip", os.path.join("bin", "scip"))

    def missing(self):
        out = []
        if not self.scip_python:
            out.append("scip-python（pnpm add -g @sourcegraph/scip-python）")
        if not self.scip:
            out.append("scip（GitHub release 的 scip 二进制）")
        return out

    def env(self):
        env = self.cfg.env()
        node_opts = env.get("NODE_OPTIONS", "")
        if "max-old-space-size" not in node_opts:
            heap = self.cfg.get("adapter.node_heap_mb") or 8192
            env["NODE_OPTIONS"] = (node_opts + " " if node_opts else "") + \
                "--max-old-space-size=%d" % int(heap)
        return env


@register
class ScipPython(Adapter):
    name = "scip-python"
    help = "SCIP 索引（Python）：scip-python index → scip print --json；需要 scip-python 与 scip"

    def available(self, cfg):
        missing = _Tool(cfg).missing()
        if missing:
            return False, ("缺工具：%s（装到 PATH，或配 adapter.toolchain："
                           "<tc>/node/node_modules/.bin/scip-python 与 <tc>/bin/scip）"
                           % "、".join(missing))
        return True, ""

    def version(self, cfg):
        tool = _Tool(cfg)
        parts = []
        for key, cmd in (("scip-python", [tool.scip_python, "--version"]),
                         ("scip", [tool.scip, "--version"])):
            try:
                out = subprocess.run(cmd, env=tool.env(), stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, timeout=30).stdout
                lines = out.decode("utf-8", "replace").strip().splitlines()
                parts.append("%s=%s" % (key, lines[-1].strip() if lines else "?"))
            except (OSError, subprocess.SubprocessError):
                parts.append("%s=?" % key)
        return "; ".join(parts)

    def build(self, repo, out_dir, cfg, log):
        tool = _Tool(cfg)
        missing = tool.missing()
        if missing:
            raise AdapterError("缺工具：%s" % "、".join(missing))
        t0 = time.time()
        scip_file = os.path.join(out_dir, "index.scip")
        cmd = [tool.scip_python, "index", "--output", scip_file,
               "--project-name", os.path.basename(os.path.abspath(repo))]
        run_tool(cmd, repo, tool.env(), log, timeout=7200)
        if not os.path.exists(scip_file):
            raise AdapterError("scip-python 没有产出 %s" % scip_file)
        scip_json = os.path.join(out_dir, "scip.json")
        run_tool([tool.scip, "print", "--json", scip_file], repo, tool.env(), log,
                 timeout=3600, stdout_path=scip_json)
        check_scip(scip_json)
        meta = {
            "adapter": self.name,
            "adapter_version": self.version(cfg),
            "elapsed_sec": round(time.time() - t0, 1),
        }
        write_meta(out_dir, meta)
        return meta
