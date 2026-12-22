"""两期快照对比（只比「分叉」这一件事）。

配对规则：
1. 稳定身份 `key` 相同 → 同一组；
2. 剩下没配上的，成员重叠 ≥ `match_overlap_min`（默认 0.5，`PARAMS` 声明）再配一次，
   记「成员变化」；
3. 还没配上的：只在 B → 新增；只在 A → 消失。

可比性：`versions.candidates` / `versions.snapshot`、`adapter`、`fingerprint`
（算法版本+参数+impl_sha、源码口径、bundle 参数）必须一致；算法同版本但 `impl_sha`
不同 = 实现改了没升版本 → 明确判不可比。`adapter_version` 不同只提示。
`match_overlap_min` 是**对比时的参数**，记进输出，不影响候选身份。
"""
from .model import member_key, overlap_ratio
from .params import Spec
from .protocol import STATUS_ACTION, STATUS_UNJUDGED, STATUSES, count_states

PARAMS = {
    "match_overlap_min": Spec(float, 0.5, min=0.0, max=1.0,
                              doc="对比时，剩余未按 key 配上的两组按成员重叠率再配对的阈值"),
}


def _algo_list(meta):
    algos = meta.get("algorithms") or {}
    out = []
    for layer in algos.get("layers") or []:
        out.append(("layer", layer.get("name"), layer.get("version"),
                    layer.get("params") or {}, layer.get("impl_sha") or ""))
    merge = algos.get("merge")
    if isinstance(merge, dict) and merge.get("name"):
        out.append(("merge", merge.get("name"), merge.get("version"),
                    merge.get("params") or {}, merge.get("impl_sha") or ""))
    return out


def comparability(meta_a, meta_b):
    """返回 (comparable, notes)；notes 里先硬原因，后提示。"""
    reasons = []
    warnings = []
    for label, meta in (("A", meta_a), ("B", meta_b)):
        versions = meta.get("versions")
        if not isinstance(versions, dict) or "candidates" not in versions \
                or "snapshot" not in versions:
            reasons.append("%s 快照缺少 versions（格式不兼容）" % label)
    va = meta_a.get("versions") or {}
    vb = meta_b.get("versions") or {}
    for key in ("candidates", "snapshot"):
        if va.get(key) != vb.get(key):
            reasons.append("versions.%s 不同（%s vs %s）" % (key, va.get(key), vb.get(key)))
    if (meta_a.get("adapter") or "") != (meta_b.get("adapter") or ""):
        reasons.append("adapter 不同（%s vs %s）" % (meta_a.get("adapter"), meta_b.get("adapter")))
    if (meta_a.get("fingerprint") or "") != (meta_b.get("fingerprint") or ""):
        reasons.append("口径指纹不同（%s vs %s）：算法版本/参数/实现、源码口径或 bundle 参数变过"
                       % (meta_a.get("fingerprint"), meta_b.get("fingerprint")))

    ma = {}
    for k, n, v, p, s in _algo_list(meta_a):
        ma.setdefault((k, n), []).append((v, p, s))
    mb = {}
    for k, n, v, p, s in _algo_list(meta_b):
        mb.setdefault((k, n), []).append((v, p, s))
    for kind, name in sorted(set(ma) | set(mb)):
        la = ma.get((kind, name)) or []
        lb = mb.get((kind, name)) or []
        if not la or not lb:
            reasons.append("算法 %s:%s 只在其中一期出现" % (kind, name))
            continue
        if len(la) != len(lb):
            reasons.append("算法 %s:%s 出现次数不同（%d vs %d）" % (kind, name, len(la), len(lb)))
        for (v1, p1, s1), (v2, p2, s2) in zip(la, lb):
            if v1 != v2:
                reasons.append("算法 %s:%s 版本不同（%s vs %s）" % (kind, name, v1, v2))
            else:
                if s1 != s2:
                    reasons.append("算法 %s:%s@%s 同版本实现已变（impl_sha %s → %s；忘了升 VERSION？）"
                                   % (kind, name, v1, s1, s2))
                if p1 != p2:
                    diffs = ["%s: %r → %r" % (k, p1.get(k), p2.get(k))
                             for k in sorted(set(p1) | set(p2)) if p1.get(k) != p2.get(k)]
                    reasons.append("算法 %s:%s@%s 参数不同（%s）" % (kind, name, v1, "; ".join(diffs)))

    if (meta_a.get("adapter_version") or "") != (meta_b.get("adapter_version") or ""):
        warnings.append("adapter 版本不同（%s vs %s）"
                        % (meta_a.get("adapter_version"), meta_b.get("adapter_version")))
    ja = meta_a.get("judge") or {}
    jb = meta_b.get("judge") or {}
    if (ja.get("prompt_sha") or "") != (jb.get("prompt_sha") or ""):
        warnings.append("judge prompt_sha 不同（%s vs %s）：候选可比，但 AI 判定来自不同冻结 prompt"
                        % (ja.get("prompt_sha") or "-", jb.get("prompt_sha") or "-"))
    if sorted(ja.get("models") or []) != sorted(jb.get("models") or []):
        warnings.append("judge model 不同（%s vs %s）：候选可比，AI 判定不可直接比较"
                        % (",".join(ja.get("models") or []) or "-",
                           ",".join(jb.get("models") or []) or "-"))
    # 去重保序
    seen = set()
    notes = []
    for n in reasons + warnings:
        if n not in seen:
            seen.add(n)
            notes.append(n)
    return (not reasons), notes


def _keys(fork):
    return {member_key(m) for m in fork.get("members") or []}


def _brief(fork):
    ai = fork.get("ai") or {}
    human = fork.get("human") or {}
    state = fork.get("state") or STATUS_UNJUDGED
    out = {
        "key": fork.get("key") or "",
        "cid": fork.get("cid") or "",
        "state": state,
        "title": ai.get("title") or "",
        "severity": (human.get("severity") or ai.get("severity") or ""),
        "layers": fork.get("layers") or [],
        "members": fork.get("members") or [],
    }
    if fork.get("sources"):
        out["sources"] = fork["sources"]
    return out


def diff_forks(forks_a, forks_b, match_overlap_min=0.5):
    """两期分叉列表 -> 对比结果 dict（含本次使用的 match_overlap_min）。"""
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
    pairs = []
    for fa in left_a:
        ka = _keys(fa)
        for fb in left_b:
            r = overlap_ratio(ka, _keys(fb))
            if r >= match_overlap_min:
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
        sa = m["a"].get("state") or STATUS_UNJUDGED
        sb = m["b"].get("state") or STATUS_UNJUDGED
        label = "%s→%s" % (sa, sb)
        transitions[label] = transitions.get(label, 0) + 1

    counts_a = count_states(forks_a)
    counts_b = count_states(forks_b)
    return {
        "match_overlap_min": match_overlap_min,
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


def has_action(result):
    """新增 / 成员变化 / 状态迁入「要处理」都算；光消失不算。"""
    for key in ("new", "changed", "transitioned"):
        if any(x.get("state") == STATUS_ACTION for x in result.get(key) or []):
            return True
    return False


def render_text(a_name, b_name, result, warnings):
    lines = ["对比 %s → %s" % (a_name, b_name)]
    if result.get("match_overlap_min") not in (None, 0.5):
        lines.append("配对阈值 match_overlap_min = %s" % result["match_overlap_min"])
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
