#!/usr/bin/env python3
"""judge 校准（骨架）：在独立双标 50 + c075 + 6 仓 top-10 上核对模型判断。

输出：model / prompt_sha / token / 耗时 / validate 通过率 / 与标注的混淆矩阵与一致率 /
c075 判定。无 endpoint（或 model）时只落占位报告，明确标记「judge 未验证（缺端点）」，
不假装跑过模型。

用法：
  PYTHONPATH=src python3 scripts/judge_calib.py \
      --manifest examples/real/consistency/judge_calib/manifest.jsonl \
      --work-root /tmp/dv-real --out examples/real/consistency/judge_calib/report.json
"""
import argparse
import hashlib
import json
import os
import sys
import time

import _repo  # noqa: E402,F401
from divergence.judge import Invalid, parse_json_reply, provider, validate  # noqa: E402
from divergence.eval import LABEL_POSITIVE, LABEL_VALUES, agreement  # noqa: E402

DEFAULT_MANIFEST = os.path.join(
    _repo.ROOT, "examples", "real", "consistency", "judge_calib", "manifest.jsonl")
LABEL_ORDER = list(LABEL_VALUES)


def load_manifest(path):
    rows = []
    with open(path, encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError as exc:
                raise ValueError("%s:%d 不是合法 JSON：%s" % (path, lineno, exc))
            if not isinstance(row, dict) or not row.get("key") or not row.get("repo"):
                raise ValueError("%s:%d 缺 repo/key" % (path, lineno))
            rows.append(row)
    return rows


def verdict_to_label(doc):
    """judge JSON → 与 eval 对齐的标签。"""
    verdict = doc.get("verdict")
    if verdict == "fork":
        # 校准口径（owner 定）：fork+no = inconsistent；其余 fork（yes/unknown）= consistent
        return "inconsistent" if doc.get("consistent", "unknown") == "no" else "consistent"
    if verdict in ("shared-shape", "unrelated"):
        return "not_fork"
    return "unsure"


def _find_bundle(row, work_root, bundles_dir=None):
    rel = "_".join((row.get("repo") or "", row.get("key") or ""))
    candidates = []
    if row.get("bundle"):
        candidates.append(row["bundle"])
    if bundles_dir:
        candidates.append(os.path.join(bundles_dir, row["key"] + ".md"))
    if work_root:
        candidates.append(os.path.join(
            work_root, row["repo"], ".divergence", "work", "40-bundles",
            row["key"] + ".md"))
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


def _count_labels(rows):
    out = {k: 0 for k in LABEL_ORDER}
    for row in rows:
        lab = row.get("label")
        if lab in out:
            out[lab] += 1
    return out


def _confusion(rows, results_by_id):
    table = {}
    for row in rows:
        expected = row.get("label")
        got = results_by_id.get(row.get("id"))
        if expected not in LABEL_VALUES or not got or got.get("label") not in LABEL_VALUES:
            continue
        key = "%s->%s" % (expected, got["label"])
        table[key] = table.get(key, 0) + 1
    return {k: table[k] for k in sorted(table)}


def _agreement(rows, results_by_id):
    a, b = {}, {}
    for row in rows:
        expected = row.get("label")
        got = results_by_id.get(row.get("id"))
        if expected in LABEL_VALUES and got and got.get("label") in LABEL_VALUES:
            a[row["id"]] = {"label": expected}
            b[row["id"]] = {"label": got["label"]}
    return agreement(a, b)


def _is_c075(row):
    return row.get("repo") == "actual" and (
        row.get("cid") == "c075" or "c075" in (row.get("sources") or []))


def _split_rows(rows, split):
    if split == "union":
        return list(rows)
    source = "independent50" if split == "indep50" else split
    return [r for r in rows if source in (r.get("sources") or [])]


def _split_ref_label(row, split):
    if split == "top10" and row.get("label_top10") in LABEL_VALUES:
        return row.get("label_top10")
    if split == "indep50" and row.get("label_independent50") in LABEL_VALUES:
        return row.get("label_independent50")
    return row.get("label")


def _metrics(rows, docs, split):
    n = len(rows)
    ref, pred = [], []
    for r in rows:
        doc = docs.get((r.get("repo"), r.get("key"))) or {}
        ref.append(_split_ref_label(r, split))
        pred.append(verdict_to_label(doc))
    agree = sum(1 for a, b in zip(ref, pred) if a == b)
    labels = set(ref) | set(pred)
    pe = sum((ref.count(l) / float(n)) * (pred.count(l) / float(n))
             for l in labels) if n else 0.0
    po = agree / float(n) if n else 0.0
    kappa = None if pe == 1.0 else (1.0 if pe == 1.0 and po == 1.0 else round(
        (po - pe) / (1.0 - pe), 4))
    conf = {}
    for a, b in zip(ref, pred):
        key = "%s->%s" % (a, b)
        conf[key] = conf.get(key, 0) + 1
    tp = sum(1 for a, b in zip(ref, pred) if a == "inconsistent" and b == "inconsistent")
    fp = sum(1 for a, b in zip(ref, pred) if a != "inconsistent" and b == "inconsistent")
    fn = sum(1 for a, b in zip(ref, pred) if a == "inconsistent" and b != "inconsistent")
    def _fork_ref(v):
        return v in ("inconsistent", "consistent")
    def _fork_pred(doc):
        return doc.get("verdict") == "fork"
    docs2 = [docs.get((r.get("repo"), r.get("key"))) or {} for r in rows]
    f_agree = sum(1 for r, doc in zip(ref, docs2) if _fork_ref(r) == _fork_pred(doc))
    f_tp = sum(1 for r, doc in zip(ref, docs2) if _fork_ref(r) and _fork_pred(doc))
    f_fp = sum(1 for r, doc in zip(ref, docs2) if not _fork_ref(r) and _fork_pred(doc))
    f_fn = sum(1 for r, doc in zip(ref, docs2) if _fork_ref(r) and not _fork_pred(doc))
    return {
        "total": n,
        "agreement": agree,
        "agree_rate": round(po, 4),
        "kappa": kappa,
        "confusion": {k: conf[k] for k in sorted(conf)},
        "inconsistent": {
            "ref": ref.count("inconsistent"), "judge": pred.count("inconsistent"),
            "tp": tp, "fp": fp, "fn": fn,
            "precision": round(tp / float(tp + fp), 4) if tp + fp else None,
            "recall": round(tp / float(tp + fn), 4) if tp + fn else None,
        },
        "fork_binary": {
            "agreement": f_agree,
            "agree_rate": round(f_agree / float(n), 4) if n else None,
            "ref_fork": sum(1 for r in ref if _fork_ref(r)),
            "judge_fork": sum(1 for d in docs2 if _fork_pred(d)),
            "tp": f_tp, "fp": f_fp, "fn": f_fn,
            "precision": round(f_tp / float(f_tp + f_fp), 4) if f_tp + f_fp else None,
            "recall": round(f_tp / float(f_tp + f_fn), 4) if f_tp + f_fn else None,
        },
    }


def analyze_judgments(rows, docs, endpoint="", model="", prompt_sha=None,
                      context=15):
    """对已保存的 50-judge JSON 做参照校准（不重新调模型）。"""
    prompt_sha = prompt_sha or provider.prompt_sha()
    model = model or ""
    models, shas, missing, validate_passed, errors = set(), set(), [], 0, []
    details = []
    for row in rows:
        pair = (row.get("repo"), row.get("key"))
        doc = docs.get(pair)
        rid = row.get("id") or "%s:%s" % pair
        if not doc:
            missing.append({"id": rid, "repo": row.get("repo"), "key": row.get("key")})
            continue
        if doc.get("model"):
            models.add(doc["model"])
        if doc.get("prompt_sha"):
            shas.add(doc["prompt_sha"])
        ok = True
        try:
            validate(doc, row.get("members") or [], context=context)
            validate_passed += 1
        except Invalid as exc:
            ok = False
            errors.append({"id": rid, "error": str(exc)})
        details.append({
            "id": rid, "repo": row.get("repo"), "cid": row.get("cid"),
            "key": row.get("key"), "sources": row.get("sources") or [],
            "ref": _split_ref_label(row, "union"), "label": verdict_to_label(doc),
            "verdict": doc.get("verdict"), "consistent": doc.get("consistent"),
            "severity": doc.get("severity"), "validate": ok,
        })
    if len(models) == 1 and not model:
        model = sorted(models)[0]
    if len(shas) == 1:
        prompt_sha = sorted(shas)[0]
    splits = {}
    for split in ("union", "top10", "indep50"):
        splits[split] = _metrics(_split_rows(rows, split), docs, split)
    disagreements = []
    for r in rows:
        pair = (r.get("repo"), r.get("key"))
        doc = docs.get(pair) or {}
        ref = _split_ref_label(r, "union")
        got = verdict_to_label(doc)
        if ref != got:
            disagreements.append({
                "repo": r.get("repo"), "cid": r.get("cid"), "key": r.get("key"),
                "sources": r.get("sources") or [], "ref": ref, "judge": got,
                "verdict": doc.get("verdict"), "consistent": doc.get("consistent"),
                "note": r.get("note") or "",
            })
    c075 = None
    for r in rows:
        if _is_c075(r):
            doc = docs.get((r.get("repo"), r.get("key")))
            if doc:
                c075 = {
                    "repo": r.get("repo"), "cid": r.get("cid"), "key": r.get("key"),
                    "ref": _split_ref_label(r, "union"),
                    "judge": verdict_to_label(doc), "verdict": doc.get("verdict"),
                    "consistent": doc.get("consistent"), "severity": doc.get("severity"),
                    "title": doc.get("title"), "impact": doc.get("impact"),
                    "diff_points": doc.get("diff_points") or [],
                    "evidence": doc.get("evidence") or [],
                    "model": doc.get("model"), "prompt_sha": doc.get("prompt_sha"),
                }
    counts = {
        "manifest": len(rows),
        "judged": len(details),
        "failed": len(missing) + len(errors),
        "validate_passed": validate_passed,
        "validate_pass_rate": round(validate_passed / float(len(details)), 4)
        if details else None,
        "missing": len(missing),
    }
    return {
        "verified": bool(details) and not missing and not errors,
        "source": "saved_judgments",
        "reason": "已用保存的 50-judge 判定核对（不重新调模型）" if details else "无判定",
        "model": model,
        "model_note": "magpie 路由组；owner 预期上游 deepseek-v4.1；保存响应未含上游模型名",
        "prompt_sha": prompt_sha,
        "endpoint": endpoint,
        "counts": counts,
        "tokens": {"prompt": None, "completion": None, "total": None,
                   "note": "保存的 verdict 未含 usage；真实运行 report 由 judge_calib 直接调用统计"},
        "elapsed_sec": None,
        "confusion": splits["union"]["confusion"],
        "per_split": splits,
        "per_repo_top10": {
            repo: {
                "agreement": _metrics(
                    [r for r in rows if r.get("repo") == repo
                     and "top10" in (r.get("sources") or [])], docs, "top10")["agreement"],
                "total": len([r for r in rows if r.get("repo") == repo
                              and "top10" in (r.get("sources") or [])]),
            } for repo in sorted({r.get("repo") for r in rows})
        },
        "c075": c075,
        "disagreements": disagreements,
        "missing_bundles": missing,
        "errors": errors,
        "rows": details,
    }


def run_calibration(rows, work_root, endpoint="", model="", api_key="",
                    timeout=120, context=15, prompt=None, completer=None):
    """返回校准报告 dict（纯逻辑；completer 可注入用于测试）。"""
    prompt_text = provider.system_prompt() if prompt is None else prompt
    prompt_sha = provider.prompt_sha() if prompt is None else hashlib.sha1(
        prompt_text.encode("utf-8")).hexdigest()
    base = {
        "manifest": {"total": len(rows), "labels": _count_labels(rows)},
        "model": model or "",
        "prompt_sha": prompt_sha,
        "endpoint_configured": bool(endpoint and model),
        "verified": False,
        "reason": "",
    }
    if not endpoint or not model:
        base.update({
            "reason": "judge 未验证（缺端点）",
            "judged": 0,
            "validate_passed": 0,
            "validate_pass_rate": None,
            "tokens": {"prompt": 0, "completion": 0, "total": 0},
            "elapsed_sec": 0.0,
            "avg_sec": None,
            "agreement": {"common": 0, "agree": 0, "agree_rate": None, "kappa": None},
            "confusion": {},
            "c075": None,
            "missing_bundles": [],
            "errors": [],
            "rows": [],
        })
        return base
    complete = completer or (lambda ep, key, mdl, system, user, timeout=120:
                             provider.complete_meta(ep, key, mdl, system, user,
                                                    timeout=timeout))
    results_by_id, details = {}, []
    missing_bundles, errors = [], []
    passed = 0
    tokens = {"prompt": 0, "completion": 0, "total": 0}
    started = time.time()
    for row in rows:
        rid = row.get("id") or "%s:%s" % (row.get("repo"), row.get("key"))
        bundle_path = _find_bundle(row, work_root, row.get("bundles_dir"))
        if not bundle_path:
            missing_bundles.append({"id": rid, "repo": row.get("repo"),
                                    "key": row.get("key")})
            results_by_id[rid] = {"id": rid, "status": "missing_bundle"}
            details.append(results_by_id[rid])
            continue
        with open(bundle_path, encoding="utf-8") as fh:
            bundle_text = fh.read()
        user = "候选号：%s（key=%s）\n\n%s" % (
            row.get("cid") or "-", row.get("key") or "-", bundle_text)
        t0 = time.time()
        try:
            reply, usage = complete(endpoint, api_key, model, prompt_text, user,
                                    timeout=timeout)
            doc = parse_json_reply(reply)
            validate(doc, row.get("members") or [], context=context)
            valid = True
            passed += 1
            label = verdict_to_label(doc)
            err = None
        except (provider.ProviderError, Invalid) as exc:
            valid, doc, label, err = False, None, None, str(exc)
            errors.append({"id": rid, "error": err})
        elapsed = round(time.time() - t0, 4)
        if isinstance(usage, dict):
            tokens["prompt"] += int(usage.get("prompt_tokens") or 0)
            tokens["completion"] += int(usage.get("completion_tokens") or 0)
            tokens["total"] += int(usage.get("total_tokens") or 0)
        rec = {
            "id": rid, "repo": row.get("repo"), "cid": row.get("cid"),
            "key": row.get("key"), "validate": valid, "label": label,
            "expected": row.get("label"), "elapsed_sec": elapsed,
            "verdict": doc.get("verdict") if isinstance(doc, dict) else None,
            "consistent": doc.get("consistent") if isinstance(doc, dict) else None,
            "error": err,
        }
        results_by_id[rid] = rec
        details.append(rec)
    elapsed = round(time.time() - started, 4)
    judged = len(details) - len(missing_bundles)
    conf = _confusion(rows, results_by_id)
    ag = _agreement(rows, results_by_id)
    c075_rows = [r for r in rows if _is_c075(r)]
    c075 = None
    if c075_rows:
        rid = c075_rows[0].get("id") or "%s:%s" % (c075_rows[0].get("repo"),
                                                   c075_rows[0].get("key"))
        c075 = results_by_id.get(rid)
    base.update({
        "verified": judged > 0,
        "reason": "已调用模型" if judged > 0 else "judge 未验证（缺端点或无可用材料包）",
        "judged": judged,
        "validate_passed": passed,
        "validate_pass_rate": round(passed / float(judged), 4) if judged else None,
        "tokens": tokens,
        "elapsed_sec": elapsed,
        "avg_sec": round(elapsed / judged, 4) if judged else None,
        "agreement": ag,
        "confusion": conf,
        "c075": c075,
        "missing_bundles": missing_bundles,
        "errors": errors,
        "rows": details,
    })
    return base


def main(argv=None):
    ap = argparse.ArgumentParser(prog="judge_calib.py",
                                 description="judge 校准：独立双标 50 + c075 + 6 仓 top-10")
    ap.add_argument("--manifest", default=DEFAULT_MANIFEST)
    ap.add_argument("--work-root", default=os.environ.get("DV_REAL_WORK_ROOT", "/tmp/dv-real"))
    ap.add_argument("--endpoint", default=os.environ.get("OPENAI_BASE_URL", ""))
    ap.add_argument("--model", default=os.environ.get("OPENAI_MODEL", ""))
    ap.add_argument("--api-key-env", default="OPENAI_API_KEY")
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--context", type=int, default=15)
    ap.add_argument("--out")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--judgments-root", default="",
                    help="已保存的 <repo>/.divergence/work/50-judge 根（不重新调模型）")
    ap.add_argument("--endpoint-note", default="")
    args = ap.parse_args(argv)
    try:
        rows = load_manifest(args.manifest)
    except (OSError, ValueError) as exc:
        sys.stderr.write("judge_calib: %s\n" % exc)
        return 2
    if args.limit > 0:
        rows = rows[:args.limit]
    if args.judgments_root:
        docs = {}
        for row in rows:
            p = os.path.join(args.judgments_root, row["repo"], ".divergence", "work",
                             "50-judge", row["key"] + ".json")
            if os.path.isfile(p):
                with open(p, encoding="utf-8") as fh:
                    docs[(row["repo"], row["key"])] = json.load(fh)
        report = analyze_judgments(rows, docs, endpoint=args.endpoint_note,
                                   model=args.model, context=args.context)
    else:
        report = run_calibration(
            rows, args.work_root, endpoint=args.endpoint, model=args.model,
            api_key=os.environ.get(args.api_key_env, ""), timeout=args.timeout,
            context=args.context)
    text = json.dumps(report, ensure_ascii=False, sort_keys=True, indent=1) + "\n"
    if args.out:
        parent = os.path.dirname(os.path.abspath(args.out))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
