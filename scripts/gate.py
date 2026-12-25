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
from pathlib import Path

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)
from _repo import ROOT, SRC, WORKBENCH  # noqa: E402
from parity_check import REQUIRED_BACKENDS as REQUIRED_AST_BACKENDS  # noqa: E402
from parity_check import _all_ts_ready as _all_ast_ready  # noqa: E402
from parity_check import _git_common_dir_parent, _probe_python_backends  # noqa: E402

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
    "scripts/parity_check.py",
    "scripts/self_check.py",
    "scripts/_repo.py",
    "scripts/install.sh",
    "scripts/e2e_acceptance.py",
)
CAPABILITY_PATHS = (
    "rust/src/cli/",
    "rust/src/adapters/",
    "rust/src/algo/",
    "rust/src/ast_engine.rs",
    "rust/src/langs.rs",
    "rust/src/dataset.rs",
    "rust/src/render.rs",
    "rust/src/judge/",
    "rust/src/doctor.rs",
    "rust/src/settings.rs",
    "rust/src/store.rs",
    "rust/src/config.rs",
    "rust/src/protocol.rs",
    "workbench/src/divergence/algorithms/",
    "workbench/src/divergence/langs.py",
    "spec/protocol.json",
    "spec/ast_ir.json",
    "spec/languages.json",
)
TEST_PATHS = (
    "rust/tests/",
    "fixtures/ast_cases.json",
    "scripts/e2e_acceptance.py",
    "scripts/parity_check.py",
    "workbench/tests/",
)
DOC_ONLY = re.compile(r"^(?:docs/|.*\.md$)")
TIERS = ("fast", "full", "deep")
_TIER_RANK = {"fast": 0, "full": 1, "deep": 2}


def _env(require_ast=False):
    env = dict(os.environ)
    old = env.get("PYTHONPATH", "")
    parts = [WORKBENCH, SRC] + ([old] if old else [])
    env["PYTHONPATH"] = os.pathsep.join(parts)
    if require_ast:
        env["DV_REQUIRE_AST"] = "1"
    return env


def _probe_ast_backends(py):
    return _probe_python_backends(Path(py))


def resolve_python(explicit=None):
    """按优先级解析带完整 4 语种 tree-sitter 的 Python 解释器。

    设 DV_NO_VENV_AUTO=1 时禁用 workbench/.venv 自动发现（供负向护栏测试使用）。
    """
    primary = explicit or os.environ.get("PYTHON") or sys.executable
    candidates = [primary]
    if os.environ.get("DV_NO_VENV_AUTO") != "1":
        local_venv = os.path.join(ROOT, "workbench", ".venv", "bin", "python")
        if local_venv not in candidates:
            candidates.append(local_venv)
        common_parent = _git_common_dir_parent(Path(ROOT))
        if common_parent is not None:
            shared_venv = os.path.join(str(common_parent), "workbench", ".venv", "bin", "python")
            if shared_venv not in candidates:
                candidates.append(shared_venv)

    first_backends = None
    first_seen = False
    for cand in candidates:
        if not os.path.exists(cand):
            continue
        backends, _err = _probe_ast_backends(cand)
        if not first_seen:
            first_backends = backends
            first_seen = True
        if _all_ast_ready(backends):
            return cand, backends
    return primary, first_backends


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


def run_fast(py, backends=None):
    if backends is None:
        backends, _err = _probe_ast_backends(py)
    if not _all_ast_ready(backends):
        msg = (
            "unverified (missing tree-sitter): need %s for %s, got %r"
            % (REQUIRED_AST_BACKENDS, py, backends)
        )
        if os.environ.get("DV_REQUIRE_AST") == "1":
            print("ERROR: DV_REQUIRE_AST=1 %s" % msg, file=sys.stderr)
            raise SystemExit(2)
        print("WARNING: %s" % msg, file=sys.stderr)
    if _cargo_enabled():
        _run("rust fmt", ["cargo", "fmt", "--manifest-path", "rust/Cargo.toml", "--check"])
        _run("rust clippy", ["cargo", "clippy", "--manifest-path", "rust/Cargo.toml",
                             "--all-targets", "--locked", "--", "-D", "warnings"])
    env = _env()
    _run("compile", [py, "-m", "compileall", "-q", "workbench/src", "workbench/tests", "scripts"])
    _run("fast checks（架构 fitness + 护栏自测 + 规则编号）",
         [py, "-m", "unittest", "tests.test_architecture", "tests.test_guardrails",
          "tests.test_invariants"], env=env)


def run_full(py, require_ast=False):
    if _cargo_enabled():
        _run("rust test", ["cargo", "test", "--manifest-path", "rust/Cargo.toml", "--locked"])
    env = _env(require_ast=require_ast)
    _run("tests（workbench 全部）",
         [py, "-m", "unittest", "discover", "-s", "workbench/tests", "-t", "workbench"],
         env=env)
    _run("cli smoke", [py, "-m", "divergence", "--help"], env=env, quiet_stdout=True)


def run_deep(py, backends=None):
    if backends is None:
        backends, _err = _probe_ast_backends(py)
    if not _all_ast_ready(backends):
        print(
            "ERROR: deep gate requires tree-sitter for all of %s (got %r from %s)"
            % (REQUIRED_AST_BACKENDS, backends, py),
            file=sys.stderr,
        )
        raise SystemExit(2)
    env = _env(require_ast=True)
    self_check_cmd = [py, "scripts/self_check.py", "--quiet", "--allow-missing"]
    if _cargo_enabled():
        debug_bin = os.path.join("rust", "target", "debug", "dv")
        _run("rust build debug dv",
             ["cargo", "build", "--manifest-path", "rust/Cargo.toml", "--locked", "--bin", "dv"])
        _run("parity check（Rust dv vs Python workbench, 10/10）",
             [py, "scripts/parity_check.py", "--bin", debug_bin, "--python", py], env=env)
        self_check_cmd.extend(["--bin", debug_bin])
    # scripts/self_check.py 已切 Rust dv 二进制（纯标准库，不依赖 workbench/）
    _run("self-check（Rust dv polyglot 自检；缺二进制/工具时跳过）", self_check_cmd)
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

    py, backends = resolve_python()
    is_deep = _TIER_RANK[tier] >= _TIER_RANK["deep"]
    if is_deep and not _all_ast_ready(backends):
        print(
            "ERROR: deep gate requires tree-sitter for all of %s (got %r from %s)"
            % (REQUIRED_AST_BACKENDS, backends, py),
            file=sys.stderr,
        )
        return 2

    run_fast(py, backends=backends)
    if _TIER_RANK[tier] >= _TIER_RANK["full"]:
        run_full(py, require_ast=is_deep)
    if is_deep:
        run_deep(py, backends=backends)
    print("gate: OK (%s)" % tier)
    return 0


if __name__ == "__main__":
    sys.exit(main())
