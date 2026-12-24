#!/usr/bin/env python3
"""仓库自检（dogfood）：用 scip-python 索引本项目 → 跑 dv 候选扫描 → 与基线对比。

用法：
  python3 scripts/self_check.py                        # 需要 scip-python + scip（PATH 或工具链）
  python3 scripts/self_check.py --index path/scip.json # 用现成 SCIP JSON（不建索引）
  python3 scripts/self_check.py --update-baseline      # 接受当前候选为新基线
  python3 scripts/self_check.py --allow-missing        # 工具缺失时跳过（exit 0；gate deep / CI 用）
  python3 scripts/self_check.py --json

基线：examples/self-check/baseline.json  {"accept": {"<key>": {"members": [...], "note": "..."}}}
规则：本次候选必须能配到基线（key 相同，或成员「文件:名字」重叠 ≥ 0.5 记为「成员变化」，
与 `dv diff` 同一口径——避免 indexer/平台差异造成假新候选）；**没有新增候选**才通过，
消失的只报告；新增的退出 1。
新候选先看一遍：确实是问题就修代码；误报/可接受就确认后 `--update-baseline`。
退出码：0 通过（或 --allow-missing 且工具缺失）/ 1 出现新候选 / 2 用法或配置错 / 3 缺工具。
"""
import argparse
import json
import os
import sys

from _repo import ROOT  # noqa: E402

from divergence import adapters, pipeline, store  # noqa: E402
from divergence import config as config_mod
from divergence.diff import PARAMS as DIFF_PARAMS  # noqa: E402
from divergence.jsonio import load_json, write_json  # noqa: E402
from divergence.layout import Layout  # noqa: E402
from divergence.log import Logger  # noqa: E402
from divergence.model import member_key, overlap_ratio  # noqa: E402
from divergence.protocol import EXIT_FINDINGS, EXIT_MISSING, EXIT_OK, EXIT_USAGE  # noqa: E402


def _read_baseline(path):
    doc = load_json(path, {"accept": {}}) or {"accept": {}}
    accept = doc.get("accept") if isinstance(doc, dict) else None
    return accept if isinstance(accept, dict) else {}


