#!/usr/bin/env python3
"""风险分级门禁（L1 入口，本地与 CI 同一份）：Rust-First 优先执行主干检查，Python 验证台按需。

tier:
  fast  （Rust 可用时）rust fmt/clippy + compileall + 架构 fitness / 护栏自测 / 规则编号一致性
  full  fast + rust cargo test + 全部 Python 验证台单测 + cli smoke（默认：判断不了改动时）
  deep  full + Rust self_check.py（自动跳过缺工具）+ bench smoke

规则（docs/zh/contributing/quality-gates.md「风险分级」）：
  * 改到 HIGH_RISK 路径        → deep
  * 只改文档（docs/、*.md）     → fast
  * 其他                        → full

用法：
  python3 scripts/gate.py                        # 自动：工作区 vs HEAD
  python3 scripts/gate.py --changed-from origin/main
  python3 scripts/gate.py --force deep
"""
import argparse
import os
import re
import shutil
import subprocess
import sys

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)
from _repo import ROOT, SRC, WORKBENCH  # noqa: E402

HIGH_RISK = (
    # 主干交付（Rust）与跨语言规范/夹具
    "rust/",
    "spec/",
    "fixtures/",
    # Python 算法验证台
    "workbench/src/divergence/",
    # 规则/护栏/门禁自身：改它们必须跑满
    "AGENTS.md",
    "docs/en/contributing/architecture.md",
    "docs/zh/contributing/architecture.md",
    ".github/workflows/",
    ".githooks/",
    "examples/self-check/",
    "workbench/tests/test_architecture.py",
    "workbench/tests/test_guardrails.py",
    "workbench/tests/test_invariants.py",
    "scripts/ci.sh",
    "scripts/gate.py",
    "scripts/self_check.py",
    "scripts/_repo.py",
    "scripts/install.sh",
    "scripts/e2e_acceptance.py",
)
CAPABILITY_PATHS = (
    "rust/src/cli/",
    "rust/src/adapters/",
    "rust/src/render.rs",
    "rust/src/judge/",
    "rust/src/doctor.rs",
    "rust/src/settings.rs",
    "rust/src/store.rs",
    "rust/src/config.rs",
    "rust/src/protocol.rs",
    "spec/protocol.json",
)
TEST_PATHS = (
    "rust/tests/",
    "scripts/e2e_acceptance.py",
    "workbench/tests/",
)
DOC_ONLY = re.compile(r"^(?:docs/|.*\.md$)")
TIERS = ("fast", "full", "deep")
_TIER_RANK = {"fast": 0, "full": 1, "deep": 2}


def _env():
    env = dict(os.environ)
    old = env.get("PYTHONPATH", "")
    parts = [WORKBENCH, SRC] + ([old] if old else [])
    env["PYTHONPATH"] = os.pathsep.join(parts)
    return env


def _cargo_enabled():
    return bool(shutil.which("cargo")) and os.environ.get("DV_SKIP_CARGO") != "1"


def changed_files(base):
    """相对 base 的改动（含已暂存/未暂存/未跟踪）。git 不可用时返回 None。"""
    cmds = [
        ["git", "-C", ROOT, "diff", "--name-only", base],
        ["git", "-C", ROOT, "ls-files", "--others", "--exclude-standard"],
    ]
    out = set()
    for cmd in cmds:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True)
        if proc.returncode != 0:
            return None
        for line in proc.stdout.splitlines():
            line = line.strip()
            if line:
                out.add(line.replace(os.sep, "/"))
    return out


def classify(changed):
    if changed is None:
        return "full", ["无法读取改动范围（git 不可用/无 base），按 full 跑"]
    if not changed:
        return "full", ["改动范围为空，按 full 跑（保守）"]
    high = sorted(p for p in changed
                  if any(p == h or p.startswith(h) for h in HIGH_RISK))
    if high:
        return "deep", ["改到高风险路径：" + ", ".join(high)]
    docs_only = [p for p in changed if DOC_ONLY.match(p)]
    if len(docs_only) == len(changed):
        return "fast", ["只改文档：" + ", ".join(sorted(docs_only))]
    return "full", ["常规改动：" + ", ".join(sorted(changed))]


