"""两期快照对比（只比「分叉」这一件事）。

配对规则：

1. 稳定身份 `key` 相同 → 同一组（成员顺序、行号变化不影响 key；key 只由成员
   「文件:名字」决定）。
2. 剩下没配上的，成员重叠 ≥50% 再配一次，记「成员变化」。
3. 还没配上的：只在 B 里 → 新增；只在 A 里 → 消失。

可比性：schema_version、adapter、口径指纹（层 + 源码口径 + 层参数）一致才可比；
adapter 版本不同只提示，不阻断（分叉身份与版本无关）。
"""
from .model import member_key, overlap_ratio
from .protocol import STATUS_ACTION, STATUS_UNJUDGED, STATUSES

OVERLAP_MIN = 0.5


def comparability(meta_a, meta_b):
    """返回 (comparable, warnings)。"""
    warnings = []
    hard = []
    if meta_a.get("schema_version") != meta_b.get("schema_version"):
        hard.append("schema_version 不同（%s vs %s）" % (meta_a.get("schema_version"),
                                                        meta_b.get("schema_version")))
    if (meta_a.get("adapter") or "") != (meta_b.get("adapter") or ""):
        hard.append("adapter 不同（%s vs %s）" % (meta_a.get("adapter"), meta_b.get("adapter")))
    if (meta_a.get("fingerprint") or "") != (meta_b.get("fingerprint") or ""):
        hard.append("扫描口径不同（层/源码口径/层参数变过）")
    if (meta_a.get("adapter_version") or "") != (meta_b.get("adapter_version") or ""):
        warnings.append("adapter 版本不同（%s vs %s）" % (meta_a.get("adapter_version"),
                                                         meta_b.get("adapter_version")))
    return (not hard), hard + warnings


def _keys(fork):
    return {member_key(m) for m in fork.get("members") or []}


def _brief(fork):
    ai = fork.get("ai") or {}
    human = fork.get("human") or {}
    state = fork.get("state") or STATUS_UNJUDGED
    return {
        "key": fork.get("key") or "",
        "cid": fork.get("cid") or "",
        "state": state,
        "title": ai.get("title") or "",
        "severity": (human.get("severity") or ai.get("severity") or ""),
        "layers": fork.get("layers") or [],
        "members": fork.get("members") or [],
    }


def diff_forks(forks_a, forks_b):
    """两期分叉列表 -> 对比结果 dict。"""
    a_by_key = {f["key"]: f for f in forks_a if f.get("key")}
    b_by_key = {f["key"]: f for f in forks_b if f.get("key")}
    matched = []
    used_a = set()
    used_b = set()

    for key in sorted(set(a_by_key) & set(b_by_key)):
        matched.append({"a": a_by_key[key], "b": b_by_key[key], "kind": "same"})
        used_a.add(key)
        used_b.add(key)

    left_a = [f for f in forks_a if f.get("key") not in used_a]
    left_b = [f for f in forks_b if f.get("key") not in used_b]
    # 按重叠率贪心配对
    pairs = []
    for fa in left_a:
        ka = _keys(fa)
        for fb in left_b:
            r = overlap_ratio(ka, _keys(fb))
            if r >= OVERLAP_MIN:
                pairs.append((r, fa, fb))
    pairs.sort(key=lambda x: (-x[0], x[1].get("key") or "", x[2].get("key") or ""))
    paired_a, paired_b = set(), set()
    changed = []
    for r, fa, fb in pairs:
        ia, ib = id(fa), id(fb)
        if ia in paired_a or ib in paired_b:
            continue
        paired_a.add(ia)
        paired_b.add(ib)
        changed.append({"a": fa, "b": fb, "kind": "changed", "overlap": round(r, 3)})

    new = [f for f in left_b if id(f) not in paired_b]
    vanished = [f for f in left_a if id(f) not in paired_a]

    transitions = {}
    for m in matched + changed:
        sa, sb = m["a"].get("state"), m["b"].get("state")
        transitions.setdefault("%s→%s" % (sa, sb), 0)
        transitions["%s→%s" % (sa, sb)] += 1

    counts_a = _state_counts(forks_a)
    counts_b = _state_counts(forks_b)
    return {
        "counts_a": counts_a,
        "counts_b": counts_b,
        "unchanged": [_brief(m["a"]) for m in matched if m["a"].get("state") == m["b"].get("state")],
        "transitioned": [dict(_brief(m["b"]), from_state=m["a"].get("state"))
                         for m in matched if m["a"].get("state") != m["b"].get("state")],
        "changed": [dict(_brief(m["b"]), from_state=m["a"].get("state"),
                         overlap=m["overlap"]) for m in changed],
        "new": [_brief(f) for f in new],
        "vanished": [_brief(f) for f in vanished],
        "transitions": transitions,
    }


def _state_counts(forks):
    out = {}
    for f in forks:
        state = f.get("state") or STATUS_UNJUDGED
        out[state] = out.get(state, 0) + 1
    return {k: out.get(k, 0) for k in STATUSES if out.get(k, 0)}


def has_action(result):
    """对比结果里有没有需要处理的变化（CI 用它定退出码）。

    新增 / 成员变化 / 状态迁入「要处理」都算；光消失不算（可能是修了，也可能是删了）。
    """
    for key in ("new", "changed", "transitioned"):
        if any(x.get("state") == STATUS_ACTION for x in result.get(key) or []):
            return True
    return False


def render_text(a_name, b_name, result, warnings):
    lines = ["对比 %s → %s" % (a_name, b_name)]
    if warnings:
        lines.append("")
        lines.append("口径提示：")
        for w in warnings:
            lines.append("  - %s" % w)
    ca, cb = result["counts_a"], result["counts_b"]
    lines.append("")
    lines.append("两期总量")
    for s in STATUSES:
        if ca.get(s, 0) or cb.get(s, 0):
            lines.append("  %-4s %d → %d" % (s, ca.get(s, 0), cb.get(s, 0)))
    lines.append("")
    lines.append("新增 %d · 消失 %d · 成员变化 %d · 状态变化 %d"
                 % (len(result["new"]), len(result["vanished"]),
                    len(result["changed"]), len(result["transitioned"])))
    sections = (
        ("新增", result["new"]),
        ("消失", result["vanished"]),
        ("成员变化", result["changed"]),
        ("状态变化", result["transitioned"]),
    )
    for title, rows in sections:
        if not rows:
            continue
        lines.append("")
        lines.append("## %s" % title)
        for x in rows:
            extra = ""
            if title == "状态变化":
                extra = " (%s → %s)" % (x.get("from_state"), x.get("state"))
            elif title == "成员变化":
                extra = " (重叠 %.0f%%, 原状态 %s)" % ((x.get("overlap") or 0) * 100,
                                                   x.get("from_state"))
            lines.append("  - [%s]%s %s  %s" % (x["state"], extra, x.get("title") or "(无标题)",
                                                x["key"]))
            for m in x["members"][:6]:
                lines.append("      %s" % m)
            if len(x["members"]) > 6:
                lines.append("      … 共 %d 个成员" % len(x["members"]))
    return "\n".join(lines)
