"""scan 阶段编排：索引 → 候选算法（可多版本）→ merge 算法 → 材料包。

编排层是唯一知道「怎么把算法串起来」的地方：
- 算法只从注册表按 `name@version` 取（`settings.resolve` 解析配置）；
- 每个算法的 `PARAMS` 由 `params.resolve` 填默认/校验覆盖；
- 算法返回 `groups/candidates + diagnostics + artifacts`，由这里落盘到
  `20-layers/<name>@<version>/`，并写入 `work/meta.json`（versions/algorithms/fingerprint/timings）。
"""
import os
import shutil
import sys
import time

from . import adapters, algorithms, bundle, indexfile, store, typedecl
from . import settings as settings_mod
from .algorithms import ast_engine, contract
from .config import ConfigError
from .dataset import Dataset
from .jsonio import atomic_write_text, write_json, write_jsonl
from .model import parse_member
from .params import ParamError
from .profiles import ProfileError
from .protocol import VERSIONS


class ScanError(Exception):
    """扫描前置条件或阶段失败（exit_code：2 用法/配置，3 缺工具）。"""

    def __init__(self, message, exit_code=2):
        Exception.__init__(self, message)
        self.exit_code = exit_code


def peak_rss_mb():
    try:
        import resource
    except ImportError:
        return None
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(rss / (1024.0 * 1024.0) if sys.platform == "darwin" else rss / 1024.0, 1)


def write_candidates(layout, cands):
    """写 candidates.jsonl（机器读，契约校验过的行）与 candidates.tsv（人看）。"""
    write_jsonl(layout.candidates_jsonl, cands)
    tsv_lines = ["cid\tkey\tlayers\tscore\tsize\tevidence\tmembers\n"]
    for c in cands:
        layers = ",".join("%s@%d" % (s["name"], s["version"]) for s in c.get("sources") or [])
        tsv_lines.append("%s\t%s\t%s\t%.4f\t%d\t%s\t%s\n" % (
            c["cid"], c["key"], layers, c["score"], c["size"],
            (c["evidence"] or "").replace("\t", " ").replace("\n", " "),
            ";".join(c["members"])))
    atomic_write_text(layout.candidates_tsv, "".join(tsv_lines))


def _write_artifacts(layout, label, out):
    d = layout.layer_dir(label)
    shutil.rmtree(d, ignore_errors=True)       # 重扫时先清空，避免上次版本的旧 artifacts 残留
    os.makedirs(d, exist_ok=True)
    diag = out.get("diagnostics") or {}
    write_json(os.path.join(d, "diagnostics.json"), diag)
    for name, text in (out.get("artifacts") or {}).items():
        safe = os.path.basename(name)
        with open(os.path.join(d, safe), "w", encoding="utf-8") as fh:
            fh.write(text)


