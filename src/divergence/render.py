"""报告渲染：同一份快照 -> text / md / json。"""
import json
import os
import re

from .model import parse_member
from .protocol import (
    STATUS_ACTION,
    STATUS_CONSISTENT,
    STATUS_NOT_FORK,
    STATUS_PENDING,
    STATUS_UNJUDGED,
    STATUSES,
    count_states,
)

_PUNCT_ONLY_RE = re.compile(r"^[\W_]+$", re.UNICODE)
_PROTOCOL_MARKERS = frozenset({"+++ ", "--- ", "+++", "---", "@@ "})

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
PR_SUSPICION_TOP = 5


def _short_member(member):
    path, _start, _end, name = parse_member(member)
    base = os.path.basename(str(path or "").replace("\\", "/")) or str(path or "")
    return "%s:%s" % (base, name) if name else base


def _dedup_push(target, item):
    val = item.strip()
    if val and val not in target:
        target.append(val)


def _is_meaningful_literal(raw):
    if raw.startswith("num:"):
        return True, raw[4:].strip()
    if raw.startswith("str:"):
        val = raw[4:]
    else:
        val = raw
    stripped = val.strip()
    if val in _PROTOCOL_MARKERS or stripped in _PROTOCOL_MARKERS:
        return True, stripped
    if len(stripped) < 2:
        return False, stripped
    if _PUNCT_ONLY_RE.match(stripped):
        return False, stripped
    return True, stripped


def _parse_clue(fork):
    """从候选的 layers/evidence/extra 提取结构化强/弱怀疑信号。"""
    layers = set(fork.get("layers") or ())
    extra = fork.get("extra") if isinstance(fork.get("extra"), dict) else {}
    has_samename = "samename" in layers
    has_ast_shape = "ast_shape" in layers
    has_numeric_diff = bool(extra.get("numeric_diff"))
    diff_numbers = [str(x) for x in (extra.get("diff_numbers") or []) if str(x).strip()]
    same_base_impl = bool(extra.get("same_base_impl"))
    producer_consumer = bool(extra.get("producer_consumer"))
    ast_skel_sim = extra.get("ast_skel_sim")
    fields = []
    meaningful_lits = []
    raw_lits = []
    ev_text = str(fork.get("evidence") or "")
    for chunk in ev_text.split(" | "):
        part = chunk.strip()
        if not part:
            continue
        if ":" in part:
            prefix, rest = part.split(":", 1)
            if prefix in ("fieldset", "samename", "name_sim", "ast_shape"):
                part = rest
        for seg in part.split(";"):
            s = seg.strip()
            if s.startswith("fields:"):
                for item in s[len("fields:"):].split(","):
                    _dedup_push(fields, item)
            elif s.startswith("literals:"):
                raw_rest = s[len("literals:"):]
                # 字面量本身可能含逗号（如 "a,b"），按下一个 str:/num: 前缀或普通逗号切分
                parts = re.split(r",(?=(?:str|num):)", raw_rest) if (
                    "str:" in raw_rest or "num:" in raw_rest) else raw_rest.split(",")
                for item in parts:
                    it = item.lstrip()
                    if not it:
                        continue
                    ok, clean = _is_meaningful_literal(it)
                    if clean:
                        _dedup_push(raw_lits, clean)
                        if ok:
                            _dedup_push(meaningful_lits, clean)
    signal_count = len(fields) + len(meaningful_lits)
    strong = False if producer_consumer else bool(
        has_numeric_diff
        or has_samename
        or has_ast_shape
        or len(fields) >= 2
        or len(meaningful_lits) >= 3
        or (len(fields) >= 1 and len(meaningful_lits) >= 2)
    )
    return {
        "has_samename": has_samename,
        "has_ast_shape": has_ast_shape,
        "has_numeric_diff": has_numeric_diff,
        "diff_numbers": diff_numbers,
        "same_base_impl": same_base_impl,
        "producer_consumer": producer_consumer,
        "ast_skel_sim": ast_skel_sim,
        "fields": fields,
        "meaningful_literals": meaningful_lits,
        "raw_literals": raw_lits,
        "signal_count": signal_count,
        "strong": strong,
    }


