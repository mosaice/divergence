#!/usr/bin/env python3
"""真实仓库数据集骨架：提交级 AI/人类归因 + labels.jsonl 骨架。

用法：
  python3 scripts/dataset_build.py --repo /path/to/clone --out /tmp/out
  python3 scripts/dataset_build.py --repo /path/to/clone --out DIR --since 2025-01-01
  python3 scripts/dataset_build.py --repo /path/to/clone --out DIR --no-attribution

产物（写到 --out）：
  commits.json    commit trailer / bot 作者 / 仓库内 AI 规则文件 / 分支前缀的
                  按年、按月分布（AI 信号是**下界**：没有署名的 AI 辅助不会被计入）
  labels.jsonl    最新快照候选的标注骨架：label 留空由人填写；
                  origin 是**提交级**归因（成员文件最后一次提交是否带 AI 署名），
                  不做行级 blame，也不把「AI 写的」当成标签。
"""
import argparse
import json
import os
import re
import sys
import time

import _repo  # noqa: F401

from divergence import store  # noqa: E402
from divergence.layout import Layout  # noqa: E402

TRAILER_PATTERNS = (
    ("copilot", re.compile(r"(?im)^co-authored-by:\s*copilot\b")),
    ("claude_code", re.compile(r"(?im)generated with\s+\[?claude code\]?")),
    ("claude_coauthor", re.compile(
        r"(?im)^co-authored-by:\s*claude\b|^co-authored-by:.*@anthropic\.com")),
    ("assisted_by", re.compile(r"(?im)^assisted-by:\s*\S+")),
)
BOT_AUTHOR = re.compile(
    r"(copilot-swe-agent\[bot\]|devin-ai-integration\[bot\]|google-labs-jules\[bot\])",
    re.I)
REPO_SIGNAL_FILES = (
    "AGENTS.md", "CLAUDE.md", ".cursorrules",
    ".cursor/rules", ".github/copilot-instructions.md",
)
BRANCH_PREFIXES = ("copilot/", "claude/", "cursor/")


def _signals_for(author, message):
    sig = []
    for name, pat in TRAILER_PATTERNS:
        if pat.search(message):
            sig.append(name)
    if BOT_AUTHOR.search(author):
        sig.append("ai_bot_author")
    return sig


def _parse_commits(repo, since=None):
    args = ["log", "--format=%H%x1f%an%x1f%ae%x1f%aI%x1f%B%x1e"]
    if since:
        args += ["--since=" + since]
    rc, out, err = store.git(repo, *args, timeout=120)
    if rc != 0:
        raise RuntimeError("git log 失败：%s" % err.strip())
    commits = []
    for rec in out.split("\x1e"):
        rec = rec.strip("\n")
        if not rec.strip():
            continue
        parts = rec.split("\x1f")
        if len(parts) < 5:
            continue
        sha, name, email, date, message = parts[:5]
        author = "%s <%s>" % (name, email)
        sig = _signals_for(author, message)
        commits.append({
            "sha": sha, "author": author, "date": date,
            "subject": (message.strip().splitlines() or [""])[0][:120],
            "signals": sig, "ai": bool(sig),
        })
    return commits


def _distribution(commits):
    by_year, by_month = {}, {}
    for c in commits:
        month = (c.get("date") or "")[:7]
        year = month[:4]
        if not year:
            continue
        for table, key in ((by_year, year), (by_month, month)):
            b = table.setdefault(key, {"total": 0, "ai": 0})
            b["total"] += 1
            if c["ai"]:
                b["ai"] += 1
    ai_months = sorted(m for m, v in by_month.items() if v["ai"] > 0)
    return {
        "by_year": {k: by_year[k] for k in sorted(by_year)},
        "by_month": {k: by_month[k] for k in sorted(by_month)},
        "ai_active_months": ai_months,
        "ai_span_months": len(ai_months),
    }


def _repo_signals(repo):
    present = {}
    for path in REPO_SIGNAL_FILES:
        rc, _out, _err = store.git(repo, "cat-file", "-e", "HEAD:" + path, timeout=15)
        present[path] = rc == 0
    rc, out, _ = store.git(repo, "for-each-ref", "--format=%(refname:short)",
                      "refs/heads", "refs/remotes")
    branches = []
    if rc == 0:
        for ref in out.splitlines():
            ref = ref.strip()
            name = ref.split("/", 1)[1] if ref.startswith("origin/") else ref
            if any(name.startswith(p) for p in BRANCH_PREFIXES):
                branches.append(ref)
    return {"files": present, "branch_prefixes": sorted(set(branches))}


def _last_touch(repo, path, cache):
    if path in cache:
        return cache[path]
    rc, out, _ = store.git(repo, "log", "-1",
                      "--format=%H%x1f%an%x1f%ae%x1f%aI%x1f%B", "--", path, timeout=30)
    row = {"path": path, "sha": "", "date": "", "origin": "unknown"}
    if rc == 0 and out.strip():
        parts = out.strip("\n").split("\x1f")
        if len(parts) >= 5:
            sha, name, email, date, message = parts[:5]
            sig = _signals_for("%s <%s>" % (name, email), message)
            row.update({"sha": sha, "date": date,
                        "origin": "ai" if sig else "human"})
    cache[path] = row
    return row


