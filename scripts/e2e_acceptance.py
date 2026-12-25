#!/usr/bin/env python3
"""L2 real-indexer end-to-end acceptance suite for `dv` (NO `--index` bypasses).

Covers 9 mandatory scenarios against REAL `rust-analyzer`, `scip-python`, and
`scip-typescript` indexers:
  1. Standalone Rust (non-git)
  2. Standalone Python (non-git)
  3. Standalone TypeScript nested subproject (`web/tsconfig.json`, non-git)
  4. Polyglot 3-language repo (Rust + Python + TypeScript, non-git)
  5. Real failure paths (TS missing tsconfig, broken Cargo.toml, non-git snapshot/--changed)
  6. Zero-config scan of THIS repository root (no `--config`, no `--index`)
  7. Full Git workflow (doctor -> scan -> report x4 -> REVIEW.md/bundles -> verdict ->
     partial/all mute pr-md -> corrupt feedback exit 2 -> snapshot -> diff -> eval -> bench)
  8. `scripts/install.sh` local HTTP install + tampered SHA256SUMS rejection (when `--dist-dir` set)
  9. Bare-env `dv doctor` (empty repo exit 0 WARN; Rust repo without indexers exit 3 FAIL)

Stdlib only; exits non-zero on ANY failure.
"""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parent.parent

RUST_LIB = "pub mod cart;\npub mod checkout;\npub mod shipping;\n"
RUST_SHIPPING = """\
pub struct Package {
    pub weight_kg: f64,
    pub express: bool,
}

pub fn shipping_fee(pkg: &Package) -> f64 {
    let base = if pkg.express { 25.0 } else { 10.0 };
    base + pkg.weight_kg * 3.0
}
"""
RUST_CART = """\
pub struct Order {
    pub subtotal: f64,
    pub region: &'static str,
}

pub fn cart_tax(order: &Order) -> f64 {
    let rate = if order.region == "CN" { 0.13 } else { 0.08 };
    (order.subtotal * rate).round()
}
"""
RUST_CHECKOUT = """\
use crate::cart::Order;

pub fn checkout_tax(order: &Order) -> f64 {
    let rate = if order.region == "CN" { 0.13 } else { 0.13 };
    (order.subtotal * rate).round()
}
"""

PY_CART = """\
class Order:
    subtotal: float
    region: str


def cart_tax(order: Order) -> int:
    rate = 0.13 if order.region == "CN" else 0.08
    return round(order.subtotal * rate)
"""
PY_CHECKOUT = """\
from .cart import Order


def checkout_tax(order: Order) -> int:
    rate = 0.13 if order.region == "CN" else 0.13
    return round(order.subtotal * rate)
"""

PY_BILLING_A = """\
class Invoice:
    amount: float
    tier: str


def billing_fee_a(inv: Invoice) -> int:
    rate = 0.05 if inv.tier == "PRO" else 0.02
    return round(inv.amount * rate)
"""
PY_BILLING_B = """\
from .billing_a import Invoice


def billing_fee_b(inv: Invoice) -> int:
    rate = 0.05 if inv.tier == "PRO" else 0.04
    return round(inv.amount * rate)
"""

PY_SHIPPING = """\
class Package:
    weight_kg: float
    express: bool


def shipping_fee(pkg: Package) -> float:
    base = 25.0 if pkg.express else 10.0
    return base + pkg.weight_kg * 3.0
"""

TS_SHIPPING = """\
export interface Package {
  weightKg: number;
  express: boolean;
}

export function shippingFee(pkg: Package): number {
  const base = pkg.express ? 25 : 10;
  return base + pkg.weightKg * 3;
}
"""

TS_CONFIG = json.dumps(
    {
        "compilerOptions": {
            "target": "ES2020",
            "module": "ESNext",
            "strict": True,
        }
    },
    indent=2,
)
TS_CART = """\
export interface Order {
  subtotal: number;
  region: string;
}

export function cartTax(order: Order): number {
  const rate = order.region === "CN" ? 0.13 : 0.08;
  return Math.round(order.subtotal * rate);
}
"""
TS_CHECKOUT = """\
import { Order } from "./cart";

export function checkoutTax(order: Order): number {
  const rate = order.region === "CN" ? 0.13 : 0.13;
  return Math.round(order.subtotal * rate);
}
"""


