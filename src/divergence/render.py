"""报告渲染：同一份快照 -> text / md / json。"""
import json

from .protocol import (STATUS_ACTION, STATUS_CONSISTENT, STATUS_NOT_FORK,
                       STATUS_PENDING, STATUS_UNJUDGED, STATUSES, count_states)

STATUS_ORDER = {s: i for i, s in enumerate(STATUSES)}


def _order(fork):
    return (STATUS_ORDER.get(fork.get("state"), 9), fork.get("key") or "")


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
    counts = count_states(forks)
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
    return (str(text).replace("\r", " ").replace("\n", " ")
            .replace("|", "\\|").replace("`", "\\`")
            .replace("<", "&lt;").replace(">", "&gt;"))


def snapshot_md(snapshot, forks):
    meta = snapshot or {}
    lines = ["# 分叉扫描报告 %s" % _esc(meta.get("name") or "")]
    lines.append("")
    if meta.get("commit_short"):
        lines.append("- 提交：`%s` %s" % (_esc(meta["commit_short"]), _esc(meta.get("commit_subject") or "")))
    lines.append("- 适配器：`%s` %s" % (_esc(meta.get("adapter") or "-"), _esc(meta.get("adapter_version") or "")))
    counts = count_states(forks)
    lines.append("- 候选：%d（%s）" % (len(forks), " / ".join("%s %d" % (k, v) for k, v in counts.items())))
    lines.append("- 口径指纹：`%s`" % _esc(meta.get("fingerprint") or ""))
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
            lines.append("### %s%s" % (_esc(title), (" · %s" % _esc(sev)) if sev else ""))
            lines.append("")
            lines.append("- key: `%s` · layers: %s · score: %s" % (
                _esc(f.get("key")), _esc(",".join(f.get("layers") or [])), f.get("score")))
            if ai.get("fact"):
                lines.append("- fact: %s" % _esc(ai["fact"]))
            if ai.get("impact"):
                lines.append("- impact: %s" % _esc(ai["impact"]))
            if human.get("note"):
                lines.append("- 人工备注: %s" % _esc(human["note"]))
            for dp in ai.get("diff_points") or []:
                a, b = dp.get("a") or {}, dp.get("b") or {}
                lines.append("- 差异：%s → `%s`=%s / `%s`=%s" % (
                    _esc(dp.get("when")), _esc(a.get("ref")), _esc(a.get("result")),
                    _esc(b.get("ref")), _esc(b.get("result"))))
            for m in f.get("members") or []:
                lines.append("- `%s`" % _esc(m))
    return "\n".join(lines)


def snapshot_json(snapshot, forks, extra=None):
    doc = {"snapshot": snapshot or {}, "forks": forks}
    if extra:
        doc.update(extra)
    return json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True)


PR_AUDIT_MARKER = "<!-- divergence-pr-audit -->"
PR_UNJUDGED_TOP = 8


def _compact_members(members, limit=2):
    items = list(members or [])
    if not items:
        return "-"
    head = ["`%s`" % _esc(m) for m in items[:limit]]
    if len(items) > limit:
        head.append("(+%d)" % (len(items) - limit))
    return "<br>".join(head)


def _unjudged_table(rows, touched_map):
    lines = [
        "| key | 分数 | 本次改动 | 仓库其它副本 | 命中线索 |",
        "|---|---:|---|---|---|",
    ]
    for f in rows:
        key = f.get("key") or ""
        score = "%.2f" % f["score"] if isinstance(f.get("score"), (int, float)) else "-"
        members = list(f.get("members") or [])
        touched = set(touched_map.get(key) or ())
        if touched:
            cur_m = [m for m in members if m in touched]
            other_m = [m for m in members if m not in touched]
        else:
            cur_m = []
            other_m = members
        ev = _esc(f.get("evidence") or "-")
        if len(ev) > 64:
            ev = ev[:61] + "…"
        lines.append("| `%s` | %s | %s | %s | %s |" % (
            _esc(key), score,
            _compact_members(cur_m) if cur_m else "-",
            _compact_members(other_m),
            ev,
        ))
    return lines