def _member_path(member):
    # 成员串格式：<path>:<start>-<end>:<name>；path 可能带冒号时按右侧切
    parts = str(member).rsplit(":", 2)
    return parts[0] if len(parts) == 3 else str(member)


def _load_candidates(repo, snapshot=None):
    layout = Layout(repo)
    try:
        entry = store.resolve_snapshot(layout, snapshot)
        _meta, forks = store.load_snapshot(layout, entry["name"])
        return entry["name"], forks
    except KeyError:
        pass
    path = layout.candidates_jsonl
    if not os.path.isfile(path):
        return None, []
    rows = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
    except (OSError, ValueError):
        return None, []
    return None, rows


def _labels_skeleton(repo, candidates, attribute=True):
    cache = {}
    rows = []
    for c in candidates:
        members = c.get("members") or []
        commits = []
        if attribute:
            for m in members:
                path = _member_path(m)
                if path and path not in cache:
                    _last_touch(repo, path, cache)
                if path in cache:
                    commits.append(dict(cache[path]))
        origins = {x["origin"] for x in commits}
        if "ai" in origins:
            origin = "ai"
        elif "human" in origins:
            origin = "human"
        else:
            origin = "unknown"
        rows.append({
            "key": c.get("key") or "",
            "cid": c.get("cid") or "",
            "layers": c.get("layers") or [],
            "score": c.get("score"),
            "members": members,
            "origin": origin,
            "member_commits": commits,
            "label": None,
            "note": "",
        })
    return rows


def build(repo, out, since=None, snapshot=None, attribute=True):
    repo = os.path.abspath(os.path.expanduser(repo))
    if not os.path.isdir(os.path.join(repo, ".git")):
        raise RuntimeError("%s 不是 git 仓库" % repo)
    os.makedirs(out, exist_ok=True)
    commits = _parse_commits(repo, since=since)
    dist = _distribution(commits)
    signals = {name: 0 for name, _ in TRAILER_PATTERNS}
    signals["ai_bot_author"] = 0
    for c in commits:
        for s in c["signals"]:
            signals[s] = signals.get(s, 0) + 1
    rc, head, _ = store.git(repo, "rev-parse", "HEAD")
    doc = {
        "repo": os.path.basename(repo),
        "head": head.strip() if rc == 0 else "",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "since": since or None,
        "total_commits": len(commits),
        "ai_commits": sum(1 for c in commits if c["ai"]),
        "ai_ratio": round(sum(1 for c in commits if c["ai"]) / float(len(commits)), 4)
        if commits else 0.0,
        "signals": signals,
        "repo_signals": _repo_signals(repo),
        "ai_first": min((c["date"] for c in commits if c["ai"]), default=""),
        "ai_last": max((c["date"] for c in commits if c["ai"]), default=""),
        "can_split_human_ai": (
            sum(1 for c in commits if c["ai"]) >= 10
            and dist["ai_span_months"] >= 6),
    }
    doc.update(dist)
    snap_name, candidates = _load_candidates(repo, snapshot)
    labels = _labels_skeleton(repo, candidates, attribute=attribute)
    doc["snapshot"] = snap_name
    doc["candidates"] = len(labels)
    with open(os.path.join(out, "commits.json"), "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1, sort_keys=True)
        fh.write("\n")
    with open(os.path.join(out, "labels.jsonl"), "w", encoding="utf-8") as fh:
        for row in labels:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    return doc


def main(argv=None):
    ap = argparse.ArgumentParser(prog="dataset_build.py",
                                 description="真实仓库 AI/人类提交分布 + labels.jsonl 骨架")
    ap.add_argument("--repo", required=True, help="本地 git 仓库（含 .git）")
    ap.add_argument("--out", required=True, help="输出目录（写 commits.json / labels.jsonl）")
    ap.add_argument("--since", help="只统计该日期之后的提交（git --since）")
    ap.add_argument("--snapshot", help="快照名（默认最新一期；没有快照则用 work 候选）")
    ap.add_argument("--no-attribution", action="store_true",
                    help="跳过成员文件最后提交归因（只做提交分布）")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    try:
        doc = build(args.repo, os.path.abspath(os.path.expanduser(args.out)),
                    since=args.since, snapshot=args.snapshot,
                    attribute=not args.no_attribution)
    except RuntimeError as exc:
        sys.stderr.write("dataset_build: %s\n" % exc)
        return 2
    if not args.quiet:
        print("commits %d (AI %d, %.1f%%)  months %d  ai_months %d  can_split=%s"
              % (doc["total_commits"], doc["ai_commits"],
                 doc["ai_ratio"] * 100, len(doc["by_month"]),
                 doc["ai_span_months"], doc["can_split_human_ai"]))
        print("snapshot %s  candidates %d  -> %s"
              % (doc["snapshot"], doc["candidates"], args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
