"""适配器：scip-typescript（TS / JS）。

需要工具链目录里有：

    <toolchain>/node/node_modules/.bin/scip-typescript
    <toolchain>/bin/scip
"""
import os
import subprocess
import time

from . import Adapter, AdapterError, register, write_meta

# 大仓库建索引在 Node 里跑，默认堆容易 OOM；子进程继承这个值。
DEFAULT_NODE_HEAP = "8192"


def _which(cfg, rel):
    root = cfg.toolchain
    if not root:
        return ""
    path = os.path.join(root, rel)
    return path if os.path.exists(path) else ""


class _Tool(object):
    """找到并调用工具链里的可执行文件。"""

    def __init__(self, cfg):
        self.cfg = cfg
        self.scip_ts = _which(cfg, os.path.join("node", "node_modules", ".bin", "scip-typescript"))
        self.scip = _which(cfg, os.path.join("bin", "scip"))

    def missing(self):
        out = []
        if not self.scip_ts:
            out.append("<toolchain>/node/node_modules/.bin/scip-typescript")
        if not self.scip:
            out.append("<toolchain>/bin/scip")
        return out

    def run_cmd(self, cmd, cwd, log, timeout, stdout_path=None):
        env = self.cfg.env()
        node_opts = env.get("NODE_OPTIONS", "")
        if "max-old-space-size" not in node_opts:
            env["NODE_OPTIONS"] = (node_opts + " " if node_opts else "") + \
                "--max-old-space-size=%s" % DEFAULT_NODE_HEAP
        log.info("+ %s" % " ".join(cmd))
        if stdout_path:
            with open(stdout_path, "wb") as out:
                proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=out,
                                        stderr=subprocess.PIPE)
                _, _err = proc.communicate(timeout=timeout)
        else:
            proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT)
            out_bytes, _ = proc.communicate(timeout=timeout)
            for line in out_bytes.decode("utf-8", "replace").splitlines()[-15:]:
                log.info("  " + line[:300])
        if proc.returncode != 0:
            tail = ""
            if stdout_path and os.path.exists(stdout_path):
                with open(stdout_path, "rb") as fh:
                    lines = fh.read().decode("utf-8", "replace").splitlines()
                tail = (lines[-1][:300] if lines else "")
            raise AdapterError("%s 退出码 %d %s" % (os.path.basename(cmd[0]),
                                                     proc.returncode, tail))


@register
class ScipTypeScript(Adapter):
    name = "scip-typescript"
    help = "SCIP 索引（TS/JS）：scip-typescript index → scip print --json；需要工具链目录"

    def available(self, cfg):
        missing = _Tool(cfg).missing()
        if missing:
            return False, "缺工具：%s（配 adapter.toolchain 或设 DIVERGENCE_TOOLCHAIN）" \
                % ", ".join(missing)
        return True, ""

    def version(self, cfg):
        tool = _Tool(cfg)
        parts = []
        for key, cmd in (("scip-typescript", [tool.scip_ts, "--version"]),
                         ("scip", [tool.scip, "--version"])):
            try:
                out = subprocess.run(cmd, env=cfg.env(), stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, timeout=30).stdout
                text = out.decode("utf-8", "replace").strip().splitlines()
                parts.append("%s=%s" % (key, text[-1].strip() if text else "?"))
            except (OSError, subprocess.SubprocessError):
                parts.append("%s=?" % key)
        return "; ".join(parts)

    def build(self, repo, out_dir, cfg, log):
        tool = _Tool(cfg)
        missing = tool.missing()
        if missing:
            raise AdapterError("缺工具：%s" % ", ".join(missing))
        t0 = time.time()
        scip_file = os.path.join(out_dir, "index.scip")
        cmd = [tool.scip_ts, "index", "--output", scip_file]
        if os.path.exists(os.path.join(repo, "pnpm-workspace.yaml")):
            cmd.append("--pnpm-workspaces")
        tool.run_cmd(cmd, repo, log, timeout=7200)
        if not os.path.exists(scip_file):
            raise AdapterError("scip-typescript 没有产出 %s" % scip_file)
        scip_json = os.path.join(out_dir, "scip.json")
        tool.run_cmd([tool.scip, "print", "--json", scip_file], repo, log,
                     timeout=3600, stdout_path=scip_json)
        meta = {
            "adapter": self.name,
            "adapter_version": self.version(cfg),
            "elapsed_sec": round(time.time() - t0, 1),
        }
        write_meta(out_dir, meta)
        return meta
