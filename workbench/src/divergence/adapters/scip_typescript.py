"""适配器：scip-typescript（TS / JS，直出二进制 `index.scip`，不再需要外部 `scip` CLI）。

工具：<toolchain>/node/node_modules/.bin/scip-typescript，找不到则退回 PATH。
"""
import os
import subprocess
import time

from ..langs import extensions_for
from . import Adapter, AdapterError, check_scip, node_env, register, run_tool, toolchain_bins, write_meta

_TS_INDEXER = "scip-typescript"
_TS_REL = os.path.join("node", "node_modules", ".bin", "scip-typescript")
_TS_HINT = "<toolchain>/node/node_modules/.bin/scip-typescript"


@register
class ScipTypeScript(Adapter):
    name = "scip-typescript"
    help = "SCIP 索引（TS/JS）：scip-typescript index 直出 index.scip"
    extensions = extensions_for("ts")

    def available(self, cfg):
        _idx, _unused, missing = toolchain_bins(cfg, _TS_INDEXER, _TS_REL, _TS_HINT)
        if missing:
            return False, (
                "缺工具：%s（配 adapter.toolchain 或设 DIVERGENCE_TOOLCHAIN）"
                % ", ".join(missing)
            )
        return True, ""

    def version(self, cfg):
        idx, _unused, _missing = toolchain_bins(cfg, _TS_INDEXER, _TS_REL, _TS_HINT)
        try:
            out = subprocess.run([idx, "--version"], env=node_env(cfg), stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, timeout=30).stdout
            text = out.decode("utf-8", "replace").strip().splitlines()
            return "%s=%s" % (_TS_INDEXER, text[-1].strip() if text else "?")
        except (OSError, subprocess.SubprocessError):
            return "%s=?" % _TS_INDEXER

    def build(self, repo, out_dir, cfg, log):
        idx, _unused, missing = toolchain_bins(cfg, _TS_INDEXER, _TS_REL, _TS_HINT)
        if missing:
            raise AdapterError("缺工具：%s" % ", ".join(missing))
        t0 = time.time()
        scip_file = os.path.join(out_dir, "index.scip")
        cmd = [idx, "index", "--output", scip_file]
        if os.path.exists(os.path.join(repo, "pnpm-workspace.yaml")):
            cmd.append("--pnpm-workspaces")
        run_tool(cmd, repo, node_env(cfg), log, timeout=7200)
        if not os.path.exists(scip_file):
            raise AdapterError("scip-typescript 没有产出 %s" % scip_file)
        check_scip(scip_file)
        meta = {
            "adapter": self.name,
            "adapter_version": self.version(cfg),
            "elapsed_sec": round(time.time() - t0, 1),
        }
        write_meta(out_dir, meta)
        return meta
