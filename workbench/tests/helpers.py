"""测试共用：把 fixture 拷成临时 git 仓库、造索引、调 CLI。"""
import os
import shutil
import subprocess
import sys

TESTS = os.path.dirname(os.path.abspath(__file__))
WORKBENCH = os.path.dirname(TESTS)
ROOT = os.path.dirname(WORKBENCH)
SRC = os.path.join(WORKBENCH, "src")
FIXTURE = os.path.join(ROOT, "fixtures", "tiny")

if SRC not in sys.path:
    sys.path.insert(0, SRC)

_PKG = "scip-typescript npm demo 0.1.0"


def git(repo, *args):
    return subprocess.run(["git"] + list(args), cwd=repo, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, check=True)


def commit(repo, message):
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", message)
    rc = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE, check=True)
    return rc.stdout.decode().strip()


def make_index(files):
    """files: {相对路径: 文本} -> 一份只含「同名顶层定义」的 SCIP 索引。

    每个文件第一行写 `export function <名字>(...) {`，索引里把它记成顶层定义。
    """
    docs = []
    for path in sorted(files):
        lines = files[path].splitlines()
        occurrences = []
        for i, line in enumerate(lines):
            if "function " not in line:
                continue
            name = line.split("function ", 1)[1].split("(", 1)[0].strip()
            if not name:
                continue
            end = i
            for j in range(i, len(lines)):
                if lines[j].strip() == "}":
                    end = j
                    break
            sym = "%s src/`%s`/%s()." % (_PKG, path, name)
            occurrences.append({
                "symbol": sym, "symbol_roles": 1,
                "range": [i, line.find(name), i, line.find(name) + len(name)],
                "enclosing_range": [i, 0, end, 1],
            })
        docs.append({"relative_path": path, "occurrences": occurrences})
    return {"metadata": {"version": 2},
            "documents": [d for d in docs if d["occurrences"]]}


def copy_tiny(dest, index=None):
    """把 fixture 源码 + 二进制索引拷成一个临时 git 仓库，返回 repo 路径。"""
    from divergence.indexfile import encode_scip_index

    os.makedirs(dest, exist_ok=True)
    shutil.copytree(os.path.join(FIXTURE, "src"), os.path.join(dest, "src"))
    if index is not None:
        raw = encode_scip_index(index.get("documents") or [])
        with open(os.path.join(dest, "index.scip"), "wb") as fh:
            fh.write(raw)
    else:
        shutil.copyfile(os.path.join(FIXTURE, "index.scip"), os.path.join(dest, "index.scip"))
    with open(os.path.join(dest, ".gitignore"), "w", encoding="utf-8") as fh:
        fh.write(".divergence/\n")
    subprocess.run(["git", "init", "-q"], cwd=dest, check=True)
    git(dest, "config", "user.email", "t@example.com")
    git(dest, "config", "user.name", "tester")
    commit(dest, "init tiny repo")
    return dest


def dv(repo, *args, env=None):
    """在 repo 里跑 dv；返回 CompletedProcess（文本输出）。env 用于隔离工具 PATH。"""
    base = dict(os.environ)
    base["PYTHONPATH"] = SRC
    base.pop("DIVERGENCE_TOOLCHAIN", None)
    base.pop("DV_TOOLCHAIN", None)
    if env:
        base.update(env)
    return subprocess.run([sys.executable, "-m", "divergence"] + list(args), cwd=repo,
                          env=base, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True)


def require_ast_backend(test_case, lang):
    """确认 `lang` 的 tree-sitter 后端可用；当 `DV_REQUIRE_AST=1` 时缺后端 fail 而非 skip。"""
    from divergence.algorithms import ast_engine

    backends = ast_engine.active_backends()
    if backends.get(lang) == "tree-sitter":
        return
    msg = "tree-sitter 后端 %r 不可用（active_backends=%r）" % (lang, backends)
    if os.environ.get("DV_REQUIRE_AST") == "1":
        test_case.fail("DV_REQUIRE_AST=1: " + msg)
    test_case.skipTest(msg)
