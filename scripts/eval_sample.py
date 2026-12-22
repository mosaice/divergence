#!/usr/bin/env python3
"""从快照做分层抽样，生成 labels.jsonl 骨架（供 `dv eval` 使用）。

分层维度：layer 类别（both / fieldset-only / samename-only / other）× score 桶 ×
size 桶 × same_file；按层轮转抽样，尽量覆盖每个非空层；固定 seed 可复现。
"""
import argparse
import json
import os
import random
import sys

import _repo  # noqa: E402
from divergence import store  # noqa: E402
from divergence.eval import (_layer_class, _same_file_bucket, _score_bucket,
                             _size_bucket)  # noqa: E402
from divergence.layout import Layout  # noqa: E402


def _stratum(fork):
    return "|".join((_layer_class(fork), _score_bucket(fork.get("score")),
                     _size_bucket(fork), _same_file_bucket(fork)))


def sample(forks, total=120, seed=0, include_top=0):
    """返回 [(fork, stratum)]；固定 seed、分层轮转，优先覆盖所有非空层。"""
    chosen = []
    seen = set()
    for f in (forks or [])[:max(0, include_top)]:
        chosen.append((f, _stratum(f)))
        seen.add(f.get("key"))
    buckets = {}
    for f in forks or []:
        if f.get("key") in seen:
            continue
        buckets.setdefault(_stratum(f), []).append(f)
    rng = random.Random(seed)
    for k in sorted(buckets):
        rng.shuffle(buckets[k])
    keys = sorted(buckets)
    idx = {k: 0 for k in keys}
    remaining = max(0, int(total) - len(chosen))
    while remaining > 0:
        progressed = False
        for k in keys:
            if remaining <= 0:
                break
            if idx[k] >= len(buckets[k]):
                continue
            f = buckets[k][idx[k]]
            idx[k] += 1
            chosen.append((f, k))
            remaining -= 1
            progressed = True
        if not progressed:
            break
    return chosen


def _skeleton_row(fork, stratum):
    extra = fork.get("extra") or {}
    return {
        "key": fork.get("key") or "",
        "cid": fork.get("cid") or "",
        "layers": fork.get("layers") or [],
        "score": fork.get("score"),
        "size": len(fork.get("members") or []),
        "members": fork.get("members") or [],
        "stratum": stratum,
        "same_file": _same_file_bucket(fork) == "same_file",
        "origin": "unknown",
        "member_commits": [],
        "label": None,
        "note": "",
    }


def main(argv=None):
    ap = argparse.ArgumentParser(prog="eval_sample.py",
                                 description="快照候选分层抽样 → labels.jsonl 骨架")
    ap.add_argument("--repo", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--snapshot", help="快照名（默认最新一期）")
    ap.add_argument("--total", type=int, default=120, help="抽样总数（不含 --include-top）")
    ap.add_argument("--include-top", type=int, default=0, help="额外纳入排序前 N 条")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--skeleton", help="已有 labels.jsonl 骨架（复制 origin/member_commits）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    repo = os.path.abspath(os.path.expanduser(args.repo))
    layout = Layout(repo)
    try:
        entry = store.resolve_snapshot(layout, args.snapshot)
    except KeyError as exc:
        sys.stderr.write("eval_sample: %s\n" % (exc.args[0] if exc.args else exc))
        return 2
    _meta, forks = store.load_snapshot(layout, entry["name"])
    picked = sample(forks, total=args.total, seed=args.seed,
                    include_top=args.include_top)
    old = {}
    if args.skeleton and os.path.isfile(args.skeleton):
        with open(args.skeleton, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    if row.get("key"):
                        old[row["key"]] = row
    rows = []
    for fork, stratum in picked:
        row = _skeleton_row(fork, stratum)
        prev = old.get(row["key"]) or {}
        if prev.get("origin"):
            row["origin"] = prev["origin"]
        if prev.get("member_commits"):
            row["member_commits"] = prev["member_commits"]
        if prev.get("label") in ("inconsistent", "consistent", "not_fork"):
            row["label"] = prev["label"]
            row["note"] = prev.get("note") or ""
        rows.append(row)
    out = os.path.abspath(os.path.expanduser(args.out))
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    counts = {}
    for row in rows:
        counts[row["stratum"]] = counts.get(row["stratum"], 0) + 1
    summary = {"snapshot": entry["name"], "total": len(rows),
               "strata": dict(sorted(counts.items())), "out": out}
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=1, sort_keys=True))
    else:
        print("eval_sample: %s 抽 %d 条（%d 层） -> %s"
              % (entry["name"], len(rows), len(counts), out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
