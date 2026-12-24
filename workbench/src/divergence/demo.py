"""离线自包含 demo：把 examples/shop 拷进临时 git 仓库跑完整流水线。

不依赖 Node / SCIP / 网络 / 模型端点：
  prebuilt SCIP 索引 → scan（候选算法 + merge + 材料包）→ canned judge
  （固定回复，仍过同一套 judge.validate 校验）→ 状态/汇总 → 快照 → 报告。
默认跑完清理临时目录；`--keep DIR` 保留（可进去继续 `dv report` / `dv config show`）。
"""
import os
import shutil
import tempfile

from . import config as config_mod
from . import layout as layout_mod
from . import pipeline, render, store
from . import settings as settings_mod
from .jsonio import load_json, write_json
from .judge import provider as judge_provider
from .judge import validate as validate_judge
from .layout import WORKDIR_NAME
from .log import Logger
from .protocol import VERSIONS


class DemoError(Exception):
    pass


def _example_dir(env_name, subdir):
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.environ.get(env_name) or "",
        os.path.normpath(os.path.join(here, "..", "..", "..", "examples", subdir)),
        os.path.join(os.getcwd(), "examples", subdir),
    ]
    for cand in candidates:
        if cand and os.path.isdir(cand):
            return os.path.abspath(cand)
    raise DemoError("找不到 examples/%s：请在仓库根目录运行，或用 %s 指向它"
                    % (subdir, env_name))


def examples_dir():
    """定位 examples/shop：环境变量 → 源码仓库根 → 当前目录。"""
    return _example_dir("DIVERGENCE_EXAMPLES", "shop")


def edge_dir():
    """定位 examples/edge（v2 能力边界演示）。"""
    return _example_dir("DIVERGENCE_EDGE_EXAMPLES", "edge")


def _git_or_fail(repo, *args):
    rc, out, err = store.git(repo, *args)
    if rc != 0:
        raise DemoError("git %s 失败：%s" % (" ".join(args), err.strip()))
    return out


def _capabilities(log):
    """跑 examples/edge：同文件配对、字面量边界、complete-link、分层截断、name_sim。"""
    src = edge_dir()
    work = tempfile.mkdtemp(prefix="dv_demo_edge_")
    try:
        shutil.copytree(os.path.join(src, "src"), os.path.join(work, "src"))
        shutil.copyfile(os.path.join(src, "index.scip"), os.path.join(work, "index.scip"))
        with open(os.path.join(work, ".gitignore"), "w", encoding="utf-8") as fh:
            fh.write(WORKDIR_NAME + "/\n")
        _git_or_fail(work, "init", "-q")
        _git_or_fail(work, "config", "user.email", "demo@example.invalid")
        _git_or_fail(work, "config", "user.name", "dv demo")
        _git_or_fail(work, "add", "-A")
        _git_or_fail(work, "commit", "-qm", "demo: edge example")

        def scan(layers, merge):
            layout = layout_mod.Layout(work)
            shutil.rmtree(layout.base, ignore_errors=True)
            pipeline.run_scan(work, config_mod.Config(), layout, log,
                              index=os.path.join(work, "index.scip"),
                              layers=layers, merge=merge)
            return store.read_candidates(layout)

        def names(cand):
            return {m.rsplit(":", 1)[-1] for m in cand.get("members") or []}

        def paths(cand):
            return {m.rsplit(":", 2)[0] for m in cand.get("members") or []}

        fs = scan([{"name": "fieldset"}],
                  {"name": "overlap", "params": {"max_members": 2}})
        ns = scan([{"name": "name_sim"}], {"name": "overlap"})
        omitted = []
        for c in fs:
            omitted.extend((c.get("extra") or {}).get("omitted") or [])
        return {
            "candidates": len(fs),
            "same_file_pair": any(len(paths(c)) == 1 and len(c["members"]) >= 2 for c in fs),
            "literal_diff": any("literals:" in c["evidence"]
                                and "num:0.13" in c["evidence"]
                                and "str:CN" in c["evidence"] for c in fs),
            "hex_sci_literals": any("num:255" in c["evidence"]
                                    and "num:1000" in c["evidence"] for c in fs),
            "private_field_kept": any("num:0.25" in c["evidence"] for c in fs),
            "regex_not_leaked": not any("str:/" in c["evidence"]
                                        or "return" in c["evidence"] for c in fs),
            "complete_link_no_chain": not any({"chainA", "chainC"} <= names(c) for c in fs),
            "merge_truncated": bool(omitted),
            "omitted": sorted(omitted),
            "name_sim_candidates": len(ns),
            "name_sim_tokens": sorted(c["evidence"] for c in ns),
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)


def run(workdir=None, log=None):
    """跑一次演示；返回 {dir, kept, scan, candidates, forks, snapshot, report, capabilities}。"""
    src = examples_dir()
    keep = workdir is not None
    work = os.path.abspath(workdir) if keep else tempfile.mkdtemp(prefix="dv_demo_")
    if keep:
        if os.path.exists(work) and os.listdir(work):
            raise DemoError("--keep 目录必须不存在或为空：%s" % work)
        os.makedirs(work, exist_ok=True)
    try:
        shutil.copytree(os.path.join(src, "src"), os.path.join(work, "src"))
        shutil.copyfile(os.path.join(src, "index.scip"), os.path.join(work, "index.scip"))
        with open(os.path.join(work, ".gitignore"), "w", encoding="utf-8") as fh:
            fh.write(WORKDIR_NAME + "/\n")
        _git_or_fail(work, "init", "-q")
        _git_or_fail(work, "config", "user.email", "demo@example.invalid")
        _git_or_fail(work, "config", "user.name", "dv demo")
        _git_or_fail(work, "add", "-A")
        _git_or_fail(work, "commit", "-qm", "demo: shop example")

        cfg = config_mod.Config()
        layout = layout_mod.Layout(work)
        log = log or Logger(quiet=True)
        scan = pipeline.run_scan(work, cfg, layout, log,
                                 index=os.path.join(work, "index.scip"))
        cands = store.read_candidates(layout)
        if not cands:
            raise DemoError("demo 索引没有产出候选（examples/shop/index.scip 或算法被改坏了？）")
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
                        "model": "canned", "prompt_sha": judge_provider.prompt_sha(),
                        "versions": {"judge": VERSIONS["judge"]}})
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
            "capabilities": _capabilities(log),
        }
    finally:
        if not keep:
            shutil.rmtree(work, ignore_errors=True)
