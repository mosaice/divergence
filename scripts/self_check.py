#!/usr/bin/env python3
"""仓库自检（dogfood）：调用 Rust 单二进制 `dv` 扫描本项目 → 与基线对比。

纯标准库实现，不依赖 `workbench/` 或 Python `tree-sitter` wheel。

用法：
  python3 scripts/self_check.py                          # 默认用 ./rust/target/release/dv（其次 debug / PATH）
  python3 scripts/self_check.py --bin path/to/dv         # 显式指定 dv 二进制
  python3 scripts/self_check.py --index path/index.scip  # 用现成二进制 .scip 索引（不建索引）
  python3 scripts/self_check.py --update-baseline        # 接受当前候选为新基线
  python3 scripts/self_check.py --allow-missing          # 缺 dv 或索引器时跳过（exit 0）
  python3 scripts/self_check.py --json

基线：examples/self-check/baseline.json  {"accept": {"<key>": {"members": [...], "note": "..."}}}
规则：本次候选必须能配到基线（key 相同，或成员「文件:名字」重叠 ≥ 0.5 记为「成员变化」）；
**没有新增候选**才通过，消失的只报告；新增的退出 1。
退出码：0 通过（或 --allow-missing 且工具缺失）/ 1 出现新候选 / 2 用法或配置错 / 3 缺工具。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = str(Path(__file__).resolve().parent.parent)
EXIT_OK = 0
EXIT_FINDINGS = 1
EXIT_USAGE = 2
EXIT_MISSING = 3
OVERLAP_MIN = 0.5


def _member_key(member: str) -> str:
    """将 `file:start-end:name` 归一化为 `file:name`（与 `dv diff` 同口径）。"""
    parts = member.split(":")
    if len(parts) >= 3:
        return f"{parts[0]}:{parts[-1]}"
    return member


def _overlap_ratio(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def _find_dv_bin(explicit: str, repo: str) -> str | None:
    if explicit:
        path = os.path.abspath(os.path.expanduser(explicit))
        return path if os.path.isfile(path) else None
    for cand in (
        os.path.join(repo, "rust", "target", "release", "dv"),
        os.path.join(repo, "rust", "target", "debug", "dv"),
        os.path.join(ROOT, "rust", "target", "release", "dv"),
        os.path.join(ROOT, "rust", "target", "debug", "dv"),
    ):
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return shutil.which("dv")


def _read_baseline(path: str) -> dict[str, dict[str, Any]]:
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    accept = doc.get("accept") if isinstance(doc, dict) else None
    return accept if isinstance(accept, dict) else {}


def _write_json(path: str, data: dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")


def _read_candidates_jsonl(path: str) -> list[dict[str, Any]]:
    if not os.path.isfile(path):
        return []
    items: list[dict[str, Any]] = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                items.append(json.loads(line))
    return items


def _skip_or_missing(msg: str, allow_missing: bool, as_json: bool) -> int:
    if allow_missing:
        if as_json:
            sys.stdout.write(json.dumps({"skipped": True, "reason": msg}, ensure_ascii=False) + "\n")
        else:
            sys.stderr.write(f"self_check: 跳过（{msg}）\n")
        return EXIT_OK
    sys.stderr.write(f"self_check: {msg}\n")
    return EXIT_MISSING


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="self_check.py",
        description="divergence 自检（Rust dv + polyglot.json + 候选基线）",
    )
    ap.add_argument("--repo", default=ROOT, help="被测仓库根（默认本仓库）")
    ap.add_argument(
        "--config",
        default="",
        help="配置文件（默认 <repo>/examples/self-check/polyglot.json，其次内置默认）",
    )
    ap.add_argument("--index", default="", help="现成的二进制 .scip 索引（给了就不建索引）")
    ap.add_argument(
        "--baseline",
        default="",
        help="基线文件（默认 <repo>/examples/self-check/baseline.json）",
    )
    ap.add_argument("--bin", dest="dv_bin", default="", help="dv 二进制路径")
    ap.add_argument(
        "--update-baseline",
        action="store_true",
        help="把当前候选写成新基线并退出 0",
    )
    ap.add_argument(
        "--allow-missing",
        action="store_true",
        help="缺 dv 或索引器时跳过（exit 0）",
    )
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    repo = os.path.abspath(os.path.expanduser(args.repo))
    baseline_path = args.baseline or os.path.join(repo, "examples", "self-check", "baseline.json")
    config_path = args.config
    if not config_path:
        cand = os.path.join(repo, "examples", "self-check", "polyglot.json")
        config_path = cand if os.path.isfile(cand) else ""

    dv_bin = _find_dv_bin(args.dv_bin, repo)
    if not dv_bin:
        return _skip_or_missing(
            "dv 二进制不可用（先跑 cargo build --release --manifest-path rust/Cargo.toml）",
            args.allow_missing,
            args.json,
        )

    with tempfile.TemporaryDirectory(prefix="dv-self-check-") as out_dir:
        cmd = [dv_bin, "scan", "--repo", repo, "--out", out_dir, "--json"]
        if config_path:
            cmd.extend(["--config", config_path])
        if args.index:
            cmd.extend(["--index", args.index])
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        if proc.returncode == EXIT_MISSING:
            detail = (proc.stderr or proc.stdout).strip() or "缺索引器"
            return _skip_or_missing(f"适配器不可用：{detail}", args.allow_missing, args.json)
        if proc.returncode != EXIT_OK:
            detail = (proc.stderr or proc.stdout).strip()
            sys.stderr.write(f"self_check: 扫描失败：{detail}\n")
            return EXIT_USAGE

        cands_path = os.path.join(out_dir, "30-candidates", "candidates.jsonl")
        if proc.stdout.strip():
            try:
                summary = json.loads(proc.stdout)
                if isinstance(summary, dict) and isinstance(summary.get("candidates_path"), str):
                    cands_path = summary["candidates_path"]
            except json.JSONDecodeError:
                pass
        cands = _read_candidates_jsonl(cands_path)

    current: dict[str, dict[str, Any]] = {
        str(c["key"]): {"members": list(c.get("members") or [])} for c in cands if c.get("key")
    }
    baseline = _read_baseline(baseline_path)

    if args.update_baseline:
        accepted: dict[str, dict[str, Any]] = {}
        for key in sorted(current):
            note = str((baseline.get(key) or {}).get("note", ""))
            if not note:
                ck = {_member_key(m) for m in current[key]["members"]}
                for bv in baseline.values():
                    bk = {_member_key(m) for m in (bv.get("members") or [])}
                    if _overlap_ratio(ck, bk) >= OVERLAP_MIN:
                        note = str(bv.get("note", ""))
                        if note:
                            break
            entry: dict[str, Any] = {"members": current[key]["members"]}
            if note:
                entry["note"] = note
            accepted[key] = entry
        old_keys = set(baseline)
        new_keys = sorted(set(accepted) - old_keys)
        gone_keys = sorted(old_keys - set(accepted))
        _write_json(baseline_path, {"accept": accepted})
        if args.json:
            sys.stdout.write(
                json.dumps(
                    {
                        "updated": True,
                        "baseline": baseline_path,
                        "candidates": len(accepted),
                        "added": new_keys,
                        "removed": gone_keys,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
        elif not args.quiet:
            sys.stdout.write(
                f"self_check: 基线已更新 {baseline_path}"
                f"（{len(accepted)} 个候选，新增 {len(new_keys)} / 移除 {len(gone_keys)}）\n"
            )
            if new_keys:
                sys.stdout.write("  新增：" + ", ".join(new_keys) + "\n")
            if gone_keys:
                sys.stdout.write("  移除：" + ", ".join(gone_keys) + "\n")
        return EXIT_OK

    unchanged: list[str] = []
    changed: list[dict[str, Any]] = []
    new_items: list[dict[str, Any]] = []
    matched_base: set[str] = set()

    base_keys = {_member_key(m) for _bk, bv in baseline.items() for m in (bv.get("members") or [])}
    _ = base_keys  # keep explicit

    for key in sorted(current):
        members = current[key]["members"]
        if key in baseline:
            unchanged.append(key)
            matched_base.add(key)
            continue
        ck = {_member_key(m) for m in members}
        best_bk = ""
        best_ratio = 0.0
        for bk in sorted(baseline):
            if bk in matched_base:
                continue
            bset = {_member_key(m) for m in (baseline[bk].get("members") or [])}
            ratio = _overlap_ratio(ck, bset)
            if ratio >= OVERLAP_MIN and ratio > best_ratio:
                best_ratio = ratio
                best_bk = bk
        if best_bk:
            matched_base.add(best_bk)
            changed.append(
                {
                    "key": key,
                    "baseline_key": best_bk,
                    "overlap": round(best_ratio, 4),
                    "members": members,
                }
            )
        else:
            new_items.append({"key": key, "members": members})

    removed = [
        {"key": bk, "members": list(baseline[bk].get("members") or [])}
        for bk in sorted(baseline)
        if bk not in matched_base
    ]
    ok = not new_items

    if args.json:
        sys.stdout.write(
            json.dumps(
                {
                    "ok": ok,
                    "candidates": len(current),
                    "unchanged": len(unchanged),
                    "new": new_items,
                    "changed": changed,
                    "removed": removed,
                    "skipped": False,
                },
                ensure_ascii=False,
            )
            + "\n"
        )
    elif not args.quiet or not ok:
        sys.stdout.write(
            f"self_check: 候选 {len(current)} 个（基线内 {len(unchanged)}，"
            f"成员变化 {len(changed)}，新增 {len(new_items)}，消失 {len(removed)}）\n"
        )
        for item in changed:
            sys.stdout.write(
                f"  [成员变化] {item['key']} ~ 基线 {item['baseline_key']}（重叠 {item['overlap']:.0%}） "
                + "; ".join(item["members"][:4])
                + "\n"
            )
        for item in new_items:
            sys.stdout.write(
                f"  [新候选] {item['key']}  " + "; ".join(item["members"][:4]) + "\n"
            )
        if not ok:
            sys.stdout.write(
                "  → 先人工判断：真问题就修代码；误报/可接受则确认后 --update-baseline\n"
            )
    return EXIT_OK if ok else EXIT_FINDINGS


if __name__ == "__main__":
    raise SystemExit(main())
