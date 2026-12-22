#!/usr/bin/env python3
"""对比两个独立标注者的结果：一致率、kappa、混淆矩阵、分歧列表、各仓分布。"""
import collections
import json
import sys

SAMPLE = "/tmp/dv-double/sample.jsonl"
A = "/tmp/dv-double/worker-a.jsonl"
B = "/tmp/dv-double/worker-b.jsonl"
LABELS = ("inconsistent", "consistent", "not_fork", "unsure")


def load_jsonl(path):
    rows = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except ValueError:
                pass
    return rows


def kappa(a, b, labels):
    n = len(a)
    if n == 0:
        return None
    po = sum(1 for x, y in zip(a, b) if x == y) / float(n)
    pe = 0.0
    for lab in labels:
        pa = sum(1 for x in a if x == lab) / float(n)
        pb = sum(1 for y in b if y == lab) / float(n)
        pe += pa * pb
    return (po - pe) / (1.0 - pe) if pe < 1.0 else 0.0


def main():
    sample = [json.loads(l) for l in open(SAMPLE, encoding="utf-8") if l.strip()]
    by_key = {}
    for r in load_jsonl(A):
        by_key.setdefault("a", {})[r.get("key") or (r.get("repo"), r.get("cid"))] = r
    for r in load_jsonl(B):
        by_key.setdefault("b", {})[r.get("key") or (r.get("repo"), r.get("cid"))] = r
    a_map = by_key.get("a", {})
    b_map = by_key.get("b", {})
    rows = []
    for i, item in enumerate(sample):
        k = item.get("key") or (item.get("repo"), item.get("cid"))
        ra = a_map.get(k) or a_map.get(item.get("cid"))
        rb = b_map.get(k) or b_map.get(item.get("cid"))
        la = (ra or {}).get("label", "MISSING")
        lb = (rb or {}).get("label", "MISSING")
        rows.append((i, item, la, lb, (ra or {}).get("note", ""), (rb or {}).get("note", "")))
    print("sample=%d  A_labels=%d  B_labels=%d" % (len(sample), len(a_map), len(b_map)))
    la = [r[2] for r in rows if r[2] in LABELS]
    lb = [r[3] for r in rows if r[3] in LABELS]
    print("A dist:", dict(collections.Counter(r[2] for r in rows)))
    print("B dist:", dict(collections.Counter(r[3] for r in rows)))
    both = [(r[2], r[3]) for r in rows if r[2] in LABELS and r[3] in LABELS]
    if both:
        agree = sum(1 for x, y in both if x == y)
        print("both=%d agree=%d (%.1f%%) kappa=%.3f" % (
            len(both), agree, 100.0 * agree / len(both),
            kappa([x for x, _ in both], [y for _, y in both], LABELS)))
        cm = collections.Counter(both)
        for k in sorted(cm):
            print("  %s / %s : %d" % (k[0], k[1], cm[k]))
    print("\ndisagreements:")
    for i, item, x, y, na, nb in rows:
        if x != y:
            print("  #%d %s %s  A=%s  B=%s" % (i, item.get("repo"), item.get("cid"), x, y))
            print("     A_note:", na[:160])
            print("     B_note:", nb[:160])
    # per-repo
    print("\nper-repo distribution:")
    repo_rows = collections.defaultdict(list)
    for r in rows:
        repo_rows[r[1].get("repo")].append(r)
    for repo, rs in sorted(repo_rows.items()):
        ca = collections.Counter(r[2] for r in rs)
        cb = collections.Counter(r[3] for r in rs)
        print("  %-9s n=%2d  A=%s  B=%s" % (repo, len(rs), dict(ca), dict(cb)))


if __name__ == "__main__":
    main()
