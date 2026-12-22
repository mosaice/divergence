#!/usr/bin/env python3
"""半合成排序评估：复制真实函数 + 改一个常量/分支，注入后量 recall@10/25/50。

与 `dv bench` 的区别：这里跑完整层 + merge 排序，看「原函数 + 克隆」是否进 top-k；
植入克隆同时生成合成源码，覆盖字面量与分支变异。只做提交/单元级克隆，不替代真实标注。
"""
import argparse
import json
import os
import random
import re
import sys
import time

import _repo  # noqa: E402
from divergence import algorithms, config as config_mod, indexfile  # noqa: E402
from divergence import settings as settings_mod  # noqa: E402
from divergence.algorithms import contract  # noqa: E402
from divergence.bench import _make_clone, _pick_units  # noqa: E402
from divergence.dataset import ListDataset  # noqa: E402
from divergence.files import read_lines  # noqa: E402
from divergence.model import member_key  # noqa: E402
from divergence.scipdesc import range_lines  # noqa: E402

SYNTH_VARIANTS = ("copy", "const_change", "branch_change")
_OP_RE = re.compile(r"(?<![=!<>])(===|!==|==|!=|<=|>=|<|>)")
_OP_FLIP = {"===": "!==", "!==": "===", "==": "!=", "!=": "==",
            "<=": ">", ">=": "<", "<": ">=", ">": "<="}
_BOOL_FLIP = {"true": "false", "false": "true", "&&": "||", "||": "&&"}


def _mutate_branch(lines):
    """改一个比较运算/布尔连接符；返回 (lines, changed)。"""
    out = list(lines)
    for i, line in enumerate(out):
        m = _OP_RE.search(line)
        if m:
            op = m.group(0)
            out[i] = line[:m.start()] + _OP_FLIP[op] + line[m.end():]
            return out, True
    for i, line in enumerate(out):
        for a, b in _BOOL_FLIP.items():
            pos = line.find(a)
            if pos >= 0:
                out[i] = line[:pos] + b + line[pos + len(a):]
                return out, True
    return out, False


def _make_planted(doc, oi, old_path, name, new_path, variant, repo):
    s0, e0 = range_lines(doc["occurrences"][oi].get("enclosing_range")
                         or doc["occurrences"][oi].get("range"))
    if variant == "copy":
        clone_doc, source = _make_clone(doc, oi, new_path, "copy", repo)
        return clone_doc, source, True
    if variant == "const_change":
        clone_doc, source = _make_clone(doc, oi, new_path, "const_change", repo)
        orig = read_lines(repo, old_path) or []
        changed = source[s0:e0 + 1] != orig[s0:e0 + 1]
        return clone_doc, source, changed
    clone_doc, source = _make_clone(doc, oi, new_path, "rename", repo)
    mut, changed = _mutate_branch(source[s0:e0 + 1])
    if changed:
        source = list(source)
        source[s0:e0 + 1] = mut
    return clone_doc, source, changed


