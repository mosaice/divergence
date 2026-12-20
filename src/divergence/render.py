"""报告渲染：同一份快照 -> text / md / json。"""
import json

from .protocol import STATUS_UNJUDGED, STATUSES

STATUS_ORDER = {s: i for i, s in enumerate(STATUSES)}


def _order(fork):
    return (STATUS_ORDER.get(fork.get("state"), 9), fork.get("key") or "")


def _counts(forks):
    out = {}
    for f in forks:
        s = f.get("state") or STATUS_UNJUDGED
        out[s] = out.get(s, 0) + 1
    return {k: out.get(k, 0) for k in STATUSES if out.get(k, 0)}


def _entry_lines(fork, indent="  "):
    ai = fork.get("ai") or {}
    human = fork.get("human") or {}
    title = ai.get("title") or ai.get("fact") or "(无标题)"
    lines = ["%s- [%s] %s  %s" % (indent, fork.get("state"), title, fork.get("key"))]
    if ai.get("impact"):
        lines.append("%s    impact: %s" % (indent, ai["impact"]))
    if human.get("note"):
        lines.append("%s    人工备注: %s" % (indent, human["note"]))
    for dp in ai.get("diff_points") or []:
        a, b = dp.get("a") or {}, dp.get("b") or {}
        lines.append("%s    差异: %s → %s=%s / %s=%s" % (
            indent, dp.get("when"), a.get("ref"), a.get("result"), b.get("ref"), b.get("result")))
    members = fork.get("members") or []
    for m in members[:6]:
        lines.append("%s    %s" % (indent, m))
    if len(members) > 6:
        lines.append("%s    … 共 %d 个成员" % (indent, len(members)))
    return lines


def snapshot_text(snapshot, forks):
    meta = snapshot or {}
    lines = []
    name = meta.get("name") or "?(未存档)"
    lines.append("快照 %s" % name)
    if meta.get("commit_short"):
        lines.append("提交 %s  %s" % (meta["commit_short"], meta.get("commit_subject") or ""))
    lines.append("适配器 %s  %s" % (meta.get("adapter") or "-", meta.get("adapter_version") or ""))
    counts = _counts(forks)
    lines.append("候选 %d：%s" % (len(forks), " / ".join("%s %d" % (k, v) for k, v in counts.items())))
    ordered = sorted(forks, key=_order)
    for status in STATUSES:
        rows = [f for f in ordered if f.get("state") == status]
        if not rows:
            continue
        lines.append("")
        lines.append("## %s（%d）" % (status, len(rows)))
        for f in rows:
            lines.extend(_entry_lines(f))
    return "\n".join(lines)


def _esc(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def snapshot_md(snapshot, forks):
    meta = snapshot or {}
    lines = ["# 分叉扫描报告 %s" % (meta.get("name") or "")]
    lines.append("")
    if meta.get("commit_short"):
        lines.append("- 提交：`%s` %s" % (meta["commit_short"], meta.get("commit_subject") or ""))
    lines.append("- 适配器：`%s` %s" % (meta.get("adapter") or "-", meta.get("adapter_version") or ""))
    counts = _counts(forks)
    lines.append("- 候选：%d（%s）" % (len(forks), " / ".join("%s %d" % (k, v) for k, v in counts.items())))
    lines.append("- 口径指纹：`%s`" % (meta.get("fingerprint") or ""))
    ordered = sorted(forks, key=_order)
    for status in STATUSES:
        rows = [f for f in ordered if f.get("state") == status]
        if not rows:
            continue
        lines.append("")
        lines.append("## %s（%d）" % (status, len(rows)))
        for f in rows:
            ai = f.get("ai") or {}
            human = f.get("human") or {}
            title = ai.get("title") or ai.get("fact") or "(无标题)"
            sev = human.get("severity") or ai.get("severity") or ""
            lines.append("")
            lines.append("### %s%s" % (_esc(title), (" · %s" % sev) if sev else ""))
            lines.append("")
            lines.append("- key: `%s` · layers: %s · score: %s" % (
                f.get("key"), ",".join(f.get("layers") or []), f.get("score")))
            if ai.get("fact"):
                lines.append("- fact: %s" % _esc(ai["fact"]))
            if ai.get("impact"):
                lines.append("- impact: %s" % _esc(ai["impact"]))
            if human.get("note"):
                lines.append("- 人工备注: %s" % _esc(human["note"]))
            for dp in ai.get("diff_points") or []:
                a, b = dp.get("a") or {}, dp.get("b") or {}
                lines.append("- 差异：%s → `%s`=%s / `%s`=%s" % (
                    _esc(dp.get("when")), a.get("ref"), a.get("result"),
                    b.get("ref"), b.get("result")))
            for m in f.get("members") or []:
                lines.append("- `%s`" % m)
    return "\n".join(lines)


def snapshot_json(snapshot, forks):
    return json.dumps({"snapshot": snapshot or {}, "forks": forks},
                      ensure_ascii=False, indent=1, sort_keys=True)