def _suspicion_rank(fork, base_entry, clue):
    kind = (base_entry or {}).get("kind") or ""
    if not base_entry or kind in ("new", "regressed"):
        base_tier = 0
    elif kind == "changed":
        base_tier = 1
    else:
        base_tier = 2

    if clue["has_numeric_diff"] and not clue["producer_consumer"]:
        sig_tier = 0
    elif clue["has_samename"] and clue["signal_count"] > 0:
        sig_tier = 1
    elif clue["has_samename"] or clue["has_ast_shape"] or clue["signal_count"] >= 5:
        sig_tier = 2
    else:
        sig_tier = 3

    pc_pen = 1 if clue["producer_consumer"] else 0
    poly_pen = 1 if clue["same_base_impl"] else 0
    sc = fork.get("score")
    score_val = float(sc) if isinstance(sc, (int, float)) else 0.0
    return (base_tier, pc_pen, poly_pen, sig_tier, -clue["signal_count"], -score_val, fork.get("key") or "")


def _fmt_sample(items, limit=5):
    shown = ["`%s`" % _esc(x) for x in items[:limit]]
    if len(items) > limit:
        shown.append("等 %d 项" % len(items))
    return " / ".join(shown)


def _suspicion_reason(clue):
    parts = []
    if clue["has_numeric_diff"] and not clue["producer_consumer"]:
        if clue["diff_numbers"]:
            parts.append("发现数值常量分歧（%s）" % _fmt_sample(clue["diff_numbers"], 4))
        else:
            parts.append("发现数值常量分歧")
    if clue["producer_consumer"]:
        parts.append("成员呈写方→读方关系（可能为生产者-消费者）")
    if clue["has_samename"]:
        parts.append("跨文件同名实现")
    if clue["ast_skel_sim"] is not None:
        parts.append("AST 结构骨架相似 %.2f" % float(clue["ast_skel_sim"]))
    if clue["same_base_impl"]:
        parts.append("成员实现同一基类/接口（可能为多态并行）")
    if clue["fields"]:
        parts.append("共享 %d 个字段/符号（%s）" % (len(clue["fields"]), _fmt_sample(clue["fields"], 5)))
    if clue["meaningful_literals"]:
        parts.append("共享 %d 个关键常量/字面量（%s）"
                     % (len(clue["meaningful_literals"]), _fmt_sample(clue["meaningful_literals"], 5)))
    if not parts:
        return "共享较弱字面量线索"
    return "，".join(parts)


def _suspicion_check(clue):
    if clue["producer_consumer"]:
        return "核对是否上下游写方与读方（生产者-消费者）；若非重复规则请标记非分叉静音。"
    if clue["has_numeric_diff"]:
        return "核对相同输入下，两处分支条件或数值计算结果是否已经分叉。"
    if clue["same_base_impl"]:
        return "核对是否刻意的多态并行实现（如不同后端/适配器）；若刻意如此请标记非分叉静音。"
    if clue["has_samename"]:
        return "核对是否同一条规则的副本，以及边界条件/返回值是否保持一致。"
    if len(clue["fields"]) >= 2 and clue["meaningful_literals"]:
        return "核对两处是否在处理同一套数据字段与业务规则，边界和兜底是否一致。"
    if len(clue["fields"]) >= 2:
        return "核对是否重复处理同一组字段/状态，还是各自独立的并行逻辑。"
    return "核对这批常量/字面量对应的解析或业务判断逻辑，是否需要抽公用或保持边界一致。"


def _split_touched(members, touched_set):
    cur_m = [m for m in members if m in touched_set]
    other_m = [m for m in members if m not in touched_set]
    return cur_m, other_m


