"""离线自包含 demo：把 examples/shop 拷进临时 git 仓库跑完整流水线。

不依赖 Node / SCIP / 网络 / 模型端点：
  prebuilt SCIP 索引 → scan（候选算法 + merge + 材料包）→ canned judge
  （固定回复，仍过同一套 judge.validate 校验）→ 状态/汇总 → 快照 → 报告。
默认跑完清理临时目录；`--keep DIR` 保留（可进去继续 `dv report` / `dv config show`）。
"""
import os
import shutil
import subprocess
import tempfile

from . import config as config_mod
from . import layout as layout_mod
from . import pipeline, render, settings as settings_mod, store
from .layout import WORKDIR_NAME
from .jsonio import load_json, write_json
from .judge import validate as validate_judge
from .log import Logger
from .protocol import VERSIONS


class DemoError(Exception):
    pass


def examples_dir():
    """定位 examples/shop：环境变量 → 源码仓库根 → 当前目录。"""
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.environ.get("DIVERGENCE_EXAMPLES") or "",
        os.path.normpath(os.path.join(here, "..", "..", "..", "examples", "shop")),
        os.path.join(os.getcwd(), "examples", "shop"),
    ]
    for cand in candidates:
        if cand and os.path.isdir(cand):
            return os.path.abspath(cand)
    raise DemoError("找不到 examples/shop：请在仓库根目录运行，或用 DIVERGENCE_EXAMPLES 指向它")


def _git(repo, *args):
    proc = subprocess.run(["git", "-C", repo] + list(args), stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, universal_newlines=True)
    if proc.returncode != 0:
        raise DemoError("git %s 失败：%s" % (" ".join(args), proc.stderr.strip()))
    return proc.stdout


def run(workdir=None, log=None):
    """跑一次演示；返回 {dir, kept, scan, candidates, forks, snapshot, report}。"""
    src = examples_dir()
    keep = workdir is not None
    work = os.path.abspath(workdir) if keep else tempfile.mkdtemp(prefix="dv_demo_")
    if keep:
        if os.path.exists(work) and os.listdir(work):
            raise DemoError("--keep 目录必须不存在或为空：%s" % work)
        os.makedirs(work, exist_ok=True)
    try:
        shutil.copytree(os.path.join(src, "src"), os.path.join(work, "src"))
        shutil.copyfile(os.path.join(src, "scip.json"), os.path.join(work, "scip.json"))
        with open(os.path.join(work, ".gitignore"), "w", encoding="utf-8") as fh:
            fh.write(WORKDIR_NAME + "/\n")
        _git(work, "init", "-q")
        _git(work, "config", "user.email", "demo@example.invalid")
        _git(work, "config", "user.name", "dv demo")
        _git(work, "add", "-A")
        _git(work, "commit", "-qm", "demo: shop example")

        cfg = config_mod.Config()
        layout = layout_mod.Layout(work)
        log = log or Logger(quiet=True)
        scan = pipeline.run_scan(work, cfg, layout, log,
                                 index=os.path.join(work, "scip.json"))
        cands = store.read_candidates(layout)
        if not cands:
            raise DemoError("demo 索引没有产出候选（examples/shop/scip.json 或算法被改坏了？）")
        canned = load_json(os.path.join(src, "judge", "canned.json"))
        if not isinstance(canned, dict):
            raise DemoError("examples/shop/judge/canned.json 不是合法 JSON 对象")
        hashes = store.read_bundles_hashes(layout)
        st = settings_mod.resolve(cfg)
        for cand in cands:
            key = cand["key"]
            doc = dict(canned)
            doc.update({"key": key, "cid": cand["cid"],
                        "bundle_sha": hashes.get(key, ""),
                        "model": "canned", "versions": {"judge": VERSIONS["judge"]}})
            validate_judge(doc, cand["members"], context=st.bundle_params["context"])
            write_json(layout.verdict_path(key), doc)
        forks = store.collect(layout)
        entry, meta, forks = store.save_snapshot(layout, work, cfg)
        report = render.snapshot_text(meta, forks)
        return {
            "dir": work if keep else None,
            "kept": keep,
            "scan": {"candidates": scan["candidates"], "bundles": scan["bundles"],
                     "fingerprint": scan["fingerprint"]},
            "candidates": len(cands),
            "forks": forks,
            "snapshot": entry,
            "report": report,
        }
    finally:
        if not keep:
            shutil.rmtree(work, ignore_errors=True)
