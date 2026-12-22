"""真实标注评估（`dv eval`）：读快照 + labels.jsonl → 精度 / 改判率 / 堆积。

与 `dv bench` 的分工：
- `bench`：**合成召回**（程序植入克隆，测「能不能抓到」）；
- `eval`：**真实精度**（人对快照候选抽样标注，测「抓到的对不对」）。

labels.jsonl 每行一个对象（标签是「是否同规则不一致」，不是「AI 写的」）：
    {"key": "<候选稳定 key>", "label": "inconsistent" | "consistent" | "not_fork",
     "note": "…", "origin": "ai" | "human" | "unknown"}
`label` 为空 / null / "unknown" 视为未标注；`origin` 只是分组变量（来自提交级归因）。
"""
import json

from .model import parse_member
from .protocol import (STATUS_ACTION, STATUS_PENDING, STATUS_UNJUDGED, STATUSES,
                       count_states)

LABEL_POSITIVE = "inconsistent"
LABEL_VALUES = ("inconsistent", "consistent", "not_fork")
UNLABELED_VALUES = (None, "", "unknown")
SCORE_BUCKETS = ("<0.5", "0.5-0.8", ">=0.8", "unknown")
SIZE_BUCKETS = ("2-3", "4-6", "7+")
LAYER_CLASSES = ("both", "fieldset-only", "samename-only", "other")
SAME_FILE_BUCKETS = ("cross_file", "same_file")


class EvalError(Exception):
    """labels 文件格式 / 评估输入错误。"""


def load_labels(path):
    """读取 labels.jsonl → {key: row}（同一 key 取最后一条）；返回 (rows, by_key)。

    label 为空/null/unknown 的行保留在 rows 里（骨架/未标注），但不进 by_key。
    """
    rows, by_key = [], {}
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.readlines()
    except OSError as exc:
        raise EvalError("读不到 labels 文件 %s：%s" % (path, exc))
    for lineno, line in enumerate(lines, 1):
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError as exc:
            raise EvalError("%s:%d 不是合法 JSON：%s" % (path, lineno, exc))
        if not isinstance(row, dict) or not isinstance(row.get("key"), str) \
                or not row["key"].strip():
            raise EvalError("%s:%d 缺 key（字符串）" % (path, lineno))
        label = row.get("label")
        if label not in LABEL_VALUES and label not in UNLABELED_VALUES:
            raise EvalError("%s:%d 未知 label %r（可用：%s）"
                            % (path, lineno, label, ", ".join(LABEL_VALUES)))
        rows.append(row)
        if label in LABEL_VALUES:
            by_key[row["key"]] = row
    return rows, by_key


def _score_bucket(score):
    if not isinstance(score, (int, float)) or isinstance(score, bool):
        return "unknown"
    if score < 0.5:
        return "<0.5"
    if score < 0.8:
        return "0.5-0.8"
    return ">=0.8"


def _layers_label(fork):
    layers = sorted(set(fork.get("layers") or []))
    return "+".join(layers) if layers else "unknown"


def _rate(num, den):
    return round(num / float(den), 4) if den else None


def _layer_class(fork):
    names = set(fork.get("layers") or [])
    has_fs, has_name = "fieldset" in names, "samename" in names
    if has_fs and has_name:
        return "both"
    if has_fs:
        return "fieldset-only"
    if has_name:
        return "samename-only"
    return "other"


def _size_bucket(fork):
    n = len(fork.get("members") or [])
    if n <= 3:
        return "2-3"
    if n <= 6:
        return "4-6"
    return "7+"


def _same_file_bucket(fork):
    extra = fork.get("extra") or {}
    if isinstance(extra.get("same_file"), bool):
        return "same_file" if extra["same_file"] else "cross_file"
    members = fork.get("members") or []
    if not members:
        return "cross_file"
    paths = {parse_member(m)[0] for m in members}
    return "same_file" if len(paths) == 1 else "cross_file"


def _bucket_precision(forks, by_key, keyfn):
    table = {}
    for f in forks:
        row = by_key.get(f.get("key"))
        if not row:
            continue
        key = keyfn(f)
        b = table.setdefault(key, {"labeled": 0, "positive": 0, "precision": None})
        b["labeled"] += 1
        if row.get("label") == LABEL_POSITIVE:
            b["positive"] += 1
    for b in table.values():
        b["precision"] = _rate(b["positive"], b["labeled"])
    return {k: table[k] for k in sorted(table)}