def _suspicion_heading(fork, touched_set, base_entry):
    members = list(fork.get("members") or [])
    cur_m, other_m = _split_touched(members, touched_set)
    if cur_m and other_m:
        left = _short_member(cur_m[0])
        right = _short_member(other_m[0])
        extra = " 等 %d 处" % len(other_m) if len(other_m) > 1 else ""
        label = "`%s` ↔ `%s`%s" % (_esc(left), _esc(right), extra)
    else:
        shown = " ↔ ".join("`%s`" % _esc(_short_member(m)) for m in members[:2])
        extra = " (+%d)" % (len(members) - 2) if len(members) > 2 else ""
        label = shown + extra
    badge = _pr_badge(fork, base_entry)
    prefix = "[%s] " % _esc(badge) if badge else ""
    return prefix + label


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
        "| key | 信号 | 本次改动 | 仓库其它副本 | 线索摘要 |",
        "|---|---:|---|---|---|",
    ]
    for f in rows:
        key = f.get("key") or ""
        clue = _parse_clue(f)
        members = list(f.get("members") or [])
        cur_m, other_m = _split_touched(members, set(touched_map.get(key) or ()))
        if not cur_m:
            other_m = members
        sig_bits = []
        if clue["producer_consumer"]:
            sig_bits.append("写→读")
        elif clue["has_numeric_diff"]:
            sig_bits.append("数值分歧")
        if clue["same_base_impl"]:
            sig_bits.append("同基类")
        if clue["has_samename"]:
            sig_bits.append("同名")
        if clue["has_ast_shape"]:
            sig_bits.append("骨架")
        if clue["fields"]:
            sig_bits.append("字段%d" % len(clue["fields"]))
        if clue["meaningful_literals"]:
            sig_bits.append("常量%d" % len(clue["meaningful_literals"]))
        sig = "/".join(sig_bits) if sig_bits else "弱"
        summary_items = clue["fields"][:2] + clue["meaningful_literals"][:2]
        clue_txt = _fmt_sample(summary_items, 4) if summary_items else _esc(
            ", ".join(clue["raw_literals"][:3]) or "-")
        lines.append("| `%s` | %s | %s | %s | %s |" % (
            _esc(key), sig,
            _compact_members(cur_m, 1) if cur_m else "-",
            _compact_members(other_m, 2),
            clue_txt,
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
        analyzed = []
        for f in unjudged:
            key = f.get("key") or ""
            clue = _parse_clue(f)
            rank = _suspicion_rank(f, base_map.get(key), clue)
            analyzed.append((rank, f, clue))
        analyzed.sort(key=lambda item: item[0])
        strong = [(f, clue) for _r, f, clue in analyzed if clue["strong"]]
        weak = [(f, clue) for _r, f, clue in analyzed if not clue["strong"]]

        shown = strong[:PR_SUSPICION_TOP]
        folded = [f for f, _c in strong[PR_SUSPICION_TOP:]] + [f for f, _c in weak]
        lines.append("")
        if shown:
            lines.append("### 🟡 建议核对的跨文件怀疑（%d 组，按有效信号排序）" % len(shown))
            for idx, (f, clue) in enumerate(shown, 1):
                key = f.get("key") or ""
                touched_set = set(touched_map.get(key) or ())
                members = list(f.get("members") or [])
                cur_m, other_m = _split_touched(members, touched_set)
                heading = _suspicion_heading(f, touched_set, base_map.get(key))
                lines.append("")
                lines.append("**%d. %s**（`%s`）" % (idx, heading, _esc(key)))
                lines.append("- **怀疑点**：%s。" % _suspicion_reason(clue))
                if cur_m:
                    lines.append("- **本次改动**：%s" % "、".join("`%s`" % _esc(m) for m in cur_m[:2]))
                if other_m:
                    more = " 等 %d 处" % len(other_m) if len(other_m) > 2 else ""
                    lines.append("- **仓库其它处**：%s%s" % (
                        "、".join("`%s`" % _esc(m) for m in other_m[:2]), more))
                lines.append("- **建议核对**：%s" % _suspicion_check(clue))
        else:
            lines.append("本次改动未命中强信号跨文件怀疑（%d 组低信号候选已折叠）。" % len(folded))

        if folded:
            lines.append("")
            lines.append("<details><summary>其余 %d 组低信号 / 备选候选（已折叠）</summary>" % len(folded))
            lines.append("")
            lines.extend(_unjudged_table(folded, touched_map))
            lines.append("")
            lines.append("</details>")

        lines.append("")
        lines.append("<details><summary>后续动作：交给 Agent 复核 / 人工排雷</summary>")
        lines.append("")
        if shown:
            keys_line = "、".join("`%s`" % _esc(f.get("key") or "") for f, _c in shown)
            lines.append(
                "可直接让本地 / IDE Agent 复核上述候选（%s）："
                "参考 `src/divergence/judge/prompt.md` 口径，"
                "结合本次 CI Artifact 的 `pr-audit-bundles/<key>.md` "
                "逐组判断「是否同一规则、是否分叉」。" % keys_line)
            lines.append("")
        lines.append("确认某组属于刻意并行或误报后，写入仓库的 `feedback.jsonl` 即可在后续 PR 自动静音：")
        lines.append("")
        lines.append("```bash")
        lines.append('dv verdict <key> --verdict unrelated --note "说明原因"')
        lines.append("```")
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
