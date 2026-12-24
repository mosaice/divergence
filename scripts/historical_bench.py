#!/usr/bin/env python3
"""历史修复基准：在历史修复 commit 的 parent 源码上跑候选扫描，看修复涉及的多处函数是否同组/排名。

用法：
  python3 scripts/historical_bench.py prepare --cases examples/real/historical/cases.json
  python3 scripts/historical_bench.py eval --cases examples/real/historical/cases.json \\
    --out examples/real/historical/results.json
  python3 scripts/historical_bench.py run --cases ... --out ...

说明：真实仓库 parent 全量索引较慢，结果缓存在 --cache（或环境变量 DV_HIST_CACHE）；
每个 case 把修复涉及的源码文件临时替换为 `commit^` 版本，调用当前 adapter 建索引，
再恢复工作区。只对修复涉及的函数做匹配（文件+函数名），不改变原仓库。
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

import _repo  # noqa: F401

from divergence import adapters, indexfile  # noqa: E402
from divergence import config as config_mod
from divergence import settings as settings_mod  # noqa: E402
from divergence.algorithms import contract  # noqa: E402
from divergence.dataset import ListDataset  # noqa: E402
from divergence.log import Logger  # noqa: E402

DEFAULT_CACHE = os.environ.get("DV_HIST_CACHE", "")
META_ROOT = os.environ.get("DV_META_ROOT", "")
REAL_ROOT = os.environ.get("DV_REAL_WORK_ROOT", "")


def _blob_repo(repo):
    for name in (f"{repo}_blobs", repo):
        p = os.path.join(META_ROOT, name)
        if os.path.isdir(os.path.join(p, ".git")):
            return p
    raise RuntimeError("找不到 %s 的完整历史 clone（%s/%s_blobs）" % (repo, META_ROOT, repo))


def _work_repo(repo):
    p = os.path.join(REAL_ROOT, repo)
    if not os.path.isdir(os.path.join(p, ".git")):
        raise RuntimeError("找不到 %s 的工作 clone（%s）" % (repo, p))
    return p


def _git(repo, *args, timeout=60):
    return subprocess.run(["git", "-C", repo] + list(args), stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=timeout)


def _cache_dir(cache, repo, sha):
    return os.path.join(cache, repo, sha)


def prepare(cases, cache=DEFAULT_CACHE, only=None, log=None):
    out = []
    for _i, c in enumerate(cases):
        if only and c["commit"][:len(only)] != only and c["commit"] != only:
            continue
        repo, sha = c["repo"], c["commit"]
        cdir = _cache_dir(cache, repo, sha)
        if os.path.isfile(os.path.join(cdir, "index.scip")):
            out.append({"case": c["commit"][:8], "status": "cached"})
            continue
        work = _work_repo(repo); blob = _blob_repo(repo)
        paths = sorted({f["path"] for f in c["functions"]})
        parent_files = {}
        missing = []
        for p in paths:
            r = _git(blob, "show", "%s^:%s" % (sha, p), timeout=30)
            if r.returncode == 0:
                parent_files[p] = r.stdout.decode("utf-8", "replace")
            else:
                missing.append(p)
        if not parent_files:
            out.append({"case": sha[:8], "status": "skip", "reason": "no parent files"})
            continue
        # save parent source lines
        os.makedirs(cdir, exist_ok=True)
        with open(os.path.join(cdir, "files.json"), "w", encoding="utf-8") as fh:
            json.dump({p: txt.splitlines() for p, txt in parent_files.items()},
                      fh, ensure_ascii=False)
        # temporarily replace worktree files
        try:
            for p, txt in parent_files.items():
                dest = os.path.join(work, p)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "w", encoding="utf-8") as fh:
                    fh.write(txt)
            cfg = config_mod.load(work)
            name = cfg.get("adapter.name") or "scip-typescript"
            ad = adapters.get(name)
            t0 = time.time()
            tmp = tempfile.mkdtemp(prefix="dv_hist_")
            try:
                ad.build(work, tmp, cfg, log or Logger(quiet=True))
                scip = os.path.join(tmp, "index.scip")
                if not os.path.isfile(scip):
                    raise RuntimeError("adapter 没产出 index.scip")
                shutil.copyfile(scip, os.path.join(cdir, "index.scip"))
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            elapsed = round(time.time() - t0, 1)
        except Exception as exc:
            out.append({"case": sha[:8], "status": "fail", "error": str(exc)})
            continue
        finally:
            # restore tracked files
            r = _git(work, "checkout", "--", *paths, timeout=60)
            for p in missing:
                fp = os.path.join(work, p)
                if os.path.isfile(fp):
                    os.remove(fp)
        out.append({"case": sha[:8], "status": "built", "seconds": elapsed,
                    "files": len(parent_files), "missing": missing})
    return out


def _member_map(cand):
    out = set()
    for m in cand.get("members") or []:
        try:
            p, _, name = m.rsplit(":", 2)
            out.add((p, name))
        except Exception:
            pass
    return out


def evaluate(cases, cache=DEFAULT_CACHE, log=None):
    results = []
    for c in cases:
        repo, sha = c["repo"], c["commit"]
        cdir = _cache_dir(cache, repo, sha)
        scip = os.path.join(cdir, "index.scip")
        if not os.path.isfile(scip):
            results.append({**{k: c[k] for k in ("repo", "commit", "date", "subject")},
                            "status": "missing_cache", "rank": None})
            continue
        work = _work_repo(repo)
        cfg = config_mod.load(work)
        try:
            st = settings_mod.resolve(cfg)
        except Exception as exc:
            results.append({**{k: c[k] for k in ("repo", "commit", "date", "subject")},
                            "status": "config_error", "error": str(exc), "rank": None})
            continue
        with open(os.path.join(cdir, "files.json"), encoding="utf-8") as fh:
            sources = json.load(fh)
        docs = list(indexfile.iter_documents(scip))
        ds = ListDataset(docs, cfg.kept, repo=work, sources=sources)
        groups = []
        for res in st.layers:
            out = res.algo.run(ds, res.params) or {}
            for g in contract.normalize_groups(out.get("groups"), where=res.label):
                groups.append({"source": {"name": res.name, "version": res.version},
                               "group": g})
        mout = st.merge.algo.run(groups, st.merge.params)
        cands = contract.validate_candidates(mout.get("candidates") or [])
        fixed = {(f["path"], f["name"]) for f in c["functions"]}
        best = None
        for rank, cand in enumerate(cands, 1):
            ms = _member_map(cand)
            matched = fixed & ms
            if len(matched) >= 2:
                best = {"rank": rank, "candidate_key": cand["key"],
                        "matched": sorted(list(x) for x in matched),
                        "missing": sorted(list(x) for x in (fixed - ms)),
                        "score": cand.get("score"), "layers": cand.get("layers"),
                        "size": cand.get("size"), "evidence": cand.get("evidence")}
                break
        results.append({**{k: c[k] for k in ("repo", "commit", "date", "subject")},
                        "status": "ok", "fixed": sorted(list(x) for x in fixed),
                        "candidates": len(cands),
                        "rank": best["rank"] if best else None,
                        "hit": best})
    return results


def summarize(results):
    n = len(results)
    ok = [r for r in results if r.get("status") == "ok"]
    hits = [r for r in ok if r.get("rank")]
    ranks = sorted(r["rank"] for r in hits)
    def recall(k):
        return round(sum(1 for r in hits if r["rank"] <= k) / float(n), 4) if n else None
    return {
        "cases": n, "evaluated": len(ok),
        "found_any": len(hits),
        "recall_at": {"10": recall(10), "25": recall(25), "50": recall(50)},
        "median_rank": ranks[len(ranks) // 2] if ranks else None,
        "results": results,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(prog="historical_bench.py")
    ap.add_argument("action", choices=("prepare", "eval", "run"))
    ap.add_argument("--cases", required=True)
    ap.add_argument("--cache", default=DEFAULT_CACHE)
    ap.add_argument("--out")
    ap.add_argument("--only")
    args = ap.parse_args(argv)
    with open(args.cases, encoding="utf-8") as fh:
        cases = json.load(fh)
    if args.action in ("prepare", "run"):
        prep = prepare(cases, cache=args.cache, only=args.only)
        print(json.dumps(prep, ensure_ascii=False, indent=1))
    if args.action in ("eval", "run"):
        results = evaluate(cases, cache=args.cache)
        summary = summarize(results)
        if args.out:
            with open(args.out, "w", encoding="utf-8") as fh:
                json.dump(summary, fh, ensure_ascii=False, indent=1, sort_keys=True)
                fh.write("\n")
        print("cases=%d evaluated=%d found=%d recall@10=%s @25=%s @50=%s median=%s"
              % (summary["cases"], summary["evaluated"], summary["found_any"],
                 summary["recall_at"]["10"], summary["recall_at"]["25"],
                 summary["recall_at"]["50"], summary["median_rank"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
