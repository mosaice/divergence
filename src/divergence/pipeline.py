"""scan 阶段编排：索引 → 候选层 → 合并排序 → 材料包（一次进程内跑完）。

落盘检查点是阶段之间的接口：`10-index` / `20-layers` / `30-candidates` / `40-bundles` /
`meta.json`。`judge`、`store`、`diff` 只读这些文件 --- 不依赖本模块的内存对象。
"""
import json
import os
import sys
import time

from . import adapters, bundle, indexfile, merge as merge_mod, profiles, store, typedecl
from . import layers as layers_mod
from .jsonio import write_json
from .model import group_key, parse_member
from .protocol import SCHEMA_VERSION


class ScanError(Exception):
    """扫描前置条件或阶段失败；带退出码（2 用法/配置，3 缺工具）。"""

    def __init__(self, message, exit_code=2):
        Exception.__init__(self, message)
        self.exit_code = exit_code


def peak_rss_mb():
    """当前进程峰值 RSS（MB）；拿不到返回 None。"""
    try:
        import resource
    except ImportError:
        return None
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # macOS 单位是字节，Linux 是 KB
    return round(rss / (1024.0 * 1024.0) if sys.platform == "darwin" else rss / 1024.0, 1)


def write_candidates(layout, cands):
    """写 candidates.jsonl（机器读）与 candidates.tsv（人看）。"""
    with open(layout.candidates_jsonl, "w", encoding="utf-8") as fh:
        for c in cands:
            row = dict(c)
            row["key"] = group_key(c["members"])
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    with open(layout.candidates_tsv, "w", encoding="utf-8") as fh:
        fh.write("cid\tlayers\tscore\tsize\tevidence\tmembers\n")
        for c in cands:
            fh.write("%s\t%s\t%.4f\t%d\t%s\t%s\n" % (
                c["cid"], ",".join(c["layers"]), c["score"], c["size"],
                (c["evidence"] or "").replace("\t", " ").replace("\n", " "),
                ";".join(c["members"])))


def run_scan(repo, cfg, layout, log, *, index=None, adapter=None, layers=None,
             bundles=None, no_types=False, skip_index=False):
    """跑 1~4 步；返回摘要 dict（含 timings / peak_rss_mb）。失败抛 ScanError。"""
    layout.ensure()
    timings = {}
    t_all = time.time()

    # ---- 口径：CLI 覆盖不改原 cfg ----
    if index:
        cfg = cfg.with_overrides({"adapter": {
            "name": "prebuilt", "path": os.path.abspath(os.path.expanduser(index))}})
    elif adapter:
        cfg = cfg.with_overrides({"adapter": {"name": adapter}})
    adapter_name = "prebuilt" if cfg.get("adapter.path") else cfg.get("adapter.name")
    try:
        adapter_obj = adapters.get(adapter_name)
    except adapters.AdapterError as exc:
        raise ScanError(str(exc), 3)
    ok, reason = adapter_obj.available(cfg)
    if not ok:
        raise ScanError("适配器 %s 不可用：%s" % (adapter_name, reason), 3)

    if layers:
        cfg = cfg.with_overrides({"layers": [x.strip() for x in layers.split(",") if x.strip()]})
    try:
        layer_names = layers_mod.resolve(cfg.get("layers"))
    except ValueError as exc:
        raise ScanError(str(exc), 2)

    bopt = dict(bundle.DEFAULTS)
    bopt.update(cfg.get("bundle") or {})
    if bundles is not None:
        bopt["limit"] = int(bundles)
    if no_types:
        bopt["types"] = False
    profile = None
    if bopt.get("types"):
        try:
            profile = profiles.get(cfg.get("index.profile"))
        except profiles.ProfileError as exc:
            raise ScanError(str(exc), 2)

    # ---- 1/4 索引 ----
    log.info("== 1/4 建索引（%s）" % adapter_name)
    t0 = time.time()
    if skip_index and os.path.exists(layout.scip_json):
        log.info("  复用已有索引：%s" % layout.scip_json)
    else:
        try:
            adapter_obj.build(repo, layout.index_dir, cfg, log)
        except adapters.AdapterError as exc:
            raise ScanError("建索引失败：%s" % exc, 3)
    timings["index_sec"] = round(time.time() - t0, 2)
    idx_meta = adapters.read_meta(layout.index_dir)

    # ---- 2/4 候选层 ----
    log.info("== 2/4 候选层：%s" % ", ".join(layer_names))
    ctx = layers_mod.LayerContext(repo, layout.scip_json, cfg, layout.layers_dir, log)
    groups = []
    layer_sec = {}
    for name in layer_names:
        t1 = time.time()
        for g in layers_mod.run_layer(name, ctx):
            groups.append((name, g))
        layer_sec[name] = round(time.time() - t1, 2)
    timings["layers_sec"] = layer_sec

    # ---- 3/4 合并 ----
    log.info("== 3/4 合并去重排序")
    t1 = time.time()
    cands = merge_mod.merge(groups, layer_names)
    write_candidates(layout, cands)
    timings["merge_sec"] = round(time.time() - t1, 2)
    log.info("  候选 %d 组" % len(cands))

    # ---- 4/4 材料包 ----
    log.info("== 4/4 材料包")
    t1 = time.time()
    type_index = None
    if profile is not None and cands:
        paths, seen = [], set()
        for c in cands:
            for m in c["members"]:
                p = parse_member(m)[0]
                if p not in seen:
                    seen.add(p)
                    paths.append(p)
        try:
            type_index = typedecl.build(
                repo, layout.scip_json, paths, cfg.kept,
                iter_docs=lambda: indexfile.iter_documents(layout.scip_json),
                log=log, profile=profile)
        except Exception as exc:                      # 类型定义拿不到不该拖垮扫描
            log.info("  （类型定义跳过：%s）" % exc)
            type_index = None
    hashes = bundle.write_bundles(repo, layout.bundles_dir, cands, bopt, type_index, log)
    write_json(layout.bundles_json, hashes)
    timings["bundles_sec"] = round(time.time() - t1, 2)
    timings["total_sec"] = round(time.time() - t_all, 2)
    rss = peak_rss_mb()

    cinfo = store.commit_info(repo)
    wmeta = {
        "schema_version": SCHEMA_VERSION,
        "repo": repo,
        "commit": (cinfo or {}).get("sha") or "",
        "branch": (cinfo or {}).get("branch") or "",
        "adapter": adapter_name,
        "adapter_version": idx_meta.get("adapter_version") or adapter_obj.version(cfg) or "",
        "layers": layer_names,
        "fingerprint": store.config_fingerprint(cfg),
        "counts": {"candidates": len(cands), "bundles": len(hashes)},
        "timings": timings,
        "peak_rss_mb": rss,
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    store.write_work_meta(layout, wmeta)

    return {
        "repo": repo,
        "commit": wmeta["commit"],
        "adapter": adapter_name,
        "layers": layer_names,
        "candidates": len(cands),
        "bundles": len(hashes),
        "fingerprint": wmeta["fingerprint"],
        "timings": timings,
        "peak_rss_mb": rss,
    }
