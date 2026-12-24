"""候选算法的基准（bench）：召回、标签精度、成本。

指标都是**可复现**的（固定 seed、无网络）：
1. **召回（植入克隆）**：从索引里抽若干定义单元，各自克隆出新的「文件」，同时提供
   一份只改了对应标识符/常量的合成源码（让字面量特征也能被公平评估）：
   - `copy`：复制一份、名字不变；
   - `rename`：只把函数名改成 `<原名>_clone`（引用不变）；
   - `rename_fields`：改名 + 把读到的字段符号换成克隆专有符号（同字段信号失效）；
   - `const_change`：改名 + 把一个数值字面量改掉（字段信号仍在，常量不同）；
   - `rename_fields_const`：改名 + 换字段 + 改常量（最苛刻：只剩其他共享字面量可用）。
   每个克隆**单独**加入原始语料后跑候选算法（一次只加一个克隆，避免多个克隆一起把 df 阈值
   抬高而虚低召回）；同一个组里同时出现「原成员」和「克隆成员」记为一次命中。
   召回率 = 命中 / 植入数（按变体、按算法分开统计）。
2. **标签精度口径**：读 `.divergence/work/50-judge/` 里已有的 AI 判断与人工结论
   （`.divergence/work/50-judge/feedback.jsonl`，按稳定 key）：
   AI 判定分布、fork 占比；有人工标注时的 AI-人工一致率。
   注意这是**看过的人评过的候选**，不是全量随机抽样，只能当参考、不能当总体 precision。
3. **成本**：每个算法的耗时、产出的组数（`diagnostics` 里的计数）。

局限：植入克隆由程序生成，只覆盖你写的变异族；不替代真实仓库的人工标注。
"""
import copy
import os
import random
import time

from . import algorithms, indexfile
from . import config as config_mod
from . import settings as settings_mod
from .algorithms import contract
from .dataset import ListDataset
from .files import read_lines
from .jsonio import load_json, load_jsonl
from .layout import Layout
from .model import member_key
from .params import ParamError
from .scipdesc import desc_of, is_feature_desc, is_unit_desc, range_lines, short_name, split_sym

VARIANTS = ("copy", "rename", "rename_fields", "const_change",
            "rename_fields_const")


class BenchError(Exception):
    pass


def _pick_units(docs, kept):
    """可克隆的定义单元：kept 路径里的函数/方法（SCIP 单位描述符）。"""
    out = []
    for di, doc in enumerate(docs):
        path = doc.get("relative_path") or ""
        if not kept(path):
            continue
        for oi, o in enumerate(doc.get("occurrences") or []):
            if not ((o.get("symbol_roles") or 0) & 1):
                continue
            desc = split_sym(o.get("symbol") or "")
            if not desc or not is_unit_desc(desc):
                continue
            out.append((di, oi, path, short_name(desc)))
    return out


def _rename_symbol(sym, old_path, new_path, new_name):
    s = sym.replace("`%s`/" % old_path, "`%s`/" % new_path)
    desc = desc_of(s)
    if not desc:
        return s
    prefix = s[:len(s) - len(desc)]
    # 无反引号路径的 SCIP 描述符（如 Rust `mod_a/fn().`）：给命名空间段加 __clone 隔离
    if "`/" not in s and "/" in desc:
        ns, leaf = desc.rsplit("/", 1)
        desc_body = ns + "__clone/" + leaf
    else:
        desc_body = desc
    if desc_body.endswith("()."):
        new_desc = desc_body[:-3] + "_clone()."
    elif desc_body.endswith("."):
        new_desc = desc_body[:-1] + "_clone."
    else:
        return s
    return prefix + new_desc


def _rename_feature_symbol(sym):
    """把字段/属性符号换成克隆专有符号（保证仍是 feature 而不是 unit）。"""
    desc = desc_of(sym)
    if not desc or not is_feature_desc(desc):
        return sym
    prefix = sym[:len(sym) - len(desc)]
    if "#" in desc:
        head, _, tail = desc.partition("#")
        return prefix + "Clone" + head + "#" + tail
    return prefix + "CloneHolder#Clone" + desc


def _new_literal(lines):
    """把单元源码里的第一个数值字面量改成另一个非平凡值；没数字则原样返回。

    数值归一化/递增复用字面量层的 `bump_number`，保证与算法口径一致。
    """
    import re as _re

    from .algorithms.fieldset.core import bump_number
    num = _re.compile(
        r"(?<![\w.])(0[xX][0-9a-fA-F_]+|\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?)")
    for i, line in enumerate(lines):
        m = num.search(line)
        if not m:
            continue
        new = bump_number(m.group(0))
        if new is None:
            continue
        out = list(lines)
        out[i] = line[:m.start()] + new + line[m.end():]
        return out
    return list(lines)