def check_capability_tests(changed):
    """INV-11 机械守卫：改动对外能力代码时，必须同步改动至少一个测试文件（无豁免开关）。"""
    if changed is None:
        return False, "INV-11 违例：无法读取 git 改动范围（请检查 --changed-from 基线是否已 fetch）"
    if not changed:
        return True, ""
    cap = sorted(
        p for p in changed
        if any(p == c or p.startswith(c) for c in CAPABILITY_PATHS)
    )
    if not cap:
        return True, ""
    tests = [
        p for p in changed
        if any(p == t or p.startswith(t) for t in TEST_PATHS)
    ]
    if tests:
        return True, ""
    return (
        False,
        "INV-11 违例：改动了对外能力代码（%s）但未同步改动任何测试文件（%s）"
        % (", ".join(cap), ", ".join(TEST_PATHS)),
    )


def _run(title, cmd, env=None, quiet_stdout=False):
    print("== %s ==" % title)
    proc = subprocess.run(cmd, cwd=ROOT, env=env,
                          stdout=subprocess.DEVNULL if quiet_stdout else None)
    if proc.returncode != 0:
        raise SystemExit(proc.returncode)


def run_fast(py):
    if _cargo_enabled():
        _run("rust fmt", ["cargo", "fmt", "--manifest-path", "rust/Cargo.toml", "--check"])
        _run("rust clippy", ["cargo", "clippy", "--manifest-path", "rust/Cargo.toml",
                             "--all-targets", "--locked", "--", "-D", "warnings"])
    env = _env()
    _run("compile", [py, "-m", "compileall", "-q", "workbench/src", "workbench/tests", "scripts"])
    _run("fast checks（架构 fitness + 护栏自测 + 规则编号）",
         [py, "-m", "unittest", "tests.test_architecture", "tests.test_guardrails",
          "tests.test_invariants"], env=env)


def run_full(py):
    if _cargo_enabled():
        _run("rust test", ["cargo", "test", "--manifest-path", "rust/Cargo.toml", "--locked"])
    env = _env()
    _run("tests（workbench 全部）",
         [py, "-m", "unittest", "discover", "-s", "workbench/tests", "-t", "workbench"],
         env=env)
    _run("cli smoke", [py, "-m", "divergence", "--help"], env=env, quiet_stdout=True)


def run_deep(py):
    # scripts/self_check.py 已切 Rust dv 二进制（纯标准库，不依赖 workbench/）
    _run("self-check（Rust dv polyglot 自检；缺二进制/工具时跳过）",
         [py, "scripts/self_check.py", "--quiet", "--allow-missing"])
    env = _env()
    _run("bench smoke（离线 fixture）",
         [py, "-m", "divergence", "bench", "--index",
          "fixtures/tiny/index.scip", "--quiet", "--json"], env=env,
         quiet_stdout=True)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="gate.py", description="风险分级门禁（Rust-First）")
    ap.add_argument("--changed-from", default="HEAD",
                    help="对比基线（默认 HEAD；CI PR 传 origin/<base>）")
    ap.add_argument("--force", choices=TIERS, default="",
                    help="强制指定层级，跳过自动判断")
    ap.add_argument("--check-capability-tests", action="store_true",
                    help="仅执行 INV-11 能力变更 ↔ 测试同步检查")
    args = ap.parse_args(argv)
    py = os.environ.get("PYTHON", sys.executable)

    changed = changed_files(args.changed_from)
    if args.check_capability_tests:
        ok, msg = check_capability_tests(changed)
        if not ok:
            print(msg, file=sys.stderr)
            return 1
        print("gate: INV-11 capability-test check OK")
        return 0

    if args.force:
        tier, reasons = args.force, ["--force %s" % args.force]
    else:
        ok, msg = check_capability_tests(changed)
        if not ok:
            print(msg, file=sys.stderr)
            return 1
        tier, reasons = classify(changed)
    print("gate: tier=%s" % tier)
    for reason in reasons:
        print("  - %s" % reason)

    run_fast(py)
    if _TIER_RANK[tier] >= _TIER_RANK["full"]:
        run_full(py)
    if _TIER_RANK[tier] >= _TIER_RANK["deep"]:
        run_deep(py)
    print("gate: OK (%s)" % tier)
    return 0


if __name__ == "__main__":
    sys.exit(main())