def _precision(forks, by_key, ks):
    out = []
    for k in ks:
        top = forks[:k]
        labeled = [by_key[f["key"]] for f in top if f.get("key") in by_key]
        positive = sum(1 for row in labeled if row.get("label") == LABEL_POSITIVE)
        out.append({
            "k": k,
            "labeled": len(labeled),
            "positive": positive,
            "precision": _rate(positive, len(labeled)),
            "precision_strict": _rate(positive, len(top)) if top else None,
        })
    return out


def _override_stats(forks):
    """AI 判 fork 的候选里，被人改判的比例；按层组合与 score 分桶。"""
    total_ai_fork = reviewed = overridden = 0
    by_layers, by_score = {}, {}

    def _bucket(table, key):
        return table.setdefault(key, {"ai_fork": 0, "human_reviewed": 0,
                                      "overridden": 0, "override_rate": None})

    for f in forks:
        ai = f.get("ai") or {}
        if ai.get("verdict") != "fork":
            continue
        total_ai_fork += 1
        human = f.get("human") or {}
        has_human = bool(human.get("verdict"))
        is_override = False
        if has_human:
            reviewed += 1
            if human.get("verdict") != ai.get("verdict"):
                is_override = True
            else:
                hc, ac = human.get("consistent"), ai.get("consistent")
                if hc not in (None, "", "unknown") and ac not in (None, "", "unknown") \
                        and hc != ac:
                    is_override = True
            if is_override:
                overridden += 1
        for table, key in ((by_layers, _layers_label(f)),
                           (by_score, _score_bucket(f.get("score")))):
            b = _bucket(table, key)
            b["ai_fork"] += 1
            if has_human:
                b["human_reviewed"] += 1
            if is_override:
                b["overridden"] += 1
    for table in (by_layers, by_score):
        for b in table.values():
            b["override_rate"] = _rate(b["overridden"], b["human_reviewed"])
    return {
        "ai_fork": total_ai_fork,
        "human_reviewed": reviewed,
        "overridden": overridden,
        "override_rate": _rate(overridden, reviewed),
        "unreviewed_ai_fork": total_ai_fork - reviewed,
        "by_layers": {k: by_layers[k] for k in sorted(by_layers)},
        "by_score": {k: by_score[k] for k in SCORE_BUCKETS if k in by_score},
    }


def _by_origin(forks, by_key):
    """按 labels 里的 origin（AI/人类期）统计标注里的「要处理」比例。"""
    table = {}
    for f in forks:
        row = by_key.get(f.get("key"))
        if not row:
            continue
        origin = row.get("origin") or "unknown"
        b = table.setdefault(origin, {"labeled": 0, "positive": 0, "rate": None})
        b["labeled"] += 1
        if row.get("label") == LABEL_POSITIVE:
            b["positive"] += 1
    for b in table.values():
        b["rate"] = _rate(b["positive"], b["labeled"])
    return {k: table[k] for k in sorted(table)}


def evaluate(forks, labels_by_key, ks=(10, 25, 50)):
    """快照 forks + {key: label row} → 评估报告（纯函数）。"""
    forks = list(forks or [])
    total = len(forks)
    keys = {f.get("key") for f in forks}
    matched = keys & set(labels_by_key)
    states = count_states(forks)
    state_counts = {s: states.get(s, 0) for s in STATUSES}
    action = state_counts.get(STATUS_ACTION, 0)
    pending = state_counts.get(STATUS_PENDING, 0)
    unjudged = state_counts.get(STATUS_UNJUDGED, 0)
    stale = sum(1 for f in forks if f.get("stale"))
    strata = {}
    for f in forks:
        row = labels_by_key.get(f.get("key"))
        if not row:
            continue
        skey = "|".join((_layer_class(f), _score_bucket(f.get("score")),
                         _size_bucket(f), _same_file_bucket(f)))
        b = strata.setdefault(skey, {"labeled": 0, "positive": 0, "precision": None})
        b["labeled"] += 1
        if row.get("label") == LABEL_POSITIVE:
            b["positive"] += 1
    for b in strata.values():
        b["precision"] = _rate(b["positive"], b["labeled"])
    return {
        "total": total,
        "labeled": len(matched),
        "unlabeled": total - len(matched),
        "unjudged_ratio": _rate(unjudged, total),
        "stale": stale,
        "states": state_counts,
        "pending_backlog": action + pending,
        "action_ratio": _rate(action, total),
        "precision": _precision(forks, labels_by_key, ks),
        "override": _override_stats(forks),
        "by_origin": _by_origin(forks, labels_by_key),
        "by_layers": _bucket_precision(forks, labels_by_key, _layer_class),
        "by_score": _bucket_precision(forks, labels_by_key,
                                      lambda f: _score_bucket(f.get("score"))),
        "by_size": _bucket_precision(forks, labels_by_key, _size_bucket),
        "by_same_file": _bucket_precision(forks, labels_by_key, _same_file_bucket),
        "strata": {k: strata[k] for k in sorted(strata)},
        "labels_outside_snapshot": len(set(labels_by_key) - keys),
    }


