"""适配器：scip-rust（Rust，直出二进制 `index.scip`，不再需要外部 `scip` CLI）。

需要一个外部工具：
  rust-analyzer（自带 `rust-analyzer scip` 子命令）：`rustup component add rust-analyzer`

支持两种仓库布局：
- 仓库根目录存在 `Cargo.toml`：直接索引根目录产出 `index.scip`；
- 仅子目录存在 `Cargo.toml`（如混合仓里的 `rust/`、`crates/foo/`）：
  自动发现包含口径内 `.rs` 文件的最小 Cargo 根目录，逐个索引并用流式 Protobuf 重写
  `Document.relative_path` 后合并为单个 `out_dir/index.scip`。
"""
import os
import subprocess
import time

from ..indexfile import merge_scip_files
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
                dirs[:] = []
    ordered = sorted(roots, key=lambda p: (len(p), p))
    minimal = []
    for cand in ordered:
        if any(os.path.commonpath([p, cand]) == p for p in minimal):
            continue
        minimal.append(cand)
    return minimal


@register
class ScipRust(Adapter):
    name = "scip-rust"
    help = "SCIP 索引（Rust）：rust-analyzer scip 直出 index.scip；需要 rust-analyzer"
    extensions = extensions_for("rs")

    def detect(self, repo, kept_files):
        if not any(f.lower().endswith(".rs") for f in kept_files):
            return False
        return bool(_discover_cargo_roots(repo, kept_files))

    def available(self, cfg):
        _idx, _unused, missing = toolchain_bins(cfg, _RS_INDEXER, _RS_REL, _RS_HINT)
        if missing:
            return False, (
                "缺工具：%s（安装到 PATH，或放到 <toolchain>/bin/ 下）"
                % "、".join(missing)
            )
        return True, ""

    def version(self, cfg):
        idx, _unused, _missing = toolchain_bins(cfg, _RS_INDEXER, _RS_REL, _RS_HINT)
        try:
            out = subprocess.run([idx, "--version"], env=cfg.env(), stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, timeout=30).stdout
            lines = out.decode("utf-8", "replace").strip().splitlines()
            return "%s=%s" % (_RS_INDEXER, lines[-1].strip() if lines else "?")
        except (OSError, subprocess.SubprocessError):
            return "%s=?" % _RS_INDEXER

    def build(self, repo, out_dir, cfg, log):
        idx, _unused, missing = toolchain_bins(cfg, _RS_INDEXER, _RS_REL, _RS_HINT)
        if missing:
            raise AdapterError("缺工具：%s" % "、".join(missing))
        kept_files = scan_kept_files(repo, cfg.kept)
        roots = _discover_cargo_roots(repo, kept_files)
        if not roots:
            raise AdapterError("找不到 Cargo.toml（根目录或含 .rs 文件的子目录）")
        t0 = time.time()
        real_repo = os.path.realpath(repo)
        abs_out_dir = os.path.abspath(out_dir)
        os.makedirs(abs_out_dir, exist_ok=True)
        env = cfg.env()
        out_scip = os.path.join(abs_out_dir, "index.scip")
        if len(roots) == 1 and roots[0] == real_repo:
            run_tool([idx, "scip", ".", "--output", out_scip], real_repo, env, log, timeout=7200)
            if not os.path.exists(out_scip):
                raise AdapterError("rust-analyzer 没有产出 %s" % out_scip)
        else:
            parts = []
            created = []
            try:
                for i, crate_root in enumerate(roots):
                    rel_prefix = os.path.relpath(crate_root, real_repo).replace(os.sep, "/")
                    if rel_prefix == ".":
                        rel_prefix = ""
                    part_file = os.path.join(abs_out_dir, "part-%d.scip" % i)
                    created.append(part_file)
                    run_tool([idx, "scip", ".", "--output", part_file], crate_root, env, log, timeout=7200)
                    if not os.path.exists(part_file):
                        raise AdapterError(
                            "rust-analyzer 在 %s 没有产出 %s" % (rel_prefix or ".", part_file)
                        )
                    parts.append((part_file, rel_prefix))
                merge_scip_files(parts, out_scip)
            finally:
                for part_file in created:
                    try:
                        os.remove(part_file)
                    except OSError:
                        pass
        check_scip(out_scip)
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