def _make_clone(doc, occ_index, new_path, variant, repo):
    """造一份克隆 SCIP 文档 + 对应合成源码行；返回 (doc, source_lines)。"""
    o = doc["occurrences"][occ_index]
    er = o.get("enclosing_range") or o.get("range")
    s0, e0 = range_lines(er)
    old_path = doc.get("relative_path") or ""
    rename_func = variant != "copy"
    if not rename_func:
        new_sym = o["symbol"].replace("`%s`/" % old_path, "`%s`/" % new_path)
    else:
        new_sym = _rename_symbol(o["symbol"], old_path, new_path, "_clone")
    occs = [{
        "symbol": new_sym, "symbol_roles": 1,
        "range": list(o.get("range") or [s0, 0, e0, 1]),
        "enclosing_range": list(er),
    }]
    renamed_features = set()
    for other in doc.get("occurrences") or []:
        if (other.get("symbol_roles") or 0) & 1:
            continue
        r = other.get("range") or []
        if not r or not (s0 <= int(r[0]) <= e0):
            continue
        item = copy.deepcopy(other)
        if variant in ("rename_fields", "rename_fields_const"):
            new_s = _rename_feature_symbol(item.get("symbol", ""))
            if new_s != item.get("symbol", ""):
                renamed_features.add(new_s)
                item["symbol"] = new_s
        occs.append(item)
    for sym in sorted(renamed_features):       # 让克隆字段在索引里也是「仓库内已定义」
        occs.append({"symbol": sym, "symbol_roles": 1, "range": [s0, 0, s0, 0]})

    original = read_lines(repo, old_path) or []
    unit_lines = original[s0:e0 + 1]
    if variant in ("const_change", "rename_fields_const"):
        unit_lines = _new_literal(unit_lines)
    source = list(original)
    source[s0:e0 + 1] = unit_lines
    return {"relative_path": new_path, "occurrences": occs}, source


def _labels(layout):
    """读已有判断/人工结论，给参考性的精度口径。

    只统计**当前候选集里、且 bundle_sha 新鲜**的判断；孤儿文件（候选已不在）与
    过期判断单独计数，不算进 fork 占比/一致率。
    """
    verdict_dir = layout.judge_dir
    bundles = load_json(layout.bundles_json, {}) or {}
    cand_keys = {c.get("key") for c in load_jsonl(layout.candidates_jsonl)}
    counts = {}
    ai_by_key = {}
    orphan = 0
    stale = 0
    total_files = 0
    if os.path.isdir(verdict_dir):
        for name in sorted(os.listdir(verdict_dir)):
            if not name.endswith(".json") or name == "states.json":
                continue
            doc = load_json(os.path.join(verdict_dir, name))
            if not isinstance(doc, dict) or "verdict" not in doc:
                continue
            total_files += 1
            key = doc.get("key")
            if key not in cand_keys:
                orphan += 1
                continue
            if bundles and doc.get("bundle_sha") != bundles.get(key):
                stale += 1
                continue
            counts[doc["verdict"]] = counts.get(doc["verdict"], 0) + 1
            if key:
                ai_by_key[key] = doc["verdict"]
    human = {}
    for row in load_jsonl(layout.feedback_jsonl):
        key = row.get("key")
        if key and row.get("verdict"):
            human[key] = row["verdict"]
    labeled = [k for k in human if k in ai_by_key]
    agree = sum(1 for k in labeled if human[k] == ai_by_key[k])
    total = sum(counts.values())
    return {
        "ai_judged": total,
        "ai_verdicts": counts,
        "ai_fork_rate": (round(counts.get("fork", 0) / float(total), 4) if total else None),
        "human_labeled": len(human),
        "human_vs_ai": len(labeled),
        "ai_human_agree_rate": (round(agree / float(len(labeled)), 4) if labeled else None),
        "verdict_files_total": total_files,
        "orphan_ignored": orphan,
        "stale_ignored": stale,
        "note": "标签来自已看过的候选（非随机抽样），且只计当前候选里 bundle_sha 新鲜的；"
                "只能当参考，不是总体 precision",
    }


def _resolve_index_paths(index_path):
    """接受单个二进制 `.scip` 文件，或含 `meta.json` / `index.scip` 的 `10-index/` 目录。"""
    if not os.path.exists(index_path):
        raise BenchError("索引不存在：%s" % index_path)
    if os.path.isdir(index_path):
        paths = indexfile.resolve_scip_paths(index_path)
        if not paths:
            raise BenchError("索引目录里找不到合法的 index.scip 或 meta.json[scip_files]：%s" % index_path)
        return paths
    return [index_path]