def agreement(labels_a, labels_b):
    """两份标注（{key: row}）的一致率与 Cohen's kappa（只算都有标注的交集）。"""
    keys = sorted(set(labels_a) & set(labels_b))
    if not keys:
        return {"common": 0, "agree": 0, "agree_rate": None, "kappa": None}
    a_vals = [labels_a[k].get("label") for k in keys]
    b_vals = [labels_b[k].get("label") for k in keys]
    agree = sum(1 for x, y in zip(a_vals, b_vals) if x == y)
    n = len(keys)
    po = agree / float(n)
    labels = set(a_vals) | set(b_vals)
    pe = sum((a_vals.count(l) / float(n)) * (b_vals.count(l) / float(n))
             for l in labels)
    kappa = 1.0 if pe == 1.0 and po == 1.0 else (
        None if pe == 1.0 else round((po - pe) / (1.0 - pe), 4))
    return {"common": n, "agree": agree, "agree_rate": round(po, 4),
            "kappa": kappa}


def render_text(report, meta=None):
    lines = []
    name = (meta or {}).get("name") or "-"
    lines.append("eval（真实标注精度，区别于 bench 的合成召回）")
    lines.append("snapshot %s  candidates %d  labeled %d  unlabeled %d"
                 % (name, report["total"], report["labeled"], report["unlabeled"]))
    st = report["states"]
    lines.append("states   " + "  ".join("%s=%d" % (k, st.get(k, 0)) for k in STATUSES))
    lines.append("backlog  %d（要处理+待复核）  action=%.1f%%  unjudged=%.1f%%  stale=%d"
                 % (report["pending_backlog"],
                    (report["action_ratio"] or 0) * 100,
                    (report["unjudged_ratio"] or 0) * 100,
                    report["stale"]))
    parts = []
    for row in report["precision"]:
        p = "n/a" if row["precision"] is None else "%.1f%%" % (row["precision"] * 100)
        parts.append("P@%d=%s(%d/%d)" % (row["k"], p, row["positive"], row["labeled"]))
    lines.append("precision " + "  ".join(parts))
    ov = report["override"]
    rate = "n/a" if ov["override_rate"] is None else "%.1f%%" % (ov["override_rate"] * 100)
    lines.append("ai-fork overridden %s (%d/%d reviewed, %d unreviewed)"
                 % (rate, ov["overridden"], ov["human_reviewed"], ov["unreviewed_ai_fork"]))
    for title, table in (("by layers", ov["by_layers"]), ("by score", ov["by_score"])):
        if table:
            lines.append("  " + title + ": " + "  ".join(
                "%s=%s" % (k, "n/a" if v["override_rate"] is None
                           else "%.0f%%" % (v["override_rate"] * 100))
                for k, v in table.items()))
    for title, key in (("by layers", "by_layers"), ("by score", "by_score"),
                       ("by size", "by_size"), ("by same-file", "by_same_file")):
        table = report.get(key) or {}
        if table:
            lines.append("  " + title + " precision: " + "  ".join(
                "%s=%d/%d(%.0f%%)" % (k, v["positive"], v["labeled"],
                                      (v["precision"] or 0) * 100)
                for k, v in table.items()))
    if report["by_origin"]:
        lines.append("by origin " + "  ".join(
            "%s=%d/%d(%.0f%%)" % (k, v["positive"], v["labeled"], (v["rate"] or 0) * 100)
            for k, v in report["by_origin"].items()))
    ag = report.get("label_agreement")
    if ag:
        lines.append("label agreement %d/%d (%.1f%%) kappa=%s"
                     % (ag["agree"], ag["common"], (ag["agree_rate"] or 0) * 100,
                        ag["kappa"]))
    if report["labels_outside_snapshot"]:
        lines.append("labels outside snapshot: %d" % report["labels_outside_snapshot"])
    return "\n".join(lines)
