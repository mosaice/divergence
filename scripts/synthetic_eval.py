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

import _repo  # noqa: F401

from divergence import config as config_mod
from divergence import indexfile  # noqa: E402
from divergence import settings as settings_mod  # noqa: E402
from divergence.algorithms import contract  # noqa: E402
from divergence.bench import _make_clone, _pick_units  # noqa: E402
from divergence.dataset import ListDataset  # noqa: E402
from divergence.files import read_lines  # noqa: E402
from divergence.model import member_key, parse_member  # noqa: E402
from divergence.scipdesc import is_unit_desc, range_lines, short_name, split_sym  # noqa: E402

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
    # 所有变体都保留原函数名（复制一份到新文件），只改常量/条件/分支；
    # 这样 samename + fieldset 都能参与，符合「真实同体重复注入」。
    clone_doc, source = _make_clone(doc, oi, new_path, "copy", repo)
    if variant == "copy":
        return clone_doc, source, True
    if variant == "const_change":
        from divergence.bench import _new_literal
        orig = read_lines(repo, old_path) or []
        mut = _new_literal(source[s0:e0 + 1])
        changed = mut != orig[s0:e0 + 1]
        if changed:
            source = list(source)
            source[s0:e0 + 1] = mut
        return clone_doc, source, changed
    mut, changed = _mutate_branch(source[s0:e0 + 1])
    if changed:
        source = list(source)
        source[s0:e0 + 1] = mut
    return clone_doc, source, changed


def _load_member_pool(repo, labels_path=None):
    """真实候选成员池：优先 labels.jsonl 里 consistent 的成员，再补候选成员。"""
    consistent, others = [], []
    rank = {}
    cand_path = os.path.join(repo, ".divergence", "work", "30-candidates",
                             "candidates.jsonl")
    if os.path.isfile(cand_path):
        with open(cand_path, encoding="utf-8") as fh:
            for idx, line in enumerate(fh):
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                for m in row.get("members") or []:
                    rank.setdefault(m, idx)
                if "fieldset" in (row.get("layers") or []) and row.get("size", 0) <= 3:
                    others.extend(row.get("members") or [])
    if labels_path and os.path.isfile(labels_path):
        with open(labels_path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if (row.get("label") == "consistent"
                        and "fieldset" in (row.get("layers") or [])
                        and len(row.get("members") or []) <= 3):
                    consistent.extend(row.get("members") or [])
        consistent.sort(key=lambda m: rank.get(m, 10**9))
    return consistent, others


def _resolve_members(docs, kept, members):
    """把成员串映射到 (di, oi, path, name) 定义单元。"""
    by_path = {}
    for di, doc in enumerate(docs):
        by_path.setdefault(doc.get("relative_path") or "", []).append((di, doc))
    out = []
    seen = set()
    for m in members:
        try:
            path, start, end, name = parse_member(m)
        except Exception:
            continue
        for di, doc in by_path.get(path, ()):
            for oi, o in enumerate(doc.get("occurrences") or []):
                if not ((o.get("symbol_roles") or 0) & 1):
                    continue
                d = split_sym(o.get("symbol") or "")
                if not d or not is_unit_desc(d) or short_name(d) != name:
                    continue
                er = o.get("enclosing_range") or o.get("range")
                s0, e0 = range_lines(er)
                if s0 + 1 == start and e0 + 1 == end:
                    key = (path, name, start, end)
                    if key not in seen:
                        seen.add(key)
                        out.append((di, oi, path, name))
    return out


def run(repo, index_path=None, samples=10, seed=0, log=None, labels_path=None):
    repo = os.path.abspath(os.path.expanduser(repo))
    index_path = index_path or os.path.join(repo, ".divergence", "work",
                                            "10-index", "index.scip")
    if not os.path.isfile(index_path):
        raise RuntimeError("找不到索引：%s（先跑 dv scan）" % index_path)
    cfg = config_mod.load(repo)
    st = settings_mod.resolve(cfg)
    docs = list(indexfile.iter_documents(index_path))
    rng = random.Random(seed)
    consistent_members, other_members = [], []
    preferred, fallback = [], []
    if labels_path:
        consistent_members, other_members = _load_member_pool(repo, labels_path)
        preferred = _resolve_members(docs, cfg.kept, consistent_members)
        fallback = _resolve_members(docs, cfg.kept, other_members)
        units = preferred + [u for u in fallback if u not in preferred]
    else:
        units = _pick_units(docs, cfg.kept)
    # 优先选「既有数字字面量又有比较/布尔运算」的单元，保证 const/branch 变异有效
    def _eligible(items):
        out = []
        for item in items:
            di, oi, path, _name = item
            er = docs[di]["occurrences"][oi].get("enclosing_range") \
                or docs[di]["occurrences"][oi].get("range")
            s0, e0 = range_lines(er)
            lines = (read_lines(repo, path) or [])[s0:e0 + 1]
            from divergence.bench import _new_literal
            has_num = _new_literal(lines) != list(lines)
            _mut, has_branch = _mutate_branch(lines)
            if has_num and has_branch:
                out.append(item)
        return out

    pref_eligible = _eligible(preferred)
    fall_eligible = _eligible(fallback)
    all_eligible = _eligible(units)
    # 注入点：真实 fieldset 小组成员按候选排名取前 N（preferred consistent 也按排名排在前面）
    chosen = list(fall_eligible[:int(samples)])
    if len(chosen) < int(samples):
        for item in pref_eligible:
            if item not in chosen:
                chosen.append(item)
            if len(chosen) >= int(samples):
                break
    if len(chosen) < int(samples) and not preferred and not fallback:
        pool = all_eligible if len(all_eligible) >= int(samples) else all_eligible + [
            u for u in units if u not in all_eligible]
        chosen = rng.sample(pool, min(int(samples), len(pool))) if pool else []
    eligible = all_eligible
    records = []
    t0 = time.time()
    for i, (di, oi, path, name) in enumerate(chosen):
        for v in SYNTH_VARIANTS:
            clone_path = "src/synth_clones/clone_%03d_%s.ts" % (i, v)
            clone_name = name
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
    errors = {}
    for k in ks:
        def _split(rows, k=k):
            not_cand = sum(1 for r in rows if r["rank"] is None)
            low = sum(1 for r in rows if r["rank"] is not None and r["rank"] > k)
            return {"not_candidate": not_cand, "ranked_low": low,
                    "hit": sum(1 for r in rows if r["rank"] is not None and r["rank"] <= k)}
        errors[str(k)] = _split(records)
        errors[str(k)]["by_variant"] = {
            v: _split([r for r in records if r["variant"] == v])
            for v in SYNTH_VARIANTS}
    return {
        "repo": os.path.basename(repo),
        "seed": seed, "samples": len(chosen), "variants": list(SYNTH_VARIANTS),
        "pool": {"consistent_members": len(consistent_members),
                 "preferred_units": len(preferred), "fallback_units": len(fallback),
                 "eligible_units": len(eligible)},
        "planted": len(records),
        "mutated": {v: sum(1 for r in records if r["variant"] == v and r["mutated"])
                    for v in SYNTH_VARIANTS},
        "recall_at": recall,
        "error_analysis": errors,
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
    ap.add_argument("--labels", help="labels.jsonl（优先用 consistent 成员作注入点）")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        doc = run(args.repo, args.index or None, samples=args.samples, seed=args.seed,
                  labels_path=args.labels)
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