def run_scan(repo, cfg, layout, log, *, index=None, adapter=None, layers=None,
             merge=None, bundles=None, no_types=False, skip_index=False):
    """跑 1~4 步；返回摘要 dict。失败抛 ScanError。"""
    layout.ensure()
    timings = {}
    t_all = time.time()

    overrides = {}
    if index:
        overrides["adapter"] = {"name": "prebuilt",
                                "path": os.path.abspath(os.path.expanduser(index))}
    elif adapter:
        overrides["adapter"] = {"name": adapter}
    if layers is not None:
        overrides["layers"] = layers
    if merge is not None:
        overrides["merge"] = merge
    if bundles is not None or no_types:
        ov = dict(overrides.get("bundle") or {})
        if bundles is not None:
            ov["limit"] = int(bundles)
        if no_types:
            ov["types"] = False
        overrides["bundle"] = ov
    if overrides:
        cfg = cfg.with_overrides(overrides)

    try:
        st = settings_mod.resolve(cfg)
    except (ParamError, algorithms.AlgorithmError, ProfileError,
            settings_mod.SettingsError, ConfigError) as exc:
        raise ScanError(str(exc), 2)

    try:
        adapter_names = adapters.resolve_names(repo, cfg)
    except adapters.AdapterError as exc:
        raise ScanError(str(exc), 3)
    adapter_names = sorted(dict.fromkeys(adapter_names))
    adapter_label = "+".join(adapter_names)
    missing_msgs = []
    for name in adapter_names:
        ok, reason = adapters.get(name).available(cfg)
        if not ok:
            missing_msgs.append("%s：%s" % (name, reason))
    if missing_msgs:
        hint = ""
        if len(adapter_names) > 1:
            hint = "（或显式使用 --adapter <名称> 只扫已安装工具的语言）"
        raise ScanError("适配器不可用：%s%s" % ("；".join(missing_msgs), hint), 3)

    # ---- 1/4 索引 ----
    log.info("== 1/4 建索引（%s）" % adapter_label)
    t0 = time.time()
    scip_paths = adapters.index_scip_paths(layout.index_dir) if skip_index else []
    if skip_index and scip_paths:
        log.info("  复用已有索引：%s" % ", ".join(scip_paths))
    else:
        try:
            adapters.build_all(repo, layout.index_dir, adapter_names, cfg, log)
        except adapters.AdapterError as exc:
            raise ScanError("建索引失败：%s" % exc, 3)
        except indexfile.IndexError_ as exc:
            raise ScanError("索引格式非法：%s" % exc, 2)
        scip_paths = adapters.index_scip_paths(layout.index_dir)
    if not scip_paths:
        raise ScanError("索引未产出任何 SCIP JSON：%s" % layout.index_dir, 3)
    timings["index_sec"] = round(time.time() - t0, 2)
    idx_meta = adapters.read_meta(layout.index_dir)
    scip_input = scip_paths[0] if len(scip_paths) == 1 else tuple(scip_paths)

    # ---- 2/4 候选算法 ----
    log.info("== 2/4 候选算法：%s" % ", ".join("%s@%d" % (r.name, r.version)
                                             for r in st.layers))
    merge_label = "%s@%d" % (st.merge.name, st.merge.version)
    expected_dirs = {r.label for r in st.layers} | {"merge-" + merge_label}
    os.makedirs(layout.layers_dir, exist_ok=True)
    for name in os.listdir(layout.layers_dir):
        path = os.path.join(layout.layers_dir, name)
        if os.path.isdir(path) and name not in expected_dirs:
            shutil.rmtree(path, ignore_errors=True)    # 算法选择变了的旧层目录
    data = Dataset(scip_input, cfg.kept, repo=repo)
    if skip_index:
        try:
            next(data.documents(), None)
        except indexfile.IndexError_ as exc:
            raise ScanError("已有索引格式非法：%s" % exc, 2)
    groups_in = []
    layer_sec = {}
    layer_meta = []
    for res in st.layers:
        label = res.label
        log.info("  · %s" % label)
        t1 = time.time()
        try:
            out = res.algo.run(data, res.params)
        except contract.ContractError as exc:
            raise ScanError("算法 %s 输出违反合同：%s" % (label, exc), 2)
        except Exception as exc:
            raise ScanError("算法 %s 运行失败：%s: %s"
                            % (label, type(exc).__name__, exc), 2)
        if not isinstance(out, dict):
            raise ScanError("算法 %s 必须返回 dict（groups/diagnostics/artifacts）" % label, 2)
        try:
            normalized = contract.normalize_groups(out.get("groups"), where=label)
        except contract.ContractError as exc:
            raise ScanError("算法 %s 输出违反合同：%s" % (label, exc), 2)
        _write_artifacts(layout, label, out)
        for g in normalized:
            groups_in.append({"source": {"name": res.name, "version": res.version},
                              "group": g})
        layer_sec[label] = round(time.time() - t1, 2)
        layer_meta.append(res.public())
    timings["layers_sec"] = layer_sec

    # ---- 3/4 merge ----
    log.info("== 3/4 merge：%s" % merge_label)
    t1 = time.time()
    try:
        mout = st.merge.algo.run(groups_in, st.merge.params)
    except ValueError as exc:
        raise ScanError("merge 输入不合法：%s" % exc, 2)
    except Exception as exc:
        raise ScanError("merge 算法 %s 运行失败：%s: %s"
                        % (merge_label, type(exc).__name__, exc), 2)
    if not isinstance(mout, dict):
        raise ScanError("merge 算法 %s 必须返回 dict" % merge_label, 2)
    try:
        cands = contract.validate_candidates(mout.get("candidates") or [], where="merge")
    except contract.ContractError as exc:
        raise ScanError("merge 算法 %s 输出违反合同：%s" % (merge_label, exc), 2)
    _write_artifacts(layout, "merge-" + merge_label, mout)
    write_candidates(layout, cands)
    timings["merge_sec"] = round(time.time() - t1, 2)
    log.info("  候选 %d 组" % len(cands))

    # ---- 4/4 材料包 ----
    log.info("== 4/4 材料包")
    t1 = time.time()
    type_index = None
    if st.bundle_params.get("types") and cands:
        paths, seen = [], set()
        for c in cands:
            for m in c["members"]:
                p = parse_member(m)[0]
                if p not in seen:
                    seen.add(p)
                    paths.append(p)
        try:
            type_index = typedecl.build(
                repo, scip_input, paths, cfg.kept,
                iter_docs=data.documents,
                log=log, profile=st.profile)
        except Exception as exc:          # 类型定义拿不到不该拖垮扫描
            log.info("  （类型定义跳过：%s）" % exc)
            type_index = None
    hashes = bundle.write_bundles(repo, layout.bundles_dir, cands, st.bundle_params,
                                  type_index, log)
    write_json(layout.bundles_json, hashes)
    timings["bundles_sec"] = round(time.time() - t1, 2)
    timings["total_sec"] = round(time.time() - t_all, 2)
    rss = peak_rss_mb()

    cinfo = store.commit_info(repo)
    wmeta = {
        "versions": dict(VERSIONS),
        "repo": repo,
        "commit": (cinfo or {}).get("sha") or "",
        "branch": (cinfo or {}).get("branch") or "",
        "adapter": idx_meta.get("adapter") or adapter_label,
        "adapter_version": idx_meta.get("adapter_version") or "",
        "ast_backends": ast_engine.active_backends(),
        "algorithms": st.algorithms_meta(),
        "fingerprint": st.fingerprint,
        "bundle": dict(st.bundle_params),
        "index": dict(st.index, profile=st.profile_name),
        "counts": {"candidates": len(cands), "bundles": len(hashes)},
        "timings": timings,
        "peak_rss_mb": rss,
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    store.write_work_meta(layout, wmeta)

    return {
        "repo": repo,
        "commit": wmeta["commit"],
        "adapter": wmeta["adapter"],
        "versions": dict(VERSIONS),
        "layers": layer_meta,
        "merge": st.merge.public(),
        "bundle": dict(st.bundle_params),
        "candidates": len(cands),
        "bundles": len(hashes),
        "fingerprint": st.fingerprint,
        "ast_backends": wmeta["ast_backends"],
        "timings": timings,
        "peak_rss_mb": rss,
    }
