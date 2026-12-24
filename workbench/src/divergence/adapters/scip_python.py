"""适配器：scip-python（Python，直出二进制 `index.scip`，不再需要外部 `scip` CLI）。

需要一个外部工具：
  scip-python（索引器）：`pnpm add -g @sourcegraph/scip-python`

查找顺序：先看工具链目录 `<toolchain>/node/node_modules/.bin/scip-python`，找不到则退回 PATH。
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
    help = "SCIP 索引（Python）：scip-python index 直出 index.scip；需要 scip-python"
    extensions = extensions_for("py")

    def available(self, cfg):
        _idx, _unused, missing = toolchain_bins(cfg, _PY_INDEXER, _PY_REL, _PY_HINT)
        if missing:
            return False, (
                "缺工具：%s（装到 PATH，或配 adapter.toolchain："
                "<tc>/node/node_modules/.bin/scip-python）"
                % "、".join(missing)
            )
        return True, ""

    def version(self, cfg):
        idx, _unused, _missing = toolchain_bins(cfg, _PY_INDEXER, _PY_REL, _PY_HINT)
        try:
            out = subprocess.run([idx, "--version"], env=node_env(cfg), stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, timeout=30).stdout
            lines = out.decode("utf-8", "replace").strip().splitlines()
            return "%s=%s" % (_PY_INDEXER, lines[-1].strip() if lines else "?")
        except (OSError, subprocess.SubprocessError):
            return "%s=?" % _PY_INDEXER

    def build(self, repo, out_dir, cfg, log):
        idx, _unused, missing = toolchain_bins(cfg, _PY_INDEXER, _PY_REL, _PY_HINT)
        if missing:
            raise AdapterError("缺工具：%s" % "、".join(missing))
        t0 = time.time()
        scip_file = os.path.join(out_dir, "index.scip")
        project_name = os.path.basename(os.path.abspath(repo)) or "project"
        cmd = [idx, "index", "--output", scip_file, "--project-name=" + project_name, "--project-version=0.0.0"]
        run_tool(cmd, repo, node_env(cfg), log, timeout=7200)
        if not os.path.exists(scip_file):
            raise AdapterError("scip-python 没有产出 %s" % scip_file)
        check_scip(scip_file)
        meta = {
            "adapter": self.name,
            "adapter_version": self.version(cfg),
            "elapsed_sec": round(time.time() - t0, 1),
        }
        write_meta(out_dir, meta)
        return meta