def run(repo, index_path, layers=None, clone_count=24, seed=0, log=None):
    """跑一次 benchmark；返回可 JSON 序列化的报告 dict。"""
    cfg = config_mod.load(repo)
    kept = cfg.kept
    index_paths = _resolve_index_paths(index_path)
    docs = list(indexfile.iter_documents(index_paths))

    if layers:
        resolved = []
        for i, entry in enumerate(layers):
            try:
                resolved.append(algorithms.resolve_layer(entry, where="bench.layers[%d]" % i))
            except (ParamError, algorithms.AlgorithmError) as exc:
                raise BenchError(str(exc))
        layer_label = "cli"
    else:
        try:
            st = settings_mod.resolve(cfg)
        except (ParamError, algorithms.AlgorithmError) as exc:
            raise BenchError(str(exc))
        resolved = st.layers
        layer_label = "config"

    units = _pick_units(docs, kept)
    rng = random.Random(seed)
    chosen = rng.sample(units, min(int(clone_count), len(units))) if units else []

    # 逐克隆评估：一次只把一个克隆文档加入**原始语料**再跑算法。
    # 不把全部克隆一次性塞进语料，避免克隆单元改变 df/阈值（会把真重复的特征“刷成常见”而虚低召回）。
    planted = []
    for i, (di, oi, path, name) in enumerate(chosen):
        for v in VARIANTS:
            ext = os.path.splitext(path)[1] or ".ts"
            clone_path = "src/bench_clones/clone_%03d_%s%s" % (i, v, ext)
            new_name = name if v == "copy" else name + "_clone"
            clone_doc, clone_lines = _make_clone(docs[di], oi, clone_path, v, repo)
            planted.append({
                "variant": v, "original": (path, name),
                "clone": (clone_path, new_name),
                "doc": clone_doc,
                "sources": {clone_path: clone_lines},
            })

    report = {
        "seed": seed, "layers_source": layer_label,
        "clone_units": len(chosen), "clone_docs": len(planted),
        "variants": list(VARIANTS),
        "recall": {}, "cost": {},
    }
    for res in resolved:
        # 基线：原始语料（不给克隆）上的组数与诊断
        t0 = time.time()
        base_out = res.algo.run(ListDataset(docs, kept, repo=repo), res.params) or {}
        base_seconds = time.time() - t0
        base_groups = contract.normalize_groups(base_out.get("groups"), where=res.label)

        total_seconds = base_seconds
        by_variant = {v: {"total": 0, "hit": 0} for v in VARIANTS}
        for p in planted:
            v = p["variant"]
            by_variant[v]["total"] += 1
            ds = ListDataset(list(docs) + [p["doc"]], kept, repo=repo,
                             sources=p["sources"])
            t0 = time.time()
            out = res.algo.run(ds, res.params) or {}
            total_seconds += time.time() - t0
            groups = contract.normalize_groups(out.get("groups"), where=res.label)
            for g in groups:
                keys = {member_key(m) for m in g["members"]}
                if p["original"] in keys and p["clone"] in keys:
                    by_variant[v]["hit"] += 1
                    break
        total_hit = sum(by_variant[v]["hit"] for v in VARIANTS)
        total_n = sum(by_variant[v]["total"] for v in VARIANTS)
        recall = {
            "overall": round(total_hit / float(total_n), 4) if total_n else None,
            "by_variant": {v: (round(by_variant[v]["hit"] / float(by_variant[v]["total"]), 4)
                               if by_variant[v]["total"] else None) for v in VARIANTS},
            "hits": {v: by_variant[v]["hit"] for v in VARIANTS},
            "total": {v: by_variant[v]["total"] for v in VARIANTS},
        }
        report["recall"][res.label] = recall
        report["cost"][res.label] = {
            "seconds": round(total_seconds, 2),
            "baseline_seconds": round(base_seconds, 2),
            "runs": 1 + len(planted),
            "groups": len(base_groups),
            "diagnostics": base_out.get("diagnostics") or {},
        }
        if log:
            log.info("[bench] %s：召回 %s（%s）  %.2fs  %d 组"
                     % (res.label, recall["overall"], recall["by_variant"],
                        total_seconds, len(base_groups)))
    report["labels"] = _labels(Layout(repo))
    return report


def render_text(report):
    lines = ["bench（seed=%s，克隆单元 %d，克隆文档 %d，层来源 %s）"
             % (report.get("seed"), report.get("clone_units"),
                report.get("clone_docs"), report.get("layers_source"))]
    for label in sorted(report.get("recall") or {}):
        r = report["recall"][label]
        c = report.get("cost", {}).get(label, {})
        lines.append("  %-14s 召回 %-6s  变体 %s  组 %s  %.2fs"
                     % (label, r.get("overall"), r.get("by_variant"),
                        c.get("groups"), c.get("seconds") or 0.0))
    labels = report.get("labels") or {}
    lines.append("  标签：AI 判过 %s 组，fork 占比 %s；人工标过 %s，AI-人工一致率 %s"
                 "（忽略孤儿 %s / 过期 %s）"
                 % (labels.get("ai_judged"), labels.get("ai_fork_rate"),
                    labels.get("human_labeled"), labels.get("ai_human_agree_rate"),
                    labels.get("orphan_ignored"), labels.get("stale_ignored")))
    return "\n".join(lines)
