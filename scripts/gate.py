#!/usr/bin/env python3
"""风险分级门禁（L1 入口，本地与 CI 同一份）：按改动范围决定跑多深。

tier:
  fast  compileall + 架构 fitness + 护栏自测 + 规则编号一致性
  full  fast + 全部单测 + cli smoke                      （默认：判断不了改动时）
  deep  full + dv bench smoke（+ 配了 AI review 端点时跑 reviewer 回归集）

规则（docs/workflow.md「风险分级」）：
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
import subprocess
import sys

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)
from _repo import ROOT, SRC  # noqa: E402

HIGH_RISK = (
    "src/divergence/protocol.py",
    "src/divergence/config.py",
    "src/divergence/store.py",
    "src/divergence/settings.py",
    "src/divergence/pipeline.py",
    "src/divergence/cli.py",
    "src/divergence/bundle.py",
    "src/divergence/diff.py",
    "src/divergence/render.py",
    "src/divergence/profiles.py",
    "src/divergence/model.py",
    "src/divergence/eval.py",
    "src/divergence/layout.py",
    "src/divergence/params.py",
    "src/divergence/indexfile.py",
    "src/divergence/jsonio.py",
    "src/divergence/scipdesc.py",
    "src/divergence/files.py",
    "src/divergence/langs.py",
    "src/divergence/spec/",
    "src/divergence/dataset.py",
    "src/divergence/typedecl.py",
    "src/divergence/adapters/",
    "src/divergence/judge/",
    "src/divergence/algorithms/",
    # 规则/护栏/门禁自身：改它们必须跑满
    "AGENTS.md",
    "docs/architecture.md",
    ".github/workflows/",
    ".githooks/",
    "examples/self-check/",
    "tests/test_architecture.py",
    "tests/test_guardrails.py",
    "tests/test_invariants.py",
    "tests/test_review_tooling.py",
    "scripts/ci.sh",
    "scripts/gate.py",
    "scripts/ai_review.py",
    "scripts/review_eval.py",
    "scripts/review_eval_cases.jsonl",
    "scripts/self_check.py",
    "scripts/_repo.py",
)
DOC_ONLY = re.compile(r"^(?:docs/|.*\.md$)")
TIERS = ("fast", "full", "deep")
_TIER_RANK = {"fast": 0, "full": 1, "deep": 2}


def _env():
    env = dict(os.environ)
    old = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = SRC + (os.pathsep + old if old else "")
    return env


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


def _run(title, cmd, env=None, quiet_stdout=False):
    print("== %s ==" % title)
    proc = subprocess.run(cmd, cwd=ROOT, env=env,
                          stdout=subprocess.DEVNULL if quiet_stdout else None)
    if proc.returncode != 0:
        raise SystemExit(proc.returncode)


def run_fast(py):
    env = _env()
    _run("compile", [py, "-m", "compileall", "-q", "src", "tests", "scripts"])
    _run("fast checks（架构 fitness + 护栏自测 + 规则编号）",
         [py, "-m", "unittest", "tests.test_architecture", "tests.test_guardrails",
          "tests.test_invariants"], env=env)


def run_full(py):
    env = _env()
    _run("tests（全部）", [py, "-m", "unittest", "discover", "-s", "tests", "-t", "."],
         env=env)
    _run("cli smoke", [py, "-m", "divergence", "--help"], env=env, quiet_stdout=True)


def run_deep(py):
    env = _env()
    _run("bench smoke（离线 fixture）",
         [py, "-m", "divergence", "bench", "--index",
          "tests/fixtures/tiny/index.json", "--quiet", "--json"], env=env,
         quiet_stdout=True)
    # scripts/self_check.py 已通过 _repo 添加 src；注入 PYTHONPATH=src 会改变
    # scip-python (Pyright) 解析 scripts/*.py 的导入符号，与 CI self-check 不一致
    _run("self-check（scip-python 自检；工具缺失时跳过）",
         [py, "scripts/self_check.py", "--quiet", "--allow-missing"])
    if env.get("AI_REVIEW_BASE_URL") and env.get("AI_REVIEW_MODEL"):
        _run("reviewer 回归集（review_eval）",
             [py, "scripts/review_eval.py", "--json"], env=env)
    else:
        print("== reviewer 回归集：跳过（未配置 AI_REVIEW_BASE_URL / AI_REVIEW_MODEL）==")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="gate.py", description="风险分级门禁")
    ap.add_argument("--changed-from", default="HEAD",
                    help="对比基线（默认 HEAD；CI PR 传 origin/<base>）")
    ap.add_argument("--force", choices=TIERS, default="",
                    help="强制指定层级，跳过自动判断")
    args = ap.parse_args(argv)
    py = os.environ.get("PYTHON", sys.executable)

    if args.force:
        tier, reasons = args.force, ["--force %s" % args.force]
    else:
        tier, reasons = classify(changed_files(args.changed_from))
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
