#!/usr/bin/env python3
"""review_eval.py —— AI reviewer 的回归集（L5），用固定样本量化召回与误报。

样本格式（JSONL，每行一个用例，见 scripts/review_eval_cases.jsonl）：
  {"id": "print-outside-cli",
   "diff": "```diff\\n...\\n```",
   "expect": ["print", "cli"]          # 有已知问题：rule+message 命中任一关键词算命中
   }
  {"id": "clean-rename", "diff": "...", "expect_empty": true}
                                       # 预期无问题：返回任何 finding 都记误报

指标：recall = 命中用例数 / expect 用例数；false_positives = expect_empty 用例的发现总数。
配置复用 ai_review.py 的环境变量（AI_REVIEW_BASE_URL / AI_REVIEW_MODEL / AI_REVIEW_API_KEY）。
加 --min-recall 可当门禁（低于阈值退出 1）。

用法：
  python3 scripts/review_eval.py                      # 默认跑自带样本
  python3 scripts/review_eval.py --min-recall 0.8 --json
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ai_review as ar  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_CASES = os.path.join(HERE, "review_eval_cases.jsonl")


def load_cases(path):
    cases = []
    with open(path, encoding="utf-8") as fh:
        for i, line in enumerate(fh, 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                case = json.loads(line)
            except ValueError as exc:
                raise ar.ReviewError("样本第 %d 行不是合法 JSON：%s" % (i, exc))
            if not case.get("id") or not case.get("diff"):
                raise ar.ReviewError("样本第 %d 行缺少 id/diff" % i)
            cases.append(case)
    return cases


def evaluate_case(case, guidelines, args, api_key):
    messages = ar.build_messages(guidelines, ar.redact(case["diff"]), args.max_diff_chars)
    started = time.time()
    content = ar.call_model(args.endpoint, args.model, api_key, messages,
                            args.timeout_sec, args.retries)
    findings, _dropped = ar.parse_findings(content)
    kept = ar.filter_findings(findings, 0.0, args.max_findings)   # eval 看原始召回，不设置信阈值
    seconds = round(time.time() - started, 2)
    if case.get("expect_empty"):
        return {"id": case["id"], "kind": "expect_empty", "hit": len(kept) == 0,
                "false_positives": len(kept), "findings": kept, "seconds": seconds}
    keywords = [str(k) for k in case.get("expect", [])]
    blob = "\n".join((f["rule"] + " " + f["message"]) for f in kept)
    hit = any(kw in blob for kw in keywords) if keywords else bool(kept)
    return {"id": case["id"], "kind": "expect", "hit": hit,
            "false_positives": 0, "findings": kept, "seconds": seconds}


def summarize(results):
    expect = [r for r in results if r["kind"] == "expect"]
    empty = [r for r in results if r["kind"] == "expect_empty"]
    hits = [r for r in expect if r["hit"]]
    fp = sum(r["false_positives"] for r in empty)
    total_seconds = round(sum(r["seconds"] for r in results), 2)
    return {
        "cases": len(results),
        "expect_cases": len(expect),
        "recall": round(len(hits) / len(expect), 3) if expect else None,
        "missed": [r["id"] for r in expect if not r["hit"]],
        "false_positives": fp,
        "false_positive_cases": [r["id"] for r in empty if r["false_positives"]],
        "seconds": total_seconds,
        "seconds_per_case": round(total_seconds / len(results), 2) if results else 0.0,
        "results": results,
    }


def render_text(summary):
    lines = ["== review_eval ==",
             "cases: %d (expect=%d)  recall: %s  false_positives: %d  s/case: %.2f"
             % (summary["cases"], summary["expect_cases"], summary["recall"],
                summary["false_positives"], summary["seconds_per_case"])]
    if summary["missed"]:
        lines.append("missed: " + ", ".join(summary["missed"]))
    if summary["false_positive_cases"]:
        lines.append("false_positive_cases: " + ", ".join(summary["false_positive_cases"]))
    for r in summary["results"]:
        mark = "HIT" if r["hit"] else "MISS"
        lines.append("  [%s] %s (%d findings, %.2fs)"
                     % (mark, r["id"], len(r["findings"]), r["seconds"]))
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="review_eval.py", description="AI reviewer 回归集")
    ap.add_argument("--cases", default=DEFAULT_CASES)
    ap.add_argument("--repo", default=ROOT)
    ap.add_argument("--endpoint", default=os.environ.get("AI_REVIEW_BASE_URL", ""))
    ap.add_argument("--model", default=os.environ.get("AI_REVIEW_MODEL", ""))
    ap.add_argument("--api-key-env", default="AI_REVIEW_API_KEY")
    ap.add_argument("--max-findings", type=int, default=20)
    ap.add_argument("--max-diff-chars", type=int, default=60000)
    ap.add_argument("--max-guideline-chars", type=int, default=20000)
    ap.add_argument("--timeout-sec", type=float, default=120.0)
    ap.add_argument("--retries", type=int, default=1)
    ap.add_argument("--min-recall", type=float, default=None,
                    help="给了就按阈值门禁：recall 低于它退出 1")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out", default="")
    args = ap.parse_args(argv)

    if not args.endpoint or not args.model:
        sys.stderr.write("review_eval: 需要 AI_REVIEW_BASE_URL / AI_REVIEW_MODEL\n")
        return ar.EXIT_MISSING
    try:
        cases = load_cases(args.cases)
        guidelines = ar.redact(ar.read_guidelines(args.repo, args.max_guideline_chars))
        api_key = os.environ.get(args.api_key_env, "")
        results = [evaluate_case(c, guidelines, args, api_key) for c in cases]
    except (OSError, ar.ReviewError) as exc:
        sys.stderr.write("review_eval: %s\n" % exc)
        return ar.EXIT_REVIEW_FAIL
    summary = summarize(results)
    text = (json.dumps(summary, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
            if args.json else render_text(summary))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        sys.stdout.write(text)
    if args.min_recall is not None and (summary["recall"] or 0.0) < args.min_recall:
        return ar.EXIT_BLOCKING
    return ar.EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