def _candidates(repo, cfg, index, log):
    layout = Layout(repo)
    try:
        pipeline.run_scan(repo, cfg, layout, log, index=index)
    except pipeline.ScanError as exc:
        raise SystemExit(exc)
    return store.read_candidates(layout)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="self_check.py", description="divergence 自检（scip-python + 候选基线）")
    ap.add_argument("--repo", default=ROOT, help="被测仓库根（默认本仓库）")
    ap.add_argument(
        "--config", default="",
        help="配置文件（默认 <repo>/examples/self-check/divergence.json，其次内置默认）")
    ap.add_argument("--index", default="", help="现成的 SCIP JSON（给了就不建索引）")
    ap.add_argument("--baseline", default="", help="基线文件（默认 <repo>/examples/self-check/baseline.json）")
    ap.add_argument("--update-baseline", action="store_true", help="把当前候选写成新基线并退出 0")
    ap.add_argument("--allow-missing", action="store_true", help="缺 scip-python/scip 时跳过（exit 0）")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    repo = os.path.abspath(os.path.expanduser(args.repo))
    baseline_path = args.baseline or os.path.join(repo, "examples", "self-check", "baseline.json")
    config_path = args.config
    if not config_path:
        cand = os.path.join(repo, "examples", "self-check", "divergence.json")
        config_path = cand if os.path.isfile(cand) else None
    try:
        cfg = config_mod.load(repo, config_path)
    except config_mod.ConfigError as exc:
        sys.stderr.write("self_check: %s\n" % exc)
        return EXIT_USAGE
    log = Logger(quiet=True)

    if not args.index:
        try:
            adapter_names = adapters.resolve_names(repo, cfg)
        except adapters.AdapterError as exc:
            sys.stderr.write("self_check: %s\n" % exc)
            return EXIT_MISSING
        missing = []
        for name in adapter_names:
            ok, reason = adapters.get(name).available(cfg)
            if not ok:
                missing.append("%s：%s" % (name, reason))
        if missing:
            msg = "适配器不可用：%s" % "；".join(missing)
            if args.allow_missing:
                if not args.json:
                    sys.stderr.write("self_check: 跳过（%s）\n" % msg)
                else:
                    sys.stdout.write(json.dumps({"skipped": True, "reason": msg}, ensure_ascii=False) + "\n")
                return EXIT_OK
            sys.stderr.write("self_check: %s\n" % msg)
            return EXIT_MISSING

    try:
        cands = _candidates(repo, cfg, args.index or None, log)
    except SystemExit as exc:
        sys.stderr.write("self_check: 扫描失败：%s\n" % exc)
        return EXIT_USAGE

    current = {c["key"]: {"members": c.get("members") or []} for c in cands}
    baseline = _read_baseline(baseline_path)
    overlap_min = DIFF_PARAMS["match_overlap_min"].default
    if args.update_baseline:
        accepted = {}
        for key in sorted(current):
            note = (baseline.get(key) or {}).get("note", "")
            if not note:
                ck = {member_key(m) for m in current[key]["members"]}
                for _bk, bv in baseline.items():
                    if overlap_ratio(ck, {member_key(m) for m in (bv.get("members") or [])}) \
                            >= overlap_min:
                        note = bv.get("note", "") or note
                        break
            accepted[key] = {"members": current[key]["members"]}
            if note:
                accepted[key]["note"] = note
        added = sorted(set(accepted) - set(baseline))
        dropped = sorted(set(baseline) - set(accepted))
        write_json(baseline_path, {"accept": accepted})
        if not args.json:
            print("self_check: 基线已更新 %s（%d 个候选，新增 %d / 移除 %d）"
                  % (baseline_path, len(accepted), len(added), len(dropped)))
            if added:
                print("  新增：%s" % ", ".join(added[:10]))
            if dropped:
                print("  移除：%s" % ", ".join(dropped[:10]))
        return EXIT_OK

    # 配对：key 完全相同 → 基线内；否则按成员「文件:名字」重叠 ≥ 阈值视为「成员变化」
    #（与 dv diff 同一口径：indexer / 平台导致的成员集合小差异不应当成新候选）。
    matched = {k for k in current if k in baseline}
    unmatched = sorted(k for k in current if k not in matched)
    free_baseline = {k: v for k, v in baseline.items() if k not in matched}
    changed = []
    for k in list(unmatched):
        ck = {member_key(m) for m in current[k]["members"]}
        best = None
        for bk, bv in free_baseline.items():
            r = overlap_ratio(ck, {member_key(m) for m in (bv.get("members") or [])})
            if r >= overlap_min and (best is None or r > best[1]):
                best = (bk, r)
        if best is not None:
            changed.append({"key": k, "baseline_key": best[0],
                            "overlap": round(best[1], 3),
                            "members": current[k]["members"]})
            matched.add(k)
            free_baseline.pop(best[0], None)
            unmatched.remove(k)
    new_keys = unmatched
    gone_keys = sorted(free_baseline)
    unchanged = len(current) - len(new_keys) - len(changed)
    report = {
        "repo": repo, "baseline": baseline_path,
        "candidates": len(current), "unchanged": unchanged,
        "changed": changed,
        "new": [{"key": k, "members": current[k]["members"]} for k in new_keys],
        "removed": [{"key": k, "members": (baseline.get(k) or {}).get("members") or []}
                    for k in gone_keys],
        "ok": not new_keys,
    }
    if args.json:
        sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    elif not args.quiet or new_keys:
        # quiet 只在成功时静默；有新增候选时仍打印明细（否则 CI 日志里看不到为什么失败）
        print("self_check: 候选 %d 个（基线内 %d，成员变化 %d，新增 %d，消失 %d）"
              % (len(current), unchanged, len(changed), len(new_keys), len(gone_keys)))
        for item in changed:
            print("  [成员变化] %s ~ 基线 %s（重叠 %.0f%%） %s"
                  % (item["key"], item["baseline_key"], item["overlap"] * 100,
                     "; ".join(item["members"][:4])))
        for item in report["new"]:
            print("  [新候选] %s  %s" % (item["key"], "; ".join(item["members"][:4])))
        for item in report["removed"]:
            print("  [已消失] %s  %s" % (item["key"], "; ".join(item["members"][:4])))
        if new_keys:
            print("  → 先人工判断：真问题就修代码；误报/可接受则确认后 --update-baseline")
        else:
            print("self_check: OK（没有基线之外的新候选）")
    return EXIT_OK if not new_keys else EXIT_FINDINGS


if __name__ == "__main__":
    sys.exit(main())