def write_file(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def run_cmd(
    args: list[str],
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    timeout: int = 300,
) -> subprocess.CompletedProcess[str]:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    return subprocess.run(
        args,
        cwd=str(cwd) if cwd else None,
        env=merged_env,
        text=True,
        capture_output=True,
        timeout=timeout,
    )


def assert_true(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def load_candidates(work_dir: Path) -> list[dict[str, Any]]:
    path = work_dir / "30-candidates" / "candidates.jsonl"
    assert_true(path.is_file(), f"missing {path}")
    items = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            items.append(json.loads(line))
    return items


def check_review_and_bundles(work_dir: Path, expected_count: int) -> None:
    review = work_dir / "REVIEW.md"
    assert_true(review.is_file(), f"missing {review}")
    rtxt = review.read_text(encoding="utf-8")
    assert_true("prompt_sha" in rtxt, "REVIEW.md missing prompt_sha")
    assert_true("R-A" in rtxt and "R-B" in rtxt and "R-C" in rtxt, "REVIEW.md missing R-A/B/C")

    bdir = work_dir / "40-bundles"
    md_files = sorted(bdir.glob("*.md"))
    assert_true(
        len(md_files) == expected_count,
        f"expected {expected_count} bundle md files, got {len(md_files)}",
    )
    for bf in md_files:
        txt = bf.read_text(encoding="utf-8")
        assert_true(
            not re.search(r"^- cid:", txt, re.MULTILINE),
            f"INV-2 violation: bundle {bf.name} contains cid line",
        )


def write_rust_fixture(root: Path) -> None:
    write_file(
        root / "Cargo.toml",
        '[package]\nname = "rust_demo"\nversion = "0.1.0"\nedition = "2021"\n',
    )
    write_file(root / "src" / "lib.rs", RUST_LIB)
    write_file(root / "src" / "cart.rs", RUST_CART)
    write_file(root / "src" / "checkout.rs", RUST_CHECKOUT)
    write_file(root / "src" / "shipping.rs", RUST_SHIPPING)


def write_python_fixture(root: Path) -> None:
    write_file(root / "pkg" / "__init__.py", "")
    write_file(root / "pkg" / "cart.py", PY_CART)
    write_file(root / "pkg" / "checkout.py", PY_CHECKOUT)
    write_file(root / "pkg" / "shipping.py", PY_SHIPPING)


def write_ts_nested_fixture(root: Path) -> None:
    write_file(root / "web" / "tsconfig.json", TS_CONFIG)
    write_file(root / "web" / "src" / "cart.ts", TS_CART)
    write_file(root / "web" / "src" / "checkout.ts", TS_CHECKOUT)
    write_file(root / "web" / "src" / "shipping.ts", TS_SHIPPING)


def scenario_1_standalone_rust(dv: str, base: Path) -> str:
    repo = base / "s1-rust"
    write_rust_fixture(repo)
    assert_true(not (repo / ".git").exists(), "must be non-git")

    res = run_cmd([dv, "--lang", "en", "scan", "--repo", str(repo), "--json"])
    assert_true(res.returncode == 0, f"scan failed ({res.returncode}): {res.stderr}\n{res.stdout}")
    summary = json.loads(res.stdout)
    assert_true(summary["adapter"] == "scip-rust", f"adapter={summary['adapter']}")
    assert_true(summary["docs"] >= 2, f"docs={summary['docs']}")
    assert_true(summary["units"] >= 2, f"units={summary['units']}")
    assert_true(summary["candidates"] >= 1, f"candidates={summary['candidates']}")
    assert_true(summary["bundles"] == summary["candidates"], "bundles != candidates")
    assert_true(not summary.get("warnings"), f"unexpected warnings: {summary.get('warnings')}")

    work = repo / ".divergence" / "work"
    check_review_and_bundles(work, summary["candidates"])

    rep = run_cmd([dv, "--lang", "en", "report", "--repo", str(repo)])
    assert_true(rep.returncode == 0, f"report failed: {rep.stderr}")
    assert_true("numeric_diff(0.08)" in rep.stdout, f"missing numeric_diff badge:\n{rep.stdout}")
    return f"docs={summary['docs']} units={summary['units']} cand={summary['candidates']}"


def scenario_2_standalone_python(dv: str, base: Path) -> str:
    repo = base / "s2-python"
    write_python_fixture(repo)
    assert_true(not (repo / ".git").exists(), "must be non-git")

    res = run_cmd([dv, "--lang", "en", "scan", "--repo", str(repo), "--json"])
    assert_true(res.returncode == 0, f"scan failed ({res.returncode}): {res.stderr}\n{res.stdout}")
    summary = json.loads(res.stdout)
    assert_true(summary["adapter"] == "scip-python", f"adapter={summary['adapter']}")
    assert_true(summary["docs"] >= 2, f"docs={summary['docs']}")
    assert_true(summary["units"] >= 2, f"units={summary['units']}")
    assert_true(summary["candidates"] >= 1, f"candidates={summary['candidates']}")
    assert_true(summary["bundles"] == summary["candidates"], "bundles != candidates")
    assert_true(not summary.get("warnings"), f"unexpected warnings: {summary.get('warnings')}")
    check_review_and_bundles(repo / ".divergence" / "work", summary["candidates"])
    return f"docs={summary['docs']} units={summary['units']} cand={summary['candidates']}"


def scenario_3_standalone_ts_nested(dv: str, base: Path) -> str:
    repo = base / "s3-ts-nested"
    write_ts_nested_fixture(repo)
    assert_true(not (repo / ".git").exists(), "must be non-git")
    assert_true(not (repo / "tsconfig.json").exists(), "must have no root tsconfig.json")

    res = run_cmd([dv, "--lang", "en", "scan", "--repo", str(repo), "--json"])
    assert_true(res.returncode == 0, f"scan failed ({res.returncode}): {res.stderr}\n{res.stdout}")
    summary = json.loads(res.stdout)
    assert_true(summary["adapter"] == "scip-typescript", f"adapter={summary['adapter']}")
    assert_true(summary["docs"] >= 2, f"docs={summary['docs']}")
    assert_true(summary["units"] >= 2, f"units={summary['units']}")
    assert_true(summary["candidates"] >= 1, f"candidates={summary['candidates']}")
    assert_true(summary["bundles"] == summary["candidates"], "bundles != candidates")
    assert_true(not summary.get("warnings"), f"unexpected warnings: {summary.get('warnings')}")

    cands = load_candidates(repo / ".divergence" / "work")
    all_members = [m for c in cands for m in c["members"]]
    assert_true(
        any(m.startswith("web/src/") for m in all_members),
        f"expected web/src/ members, got: {all_members}",
    )
    check_review_and_bundles(repo / ".divergence" / "work", summary["candidates"])
    return f"docs={summary['docs']} units={summary['units']} cand={summary['candidates']}"


def scenario_4_polyglot_3_lang(dv: str, base: Path) -> str:
    repo = base / "s4-polyglot"
    write_rust_fixture(repo / "crates" / "core")
    write_python_fixture(repo / "py_svc")
    write_ts_nested_fixture(repo)
    assert_true(not (repo / ".git").exists(), "must be non-git")

    res = run_cmd([dv, "--lang", "en", "scan", "--repo", str(repo), "--json"])
    assert_true(res.returncode == 0, f"scan failed ({res.returncode}): {res.stderr}\n{res.stdout}")
    summary = json.loads(res.stdout)
    assert_true(
        summary["adapter"] == "scip-python+scip-rust+scip-typescript",
        f"adapter={summary['adapter']}",
    )
    assert_true(summary["candidates"] >= 3, f"candidates={summary['candidates']}")
    assert_true(not summary.get("warnings"), f"unexpected warnings: {summary.get('warnings')}")

    cands = load_candidates(repo / ".divergence" / "work")
    members = [m for c in cands for m in c["members"]]
    for ext in (".rs:", ".py:", ".ts:"):
        assert_true(
            any(ext in m for m in members),
            f"polyglot fake-pass: missing {ext} candidate members in {members}",
        )
    check_review_and_bundles(repo / ".divergence" / "work", summary["candidates"])
    return f"adapter={summary['adapter']} cand={summary['candidates']}"


def scenario_5_failure_paths(dv: str, base: Path) -> str:
    # 5a: pure TS directory without tsconfig.json
    bare_ts = base / "s5a-bare-ts"
    write_file(bare_ts / "src" / "a.ts", TS_CART)
    r5a = run_cmd([dv, "--lang", "en", "scan", "--repo", str(bare_ts)])
    assert_true(r5a.returncode == 2, f"5a expected rc=2, got {r5a.returncode}: {r5a.stderr}")
    assert_true("tsconfig.json" in r5a.stderr, f"5a missing tsconfig.json hint: {r5a.stderr}")

    # 5b: broken Cargo.toml in scope must fail loudly with real root cause
    broken_rs = base / "s5b-broken-rs"
    write_file(
        broken_rs / "crates" / "broken" / "Cargo.toml",
        '[package]\nname = "broken"\nversion = "0.1.0"\nedition = "2021"\n',
    )
    write_file(broken_rs / "crates" / "broken" / "src" / "foo.rs", "pub fn f() {}\n")
    r5b = run_cmd([dv, "--lang", "en", "scan", "--repo", str(broken_rs)])
    assert_true(r5b.returncode == 2, f"5b expected rc=2, got {r5b.returncode}: {r5b.stderr}")
    assert_true(
        "crates/broken" in r5b.stderr,
        f"5b missing failing crate path: {r5b.stderr}",
    )
    assert_true(
        "no targets" in r5b.stderr or "Failed to load" in r5b.stderr,
        f"5b missing root cause: {r5b.stderr}",
    )
    assert_true(
        "__pthread_exit" not in r5b.stderr,
        f"5b leaked backtrace frame instead of root cause: {r5b.stderr}",
    )

    # 5c: non-git snapshot and --changed fail cleanly
    s1 = base / "s1-rust"
    assert_true(s1.is_dir(), "scenario 1 must run before 5c")
    r5c_snap = run_cmd([dv, "--lang", "en", "snapshot", "--repo", str(s1)])
    assert_true(r5c_snap.returncode == 2, f"5c snapshot rc={r5c_snap.returncode}")
    assert_true(
        "not a git repository" in r5c_snap.stderr.lower(),
        f"5c snapshot stderr={r5c_snap.stderr}",
    )
    r5c_chg = run_cmd([dv, "--lang", "en", "report", "--repo", str(s1), "--changed", "HEAD"])
    assert_true(r5c_chg.returncode == 2, f"5c --changed rc={r5c_chg.returncode}")
    assert_true(
        "not a git repository" in r5c_chg.stderr.lower(),
        f"5c --changed stderr={r5c_chg.stderr}",
    )
    return "5a/5b/5c verified"


def scenario_6_repo_root_zero_config(dv: str, base: Path) -> str:
    out_dir = base / "s6-self-work"
    res = run_cmd(
        [dv, "--lang", "en", "scan", "--repo", str(REPO_ROOT), "--out", str(out_dir), "--json"]
    )
    assert_true(res.returncode == 0, f"repo root scan failed ({res.returncode}): {res.stderr}")
    summary = json.loads(res.stdout)
    assert_true("scip-rust" in summary["adapter"], f"adapter={summary['adapter']}")
    assert_true("scip-python" in summary["adapter"], f"adapter={summary['adapter']}")
    assert_true(summary["docs"] > 50, f"docs={summary['docs']}")
    assert_true(summary["units"] > 100, f"units={summary['units']}")
    assert_true(summary["candidates"] > 0, f"candidates={summary['candidates']}")
    warnings = summary.get("warnings") or []
    assert_true(
        any("scip-typescript" in w and "tsconfig.json" in w for w in warnings),
        f"expected explicit scip-typescript warning for examples/shop, got: {warnings}",
    )
    return f"adapter={summary['adapter']} docs={summary['docs']} units={summary['units']} cand={summary['candidates']}"


def scenario_7_full_git_workflow(dv: str, base: Path) -> str:
    repo = base / "s7-git-wf"
    write_python_fixture(repo)
    assert_true(run_cmd(["git", "init", "-b", "main"], cwd=repo).returncode == 0, "git init failed")
    assert_true(
        run_cmd(["git", "config", "user.email", "e2e@example.com"], cwd=repo).returncode == 0,
        "git config email failed",
    )
    assert_true(
        run_cmd(["git", "config", "user.name", "E2E"], cwd=repo).returncode == 0,
        "git config name failed",
    )
    assert_true(run_cmd(["git", "add", "."], cwd=repo).returncode == 0, "git add failed")
    assert_true(
        run_cmd(["git", "commit", "-m", "init"], cwd=repo).returncode == 0, "git commit failed"
    )

    doc = run_cmd([dv, "--lang", "en", "doctor", "--repo", str(repo), "--json"])
    assert_true(doc.returncode == 0, f"doctor failed: {doc.stdout} {doc.stderr}")
    checks = json.loads(doc.stdout)
    for row in checks:
        assert_true(row["ok"] is not False, f"doctor check failed: {row}")
        assert_true("=?" not in str(row["detail"]), f"doctor hid broken tool version: {row}")

    scan1 = run_cmd([dv, "--lang", "en", "scan", "--repo", str(repo), "--json"])
    assert_true(scan1.returncode == 0, f"scan1 failed: {scan1.stderr}")
    s1 = json.loads(scan1.stdout)
    assert_true(s1["candidates"] >= 1, f"scan1 candidates={s1['candidates']}")
    check_review_and_bundles(repo / ".divergence" / "work", s1["candidates"])

    for fmt in ("text", "md", "json", "pr-md"):
        rep = run_cmd([dv, "--lang", "en", "report", "--repo", str(repo), "--format", fmt])
        assert_true(rep.returncode == 0, f"report {fmt} failed: {rep.stderr}")
        assert_true(rep.stdout.strip() != "", f"report {fmt} empty")
        if fmt == "json":
            rj = json.loads(rep.stdout)
            key = rj["forks"][0]["key"]

    ver = run_cmd(
        [dv, "--lang", "en", "verdict", "--repo", str(repo), key, "--verdict", "unrelated", "--note", "e2e mute"]
    )
    assert_true(ver.returncode == 0, f"verdict failed: {ver.stderr}")
    rep_after = json.loads(
        run_cmd([dv, "--lang", "en", "report", "--repo", str(repo), "--format", "json"]).stdout
    )
    target = next(f for f in rep_after["forks"] if f["key"] == key)
    assert_true(target["state"] == "非分叉", f"expected 非分叉, got {target['state']}")

    sn1 = run_cmd([dv, "--lang", "en", "snapshot", "--repo", str(repo), "--json"])
    assert_true(sn1.returncode == 0, f"snapshot 1 failed: {sn1.stderr}")
    snap_a = json.loads(sn1.stdout)["name"]

    # Add second diverging pair and snapshot again
    write_file(repo / "pkg" / "billing_a.py", PY_BILLING_A)
    write_file(repo / "pkg" / "billing_b.py", PY_BILLING_B)
    assert_true(run_cmd(["git", "add", "pkg"], cwd=repo).returncode == 0, "git add 2 failed")
    assert_true(
        run_cmd(["git", "commit", "-m", "second"], cwd=repo).returncode == 0, "git commit 2 failed"
    )
    scan2 = run_cmd([dv, "--lang", "en", "scan", "--repo", str(repo), "--json"])
    assert_true(scan2.returncode == 0, f"scan2 failed: {scan2.stderr}")
    s2 = json.loads(scan2.stdout)
    assert_true(s2["candidates"] >= 2, f"expected >=2 candidates after adding pair, got {s2['candidates']}")

    # Partial mute: key is muted (非分叉), key2 is still unjudged -> pr-md MUST stay scan-only
    rep2_json = json.loads(
        run_cmd([dv, "--lang", "en", "report", "--repo", str(repo), "--format", "json"]).stdout
    )
    key2 = next(f["key"] for f in rep2_json["forks"] if f["key"] != key)
    pr_partial = run_cmd([dv, "--lang", "en", "report", "--repo", str(repo), "--format", "pr-md"])
    assert_true(pr_partial.returncode == 0, f"pr-md partial failed: {pr_partial.stderr}")
    assert_true("REVIEW.md" in pr_partial.stdout, f"partial mute broke scan-only: {pr_partial.stdout}")
    assert_true(key2 in pr_partial.stdout, f"active key2 missing in partial pr-md: {pr_partial.stdout}")
    assert_true(key not in pr_partial.stdout, f"muted key leaked in partial pr-md: {pr_partial.stdout}")
    assert_true("Muted 1" in pr_partial.stdout, f"muted count missing: {pr_partial.stdout}")

    # Mute key2 as well -> all-muted concise notice
    ver2 = run_cmd(
        [dv, "--lang", "en", "verdict", "--repo", str(repo), key2, "--verdict", "unrelated", "--note", "e2e mute 2"]
    )
    assert_true(ver2.returncode == 0, f"verdict 2 failed: {ver2.stderr}")
    pr_all_muted = run_cmd([dv, "--lang", "en", "report", "--repo", str(repo), "--format", "pr-md"])
    assert_true(pr_all_muted.returncode == 0, f"pr-md all-muted failed: {pr_all_muted.stderr}")
    assert_true(
        "muted" in pr_all_muted.stdout.lower() and "REVIEW.md" not in pr_all_muted.stdout,
        f"unexpected all-muted pr-md: {pr_all_muted.stdout}",
    )
    assert_true(key not in pr_all_muted.stdout and key2 not in pr_all_muted.stdout, "muted keys leaked")

    # Corrupt feedback.jsonl -> report & verdict must fail exit 2 without mutating file
    fb_path = repo / ".divergence" / "work" / "50-judge" / "feedback.jsonl"
    fb_backup = fb_path.read_bytes()
    bad_fb = fb_backup + b"<<<<<<< HEAD\nbroken\n"
    fb_path.write_bytes(bad_fb)
    try:
        r_bad = run_cmd([dv, "--lang", "en", "report", "--repo", str(repo)])
        assert_true(r_bad.returncode == 2, f"corrupt feedback report rc={r_bad.returncode}")
        v_bad = run_cmd(
            [dv, "--lang", "en", "verdict", "--repo", str(repo), key, "--verdict", "unrelated", "--note", "x"]
        )
        assert_true(v_bad.returncode == 2, f"corrupt feedback verdict rc={v_bad.returncode}")
        assert_true(fb_path.read_bytes() == bad_fb, "verdict mutated corrupt feedback.jsonl")
    finally:
        fb_path.write_bytes(fb_backup)

    sn2 = run_cmd([dv, "--lang", "en", "snapshot", "--repo", str(repo), "--json"])
    assert_true(sn2.returncode == 0, f"snapshot 2 failed: {sn2.stderr}")
    snap_b = json.loads(sn2.stdout)["name"]

    diff = run_cmd([dv, "--lang", "en", "diff", snap_a, snap_b, "--repo", str(repo), "--format", "json"])
    assert_true(diff.returncode in (0, 1), f"diff failed ({diff.returncode}): {diff.stderr}")
    dj = json.loads(diff.stdout)
    assert_true(dj["comparable"] is True, f"diff not comparable: {dj}")
    added = dj.get("diff", {}).get("new") or []
    assert_true(len(added) >= 1, f"diff missed added candidate: {dj}")
    assert_true(
        any("billing_" in m for item in added for m in (item.get("members") or [])),
        f"diff added items did not include billing pair: {added}",
    )

    # Verify --changed on a real feature branch touching ONLY billing_a.py
    assert_true(
        run_cmd(["git", "checkout", "-b", "feat-billing"], cwd=repo).returncode == 0,
        "git checkout feat-billing failed",
    )
    write_file(repo / "pkg" / "billing_a.py", PY_BILLING_A.replace("0.02", "0.03"))
    assert_true(run_cmd(["git", "add", "pkg"], cwd=repo).returncode == 0, "git add 3 failed")
    assert_true(
        run_cmd(["git", "commit", "-m", "tweak billing_a"], cwd=repo).returncode == 0,
        "git commit 3 failed",
    )
    scan3 = run_cmd([dv, "--lang", "en", "scan", "--repo", str(repo), "--json"])
    assert_true(scan3.returncode == 0, f"scan3 failed: {scan3.stderr}")
    chg_rep = run_cmd(
        [dv, "--lang", "en", "report", "--repo", str(repo), "--changed", "main", "--format", "json"]
    )
    assert_true(chg_rep.returncode in (0, 1), f"report --changed failed: {chg_rep.stderr}")
    chg_forks = json.loads(chg_rep.stdout).get("forks") or []
    assert_true(len(chg_forks) == 1, f"expected 1 changed fork for billing_a, got: {chg_forks}")
    assert_true(
        any("billing_a.py" in m for m in chg_forks[0]["members"]),
        f"changed fork missed billing_a.py: {chg_forks[0]}",
    )
    r_co = run_cmd(["git", "checkout", "main"], cwd=repo)
    assert_true(r_co.returncode == 0, f"git checkout main failed: {r_co.stderr}")

    labels = base / "s7-labels.jsonl"
    write_file(labels, json.dumps({"key": key, "label": "not_fork"}) + "\n")
    ev = run_cmd(
        [dv, "--lang", "en", "eval", "--repo", str(repo), "--snapshot", snap_b, "--labels", str(labels), "--json"]
    )
    assert_true(ev.returncode == 0, f"eval failed: {ev.stderr}")
    ej = json.loads(ev.stdout)
    assert_true(ej["labeled"] == 1, f"eval labeled={ej['labeled']}")
    assert_true(ej["precision_at"][0]["positive"] == 0, f"eval unexpected positive: {ej}")

    bench = run_cmd(
        [
            dv,
            "--lang",
            "en",
            "bench",
            "--repo",
            str(repo),
            "--index",
            str(repo / ".divergence" / "work" / "10-index" / "index.scip"),
            "--clones",
            "2",
            "--json",
        ]
    )
    assert_true(bench.returncode == 0, f"bench failed: {bench.stderr}")
    bj = json.loads(bench.stdout)
    assert_true(
        isinstance(bj.get("recall"), dict) and bool(bj["recall"]),
        f"bench missing recall map: {bench.stdout}",
    )
    return f"snap={snap_a}->{snap_b} new={len(added)} changed=1"


def scenario_8_install_sh(dist_dir: Path, base: Path) -> str:
    install_sh = REPO_ROOT / "scripts" / "install.sh"

    class QuietServer(http.server.ThreadingHTTPServer):
        allow_reuse_address = True

    class QuietHandler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            pass

    qh = functools.partial(QuietHandler, directory=str(dist_dir))
    srv = QuietServer(("127.0.0.1", 0), qh)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        inst_dir = base / "s8-bin"
        ok = run_cmd(
            ["sh", str(install_sh)],
            env={"DV_BASE_URL": f"http://127.0.0.1:{port}", "DV_INSTALL_DIR": str(inst_dir)},
        )
        assert_true(ok.returncode == 0, f"install.sh failed: {ok.stderr}\n{ok.stdout}")
        ver = run_cmd([str(inst_dir / "dv"), "--version"])
        assert_true(ver.returncode == 0 and "dv " in ver.stdout, f"bad installed dv: {ver.stdout}")

        # Tampered SHA256SUMS MUST fail
        bad_dir = base / "s8-bad-dist"
        shutil.copytree(dist_dir, bad_dir)
        sums = (bad_dir / "SHA256SUMS").read_text(encoding="utf-8")
        tampered = re.sub(r"^[0-9a-f]{64}", "0" * 64, sums, flags=re.MULTILINE)
        (bad_dir / "SHA256SUMS").write_text(tampered, encoding="utf-8")
        bad_qh = functools.partial(QuietHandler, directory=str(bad_dir))
        bad_srv = QuietServer(("127.0.0.1", 0), bad_qh)
        bad_port = bad_srv.server_address[1]
        bad_th = threading.Thread(target=bad_srv.serve_forever, daemon=True)
        bad_th.start()
        try:
            bad = run_cmd(
                ["sh", str(install_sh)],
                env={
                    "DV_BASE_URL": f"http://127.0.0.1:{bad_port}",
                    "DV_INSTALL_DIR": str(base / "s8-bad-bin"),
                },
            )
            assert_true(bad.returncode != 0, "install.sh accepted tampered SHA256SUMS!")
        finally:
            bad_srv.shutdown()
            bad_srv.server_close()
            bad_th.join(timeout=5)
        return "verified install + tampered SHA256 rejected"
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(timeout=5)


def scenario_9_bare_env_doctor(dv: str, base: Path) -> str:
    empty_dir = base / "s9-empty"
    empty_dir.mkdir(parents=True, exist_ok=True)
    tc_empty = base / "s9-tc-empty"
    tc_empty.mkdir(parents=True, exist_ok=True)
    s1_repo = base / "s1-rust"
    assert_true(s1_repo.is_dir(), "scenario 1 must run before S9")

    bare_env = {
        "PATH": str(tc_empty),
        "DIVERGENCE_TOOLCHAIN": str(tc_empty),
    }

    doc_empty = run_cmd([dv, "--lang", "en", "doctor", "--repo", str(empty_dir), "--json"], env=bare_env)
    assert_true(
        doc_empty.returncode == 0,
        f"bare empty doctor expected rc=0, got {doc_empty.returncode}: {doc_empty.stdout} {doc_empty.stderr}",
    )
    rows_empty = json.loads(doc_empty.stdout)
    adapter_row = next((r for r in rows_empty if r["name"] == "adapter"), None)
    assert_true(adapter_row is not None and adapter_row["ok"] is None, f"expected WARN adapter row: {rows_empty}")

    doc_rs = run_cmd([dv, "--lang", "en", "doctor", "--repo", str(s1_repo), "--json"], env=bare_env)
    assert_true(
        doc_rs.returncode == 3,
        f"bare rust doctor expected rc=3, got {doc_rs.returncode}: {doc_rs.stdout} {doc_rs.stderr}",
    )
    rows_rs = json.loads(doc_rs.stdout)
    rs_row = next((r for r in rows_rs if r["name"] == "adapter.scip-rust"), None)
    assert_true(rs_row is not None and rs_row["ok"] is False, f"expected FAIL scip-rust row: {rows_rs}")
    return "empty=0(WARN) rust-without-indexer=3(FAIL)"


def main() -> int:
    parser = argparse.ArgumentParser(description="L2 real-indexer E2E acceptance suite for dv")
    parser.add_argument(
        "--bin",
        dest="dv_bin",
        default=os.environ.get("DV_BIN", str(REPO_ROOT / "rust" / "target" / "release" / "dv")),
        help="Path to the dv binary under test",
    )
    parser.add_argument(
        "--dist-dir",
        default="",
        help="Optional directory with dv-<target>.tar.gz and SHA256SUMS to test scripts/install.sh",
    )
    parser.add_argument("--keep-temp", action="store_true", help="Keep temporary workspace")
    args = parser.parse_args()

    dv = str(Path(args.dv_bin).resolve())
    assert_true(Path(dv).is_file(), f"dv binary not found: {dv}")

    base = Path(tempfile.mkdtemp(prefix="dv-e2e-"))
    results: list[tuple[str, str, str]] = []
    failed = False
    scenarios: list[tuple[str, Callable[[], str]]] = [
        ("S1 standalone Rust (non-git)", lambda: scenario_1_standalone_rust(dv, base)),
        ("S2 standalone Python (non-git)", lambda: scenario_2_standalone_python(dv, base)),
        ("S3 standalone TS nested (non-git)", lambda: scenario_3_standalone_ts_nested(dv, base)),
        ("S4 polyglot Rust+Py+TS (non-git)", lambda: scenario_4_polyglot_3_lang(dv, base)),
        ("S5 real failure paths", lambda: scenario_5_failure_paths(dv, base)),
        ("S6 repo root zero-config scan", lambda: scenario_6_repo_root_zero_config(dv, base)),
        ("S7 full Git CLI workflow", lambda: scenario_7_full_git_workflow(dv, base)),
        ("S9 bare-env doctor", lambda: scenario_9_bare_env_doctor(dv, base)),
    ]
    if args.dist_dir:
        dist_path = Path(args.dist_dir).resolve()
        scenarios.append(("S8 install.sh HTTP + SHA256", lambda: scenario_8_install_sh(dist_path, base)))

    try:
        for name, fn in scenarios:
            try:
                detail = fn()
                results.append(("PASS", name, detail))
                print(f"[PASS] {name}: {detail}", flush=True)
            except Exception as exc:  # noqa: BLE001
                failed = True
                results.append(("FAIL", name, str(exc)))
                print(f"[FAIL] {name}: {exc}", file=sys.stderr, flush=True)
    finally:
        if not args.keep_temp:
            shutil.rmtree(base, ignore_errors=True)

    passed = sum(1 for st, _, _ in results if st == "PASS")
    print(f"\nE2E summary: {passed}/{len(results)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