def _pr_bucket(fork, base_entry):
    state = fork.get("state") or STATUS_UNJUDGED
    kind = (base_entry or {}).get("kind") or ""
    if state == STATUS_ACTION:
        if not base_entry or kind in ("new", "regressed"):
            return 0  # 高优先：无基线要处理，或基线新增/恶化
        return 1      # 存量要处理
    if state == STATUS_PENDING:
        return 2
    if state == STATUS_CONSISTENT:
        return 3
    return 4


def _pr_badge(fork, base_entry):
    state = fork.get("state") or STATUS_UNJUDGED
    if not base_entry:
        return ""
    kind = base_entry.get("kind") or ""
    prev = base_entry.get("prev_state") or ""
    if kind == "new":
        return "新增"
    if kind == "regressed":
        return "%s → %s" % (prev, state)
    if kind == "changed":
        return "%s → %s" % (prev, state)
    return "存量"


def _pr_score_key(fork):
    sc = fork.get("score")
    val = float(sc) if isinstance(sc, (int, float)) else 0.0
    return (-val, fork.get("key") or "")


def pr_md(snapshot, forks, baseline_info=None, touched_by_key=None,
          total_candidates=None, scope_label=None):
    """渲染适合贴在 PR 上的紧凑一致性审计评论（含固定 sticky 锚点）。

    双模式自适配：
    - 无模型 / 仅扫描线索（active 全部为「未判断」）：按分数降序输出单张紧凑表格，
      前 PR_UNJUDGED_TOP 组直接展示，其余低分组与后续动作各收进一个折叠块；
    - 已判断（至少 1 组已有 AI 或人工结论）：高优先/需关注卡片 + 混入的未判断紧凑表 +
      文末统一折叠的排雷命令。
    """
    meta = snapshot or {}
    rows = list(forks or [])
    muted_human = [f for f in rows if f.get("state") == STATUS_NOT_FORK and f.get("human")]
    muted_ai = [f for f in rows if f.get("state") == STATUS_NOT_FORK and not f.get("human")]
    active = [f for f in rows if f.get("state") != STATUS_NOT_FORK]
    base_map = (baseline_info or {}).get("by_key") or {}
    touched_map = touched_by_key or {}
    unjudged = sorted([f for f in active if (f.get("state") or STATUS_UNJUDGED) == STATUS_UNJUDGED],
                      key=_pr_score_key)
    judged = [f for f in active if (f.get("state") or STATUS_UNJUDGED) != STATUS_UNJUDGED]
    scan_only = bool(active) and not judged

    lines = [PR_AUDIT_MARKER, "## divergence PR 一致性审计", ""]
    summary = []
    if active:
        summary.append("模式：仅扫描线索（未启用 judge 模型）" if scan_only else "模式：已判断")
    if scope_label:
        summary.append("范围：`%s`" % _esc(scope_label))
    if total_candidates is not None:
        summary.append("命中 **%d** / %d 组候选" % (len(rows), total_candidates))
    else:
        summary.append("命中 **%d** 组候选" % len(rows))
    counts = count_states(active)
    if counts and not scan_only:
        summary.append(" / ".join("%s %d" % (k, v) for k, v in counts.items()))
    muted_total = len(muted_human) + len(muted_ai)
    if muted_total:
        summary.append("已静音非分叉 %d（人工 %d / AI %d）"
                       % (muted_total, len(muted_human), len(muted_ai)))
    lines.append(" · ".join(summary))

    if baseline_info:
        comp = baseline_info.get("comparable")
        bname = baseline_info.get("name") or ""
        if comp:
            lines.append("- 基线：`%s`（口径可比）" % _esc(bname))
        else:
            lines.append("- 基线：`%s`（口径不可比，仅作参考）" % _esc(bname))

    if not active:
        lines.append("")
        if muted_total:
            lines.append("本次改动命中的候选均已标记为「非分叉」，无需处理。")
        else:
            lines.append("本次改动未命中跨文件候选组。")
        return "\n".join(lines)

    if scan_only:
        top = unjudged[:PR_UNJUDGED_TOP]
        rest = unjudged[PR_UNJUDGED_TOP:]
        lines.append("")
        lines.append("### 🟡 跨文件核对线索（前 %d 组，按分数降序）" % len(top))
        lines.append("")
        lines.extend(_unjudged_table(top, touched_map))
        if rest:
            lines.append("")
            lines.append("<details><summary>展开其余 %d 组低分候选</summary>" % len(rest))
            lines.append("")
            lines.extend(_unjudged_table(rest, touched_map))
            lines.append("")
            lines.append("</details>")
        lines.append("")
        lines.append("<details><summary>后续动作：排雷静音 / 交给 Agent 复核</summary>")
        lines.append("")
        lines.append("确认某组属于刻意并行或误报后，写入仓库的 `feedback.jsonl` 即可在后续 PR 自动静音：")
        lines.append("")
        lines.append("```bash")
        lines.append('dv verdict <key> --verdict unrelated --note "说明原因"')
        lines.append("```")
        lines.append("")
        lines.append("若需本地 / IDE Agent 接力判断，可下载本次 CI Artifact 中的 `pr-audit-bundles/<key>.md`（封闭材料包），并按 `src/divergence/judge/prompt.md` 口径逐组复核上表中的 `key`。")
        lines.append("")
        lines.append("</details>")
    else:
        ordered = sorted(judged, key=lambda f: (
            _pr_bucket(f, base_map.get(f.get("key") or "")),
            _order(f),
        ))
        high = [f for f in ordered if _pr_bucket(f, base_map.get(f.get("key") or "")) == 0]
        follow = [f for f in ordered if _pr_bucket(f, base_map.get(f.get("key") or "")) > 0]

        for heading, group in (("### 🔴 高优先（%d）" % len(high), high),
                               ("### 🟡 需关注（%d）" % len(follow), follow)):
            if not group:
                continue
            lines.append("")
            lines.append(heading)
            for f in group:
                key = f.get("key") or ""
                state = f.get("state") or STATUS_UNJUDGED
                ai = f.get("ai") or {}
                human = f.get("human") or {}
                title = ai.get("title") or ai.get("fact") or "(无标题)"
                badge = _pr_badge(f, base_map.get(key))
                tag = "[%s%s]" % (_esc(state), (" · " + _esc(badge)) if badge else "")
                lines.append("")
                lines.append("#### %s %s" % (tag, _esc(title)))
                lines.append("")
                meta_line = ["- key: `%s`" % _esc(key)]
                if f.get("layers"):
                    meta_line.append("layers: `%s`" % _esc(",".join(f["layers"])))
                if f.get("score") is not None:
                    meta_line.append("score: %s" % f.get("score"))
                lines.append(" · ".join(meta_line))
                if ai.get("impact"):
                    lines.append("- 影响：%s" % _esc(ai["impact"]))
                if human.get("note"):
                    lines.append("- 人工备注：%s" % _esc(human["note"]))
                for dp in (ai.get("diff_points") or [])[:3]:
                    a, b = dp.get("a") or {}, dp.get("b") or {}
                    lines.append("- 差异：%s → `%s`=%s / `%s`=%s" % (
                        _esc(dp.get("when")), _esc(a.get("ref")), _esc(a.get("result")),
                        _esc(b.get("ref")), _esc(b.get("result"))))
                touched = set(touched_map.get(key) or ())
                members = f.get("members") or []
                for m in members[:8]:
                    mark = " ← 本次改动" if m in touched else ""
                    lines.append("- `%s`%s" % (_esc(m), mark))
                if len(members) > 8:
                    lines.append("- … 共 %d 个成员" % len(members))

        if unjudged:
            lines.append("")
            lines.append("<details><summary>未判断候选（%d 组）</summary>" % len(unjudged))
            lines.append("")
            lines.extend(_unjudged_table(unjudged, touched_map))
            lines.append("")
            lines.append("</details>")

        lines.append("")
        lines.append("<details><summary>人工确认 / 排雷命令</summary>")
        lines.append("")
        lines.append("```bash")
        lines.append('dv verdict <key> --verdict unrelated --note "说明原因"')
        lines.append("```")
        lines.append("")
        lines.append("</details>")

    if meta.get("commit_short"):
        lines.append("")
        lines.append("_提交 `%s` · 口径指纹 `%s`_" % (
            _esc(meta["commit_short"]), _esc(meta.get("fingerprint") or "-")))
    return "\n".join(lines)
