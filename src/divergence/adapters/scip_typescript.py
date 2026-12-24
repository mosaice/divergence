"""适配器：scip-typescript（TS / JS）。

工具：<toolchain>/node/node_modules/.bin/scip-typescript 与 <toolchain>/bin/scip；
找不到则退回 PATH。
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
    help = "SCIP 索引（TS/JS）：scip-typescript index → scip print --json；需要工具链目录"
    extensions = extensions_for("ts")

    def available(self, cfg):
        _idx, _scip, missing = toolchain_bins(cfg, _TS_INDEXER, _TS_REL, _TS_HINT)
        if missing:
            return False, ("缺工具：%s（配 adapter.toolchain 或设 DIVERGENCE_TOOLCHAIN）"
                           % ", ".join(missing))
        return True, ""

    def version(self, cfg):
        idx, scip, _missing = toolchain_bins(cfg, _TS_INDEXER, _TS_REL, _TS_HINT)
        parts = []
        for key, cmd in ((_TS_INDEXER, [idx, "--version"]),
                         ("scip", [scip, "--version"])):
            try:
                out = subprocess.run(cmd, env=node_env(cfg), stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, timeout=30).stdout
                text = out.decode("utf-8", "replace").strip().splitlines()
                parts.append("%s=%s" % (key, text[-1].strip() if text else "?"))
            except (OSError, subprocess.SubprocessError):
                parts.append("%s=?" % key)
        return "; ".join(parts)

    def build(self, repo, out_dir, cfg, log):
        idx, scip, missing = toolchain_bins(cfg, _TS_INDEXER, _TS_REL, _TS_HINT)
        if missing:
            raise AdapterError("缺工具：%s" % ", ".join(missing))
        t0 = time.time()
        scip_file = os.path.join(out_dir, "index.scip")
        cmd = [idx, "index", "--output", scip_file]
        if os.path.exists(os.path.join(repo, "pnpm-workspace.yaml")):
            cmd.append("--pnpm-workspaces")
        env = node_env(cfg)
        run_tool(cmd, repo, env, log, timeout=7200)
        if not os.path.exists(scip_file):
            raise AdapterError("scip-typescript 没有产出 %s" % scip_file)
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