def run(repo, index_path=None, samples=10, seed=0, log=None):
    repo = os.path.abspath(os.path.expanduser(repo))
    index_path = index_path or os.path.join(repo, ".divergence", "work",
                                            "10-index", "scip.json")
    if not os.path.isfile(index_path):
        raise RuntimeError("找不到索引：%s（先跑 dv scan）" % index_path)
    cfg = config_mod.load(repo)
    st = settings_mod.resolve(cfg)
    docs = list(indexfile.iter_documents(index_path))
    units = _pick_units(docs, cfg.kept)
    rng = random.Random(seed)
    # 优先选「既有数字字面量又有比较/布尔运算」的单元，保证 const/branch 变异有效
    eligible = []
    for item in units:
        di, oi, path, _name = item
        er = docs[di]["occurrences"][oi].get("enclosing_range") \
            or docs[di]["occurrences"][oi].get("range")
        s0, e0 = range_lines(er)
        src = "\n".join((read_lines(repo, path) or [])[s0:e0 + 1])
        has_num = bool(re.search(r"\d", src))
        has_branch = bool(_OP_RE.search(src)) or any(x in src for x in _BOOL_FLIP)
        if has_num and has_branch:
            eligible.append(item)
    pool = eligible if len(eligible) >= int(samples) else eligible + [
        u for u in units if u not in eligible]
    chosen = rng.sample(pool, min(int(samples), len(pool))) if pool else []
    records = []
    t0 = time.time()
    for i, (di, oi, path, name) in enumerate(chosen):
        for v in SYNTH_VARIANTS:
            clone_path = "src/synth_clones/clone_%03d_%s.ts" % (i, v)
            clone_name = name if v == "copy" else name + "_clone"
            clone_doc, source, changed = _make_planted(
                docs[di], oi, path, name, clone_path, v, repo)
            if v != "copy" and not changed:
                continue
            ds = ListDataset(list(docs) + [clone_doc],
                             lambda p, cp=clone_path: cfg.kept(p) or p == cp,
                             repo=repo, sources={clone_path: source})
            groups = []
            for res in st.layers:
                out = res.algo.run(ds, res.params) or {}
                for g in contract.normalize_groups(out.get("groups"), where=res.label):
                    groups.append({"source": {"name": res.name, "version": res.version},
                                   "group": g})
            mout = st.merge.algo.run(groups, st.merge.params)
            cands = contract.validate_candidates(mout.get("candidates") or [])
            orig_key = (path, name)
            clone_key = (clone_path, clone_name)
            rank = None
            for pos, c in enumerate(cands, 1):
                keys = {member_key(m) for m in c.get("members") or []}
                if orig_key in keys and clone_key in keys:
                    rank = pos
                    break
            records.append({"variant": v, "original": [path, name],
                            "mutated": bool(changed), "rank": rank,
                            "candidates": len(cands)})
    ks = (10, 25, 50)
    recall = {}
    for k in ks:
        by_v = {}
        for v in SYNTH_VARIANTS:
            rows = [r for r in records if r["variant"] == v]
            hits = sum(1 for r in rows if r["rank"] is not None and r["rank"] <= k)
            by_v[v] = {"hit": hits, "total": len(rows),
                       "recall": round(hits / float(len(rows)), 4) if rows else None}
        total = sum(x["total"] for x in by_v.values())
        hits = sum(x["hit"] for x in by_v.values())
        recall[str(k)] = {
            "overall": round(hits / float(total), 4) if total else None,
            "hits": hits, "total": total,
            "by_variant": {v: by_v[v]["recall"] for v in SYNTH_VARIANTS},
        }
    ranks = sorted(r["rank"] for r in records if r["rank"] is not None)
    return {
        "repo": os.path.basename(repo),
        "seed": seed, "samples": len(chosen), "variants": list(SYNTH_VARIANTS),
        "planted": len(records),
        "mutated": {v: sum(1 for r in records if r["variant"] == v and r["mutated"])
                    for v in SYNTH_VARIANTS},
        "recall_at": recall,
        "found": sum(1 for r in records if r["rank"] is not None),
        "median_rank": ranks[len(ranks) // 2] if ranks else None,
        "seconds": round(time.time() - t0, 2),
    }


def render_text(doc):
    lines = ["synthetic（%s，samples=%d，planted=%d，%.1fs）"
             % (doc["repo"], doc["samples"], doc["planted"], doc["seconds"])]
    for k in ("10", "25", "50"):
        r = doc["recall_at"][k]
        lines.append("  recall@%s %-6s  变体 %s"
                     % (k, r["overall"], r["by_variant"]))
    lines.append("  found=%d/%d median_rank=%s mutated=%s"
                 % (doc["found"], doc["planted"], doc["median_rank"], doc["mutated"]))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="synthetic_eval.py",
                                 description="半合成 ground truth：注入克隆 + merge 排序 recall@k")
    ap.add_argument("--repo", required=True)
    ap.add_argument("--index", default="")
    ap.add_argument("--samples", type=int, default=10)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        doc = run(args.repo, args.index or None, samples=args.samples, seed=args.seed)
    except RuntimeError as exc:
        sys.stderr.write("synthetic_eval: %s\n" % exc)
        return 2
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False, indent=1, sort_keys=True)
            fh.write("\n")
    if args.json:
        print(json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True))
    else:
        print(render_text(doc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
