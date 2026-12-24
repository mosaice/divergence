"""适配器：scip-rust（Rust）。

需要两个外部工具：
  rust-analyzer（自带 `rust-analyzer scip` 子命令）：`rustup component add rust-analyzer`
  scip（导出 JSON）：GitHub release 的 `scip` 二进制（放 `<toolchain>/bin/scip` 或 PATH）

支持两种仓库布局：
- 仓库根目录存在 `Cargo.toml`：直接索引根目录；
- 仅子目录存在 `Cargo.toml`（如混合仓里的 `rust/`、`crates/foo/`）：
  自动发现包含口径内 `.rs` 文件的最小 Cargo 根目录，逐个索引并将 `relative_path`
  归一化为相对于仓库根的路径后合并导出。
"""
import json
import os
import subprocess
import time

from ..jsonio import write_json
from ..langs import extensions_for
from . import (
    _PRUNE_DIRS,
    Adapter,
    AdapterError,
    check_scip,
    register,
    run_tool,
    scan_kept_files,
    toolchain_bins,
    write_meta,
)

_RS_INDEXER = "rust-analyzer"
_RS_REL = os.path.join("bin", "rust-analyzer")
_RS_HINT = "rust-analyzer（rustup component add rust-analyzer）"


def _find_cargo_root(repo, rel_file):
    """从 kept `.rs` 文件向上找最近的 `Cargo.toml` 目录（停在 repo 根）。"""
    real_repo = os.path.realpath(repo)
    cur = os.path.dirname(os.path.join(real_repo, rel_file))
    while True:
        if os.path.commonpath([real_repo, cur]) != real_repo:
            return None
        if os.path.isfile(os.path.join(cur, "Cargo.toml")):
            return cur
        if cur == real_repo:
            return None
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent


def _discover_cargo_roots(repo, kept_files=None):
    """返回需要运行 `rust-analyzer scip` 的最小 Cargo 根目录列表（按相对路径排序）。"""
    real_repo = os.path.realpath(repo)
    if os.path.isfile(os.path.join(real_repo, "Cargo.toml")):
        return [real_repo]
    roots = set()
    if kept_files:
        for rel in kept_files:
            if rel.lower().endswith(".rs"):
                found = _find_cargo_root(real_repo, rel)
                if found:
                    roots.add(found)
    if not roots and os.path.isdir(real_repo):
        for cur_dir, dirs, files in os.walk(real_repo):
            dirs[:] = sorted(d for d in dirs if d not in _PRUNE_DIRS and not d.startswith("."))
            if "Cargo.toml" in files:
                roots.add(os.path.realpath(cur_dir))
                dirs[:] = []  # 不再钻进嵌套 crate，优先用最外层 workspace/crate 根
    # 去掉被外层 Cargo 根包含的嵌套子目录
    ordered = sorted(roots, key=lambda p: (len(p), p))
    minimal = []
    for cand in ordered:
        if any(os.path.commonpath([p, cand]) == p for p in minimal):
            continue
        minimal.append(cand)
    return minimal


def _prefix_documents(scip_json_path, rel_prefix):
    """把子目录 crate 产出的 `relative_path` 统一补上仓库相对前缀。"""
    with open(scip_json_path, encoding="utf-8") as fh:
        data = json.load(fh)
    docs = data.get("documents") or []
    prefix = rel_prefix.strip("/").replace(os.sep, "/")
    if prefix:
        for doc in docs:
            rp = (doc.get("relative_path") or "").replace("\\", "/").lstrip("/")
            if rp and not rp.startswith(prefix + "/"):
                doc["relative_path"] = prefix + "/" + rp
    return docs


@register
class ScipRust(Adapter):
    name = "scip-rust"
    help = "SCIP 索引（Rust）：rust-analyzer scip → scip print --json；需要 rust-analyzer 与 scip"
    extensions = extensions_for("rs")

    def detect(self, repo, kept_files):
        if not any(f.lower().endswith(".rs") for f in kept_files):
            return False
        return bool(_discover_cargo_roots(repo, kept_files))

    def available(self, cfg):
        _idx, _scip, missing = toolchain_bins(cfg, _RS_INDEXER, _RS_REL, _RS_HINT)
        if missing:
            return False, (
                "缺工具：%s（安装到 PATH，或放到 <toolchain>/bin/ 下）"
                % "、".join(missing)
            )
        return True, ""

    def version(self, cfg):
        idx, scip, _missing = toolchain_bins(cfg, _RS_INDEXER, _RS_REL, _RS_HINT)
        parts = []
        for key, cmd in ((_RS_INDEXER, [idx, "--version"]),
                         ("scip", [scip, "--version"])):
            try:
                out = subprocess.run(cmd, env=cfg.env(), stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, timeout=30).stdout
                lines = out.decode("utf-8", "replace").strip().splitlines()
                parts.append("%s=%s" % (key, lines[-1].strip() if lines else "?"))
            except (OSError, subprocess.SubprocessError):
                parts.append("%s=?" % key)
        return "; ".join(parts)

    def build(self, repo, out_dir, cfg, log):
        idx, scip, missing = toolchain_bins(cfg, _RS_INDEXER, _RS_REL, _RS_HINT)
        if missing:
            raise AdapterError("缺工具：%s" % "、".join(missing))
        kept_files = scan_kept_files(repo, cfg.kept)
        roots = _discover_cargo_roots(repo, kept_files)
        if not roots:
            raise AdapterError("找不到 Cargo.toml（根目录或含 .rs 文件的子目录）")
        t0 = time.time()
        real_repo = os.path.realpath(repo)
        env = cfg.env()
        scip_json = os.path.join(out_dir, "scip.json")
        if len(roots) == 1 and roots[0] == real_repo:
            scip_file = os.path.join(out_dir, "index.scip")
            run_tool([idx, "scip", ".", "--output", scip_file], repo, env, log, timeout=7200)
            if not os.path.exists(scip_file):
                raise AdapterError("rust-analyzer 没有产出 %s" % scip_file)
            run_tool([scip, "print", "--json", scip_file], repo, env, log,
                     timeout=3600, stdout_path=scip_json)
        else:
            merged_docs = []
            for i, crate_root in enumerate(roots):
                rel_prefix = os.path.relpath(crate_root, real_repo).replace(os.sep, "/")
                if rel_prefix == ".":
                    rel_prefix = ""
                scip_file = os.path.join(out_dir, "index-%d.scip" % i)
                part_json = os.path.join(out_dir, "scip-%d.json" % i)
                run_tool([idx, "scip", ".", "--output", scip_file], crate_root, env, log, timeout=7200)
                if not os.path.exists(scip_file):
                    raise AdapterError("rust-analyzer 在 %s 没有产出 %s" % (rel_prefix or ".", scip_file))
                run_tool([scip, "print", "--json", scip_file], crate_root, env, log,
                         timeout=3600, stdout_path=part_json)
                merged_docs.extend(_prefix_documents(part_json, rel_prefix))
            write_json(scip_json, {"documents": merged_docs})
        check_scip(scip_json)
        meta = {
            "adapter": self.name,
            "adapter_version": self.version(cfg),
            "crate_roots": [
                ("." if r == real_repo else os.path.relpath(r, real_repo).replace(os.sep, "/"))
                for r in roots
            ],
            "elapsed_sec": round(time.time() - t0, 1),
        }
        write_meta(out_dir, meta)
        return meta
