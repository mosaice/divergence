"""适配器：scip-python（Python）。

需要两个外部工具：
  scip-python（索引器）：`pnpm add -g @sourcegraph/scip-python`
  scip（导出 JSON）：GitHub release 的 `scip` 二进制（如 scip-darwin-arm64）

查找顺序：先看工具链目录 `<toolchain>/node/node_modules/.bin/scip-python` 与
`<toolchain>/bin/scip`，找不到则退回 PATH（pnpm 全局安装默认就在 PATH 上）。
"""
import os
import subprocess
import time

from ..langs import extensions_for
from . import Adapter, AdapterError, check_scip, node_env, register, run_tool, toolchain_bins, write_meta

_PY_INDEXER = "scip-python"
_PY_REL = os.path.join("node", "node_modules", ".bin", "scip-python")
_PY_HINT = "scip-python（pnpm add -g @sourcegraph/scip-python）"


@register
class ScipPython(Adapter):
    name = "scip-python"
    help = "SCIP 索引（Python）：scip-python index → scip print --json；需要 scip-python 与 scip"
    extensions = extensions_for("py")

    def available(self, cfg):
        _idx, _scip, missing = toolchain_bins(cfg, _PY_INDEXER, _PY_REL, _PY_HINT)
        if missing:
            return False, ("缺工具：%s（装到 PATH，或配 adapter.toolchain："
                           "<tc>/node/node_modules/.bin/scip-python 与 <tc>/bin/scip）"
                           % "、".join(missing))
        return True, ""

    def version(self, cfg):
        idx, scip, _missing = toolchain_bins(cfg, _PY_INDEXER, _PY_REL, _PY_HINT)
        parts = []
        for key, cmd in ((_PY_INDEXER, [idx, "--version"]),
                         ("scip", [scip, "--version"])):
            try:
                out = subprocess.run(cmd, env=node_env(cfg), stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, timeout=30).stdout
                lines = out.decode("utf-8", "replace").strip().splitlines()
                parts.append("%s=%s" % (key, lines[-1].strip() if lines else "?"))
            except (OSError, subprocess.SubprocessError):
                parts.append("%s=?" % key)
        return "; ".join(parts)

    def build(self, repo, out_dir, cfg, log):
        idx, scip, missing = toolchain_bins(cfg, _PY_INDEXER, _PY_REL, _PY_HINT)
        if missing:
            raise AdapterError("缺工具：%s" % "、".join(missing))
        t0 = time.time()
        scip_file = os.path.join(out_dir, "index.scip")
        project_name = os.path.basename(os.path.abspath(repo)) or "project"
        cmd = [idx, "index", "--output", scip_file,
               "--project-name=" + project_name]
        env = node_env(cfg)
        run_tool(cmd, repo, env, log, timeout=7200)
        if not os.path.exists(scip_file):
            raise AdapterError("scip-python 没有产出 %s" % scip_file)
        scip_json = os.path.join(out_dir, "scip.json")
        run_tool([scip, "print", "--json", scip_file], repo, env, log,
                 timeout=3600, stdout_path=scip_json)
        check_scip(scip_json)
        meta = {
            "adapter": self.name,
            "adapter_version": self.version(cfg),
            "elapsed_sec": round(time.time() - t0, 1),
        }
        write_meta(out_dir, meta)
        return meta
