"""命令行入口：dv

只做四件事：参数解析 → 调对应阶段 → 输出（stdout）/进度（stderr）→ 映射退出码。
业务规则、重试、编排一律在 `pipeline.py` / `judge/run.py` / `store.py` 里。

退出码（定义在 protocol.py）：
  0 正常 / 1 有要处理 / 2 用法或配置错误 / 3 缺工具或环境 / 4 判断失败
"""
import argparse
import json
import os
import sys
import time

from . import __version__, adapters, config as config_mod, doctor as doctor_mod
from . import layers as layers_mod
from . import pipeline, render, store
from .judge import run as judge_run
from .layout import Layout, find_repo
from .log import Logger
from .protocol import (CONSISTENTS, EXIT_FINDINGS, EXIT_JUDGE_FAIL, EXIT_MISSING,
                       EXIT_OK, EXIT_USAGE, SEVERITIES, STATUS_ACTION, VERDICTS)


def die(msg, code=EXIT_USAGE):
    sys.stderr.write("dv: %s\n" % msg)
    sys.exit(code)


def _repo(args):
    return os.path.abspath(os.path.expanduser(args.repo or find_repo(".")))


def _setup(args):
    repo = _repo(args)
    try:
        cfg = config_mod.load(repo, getattr(args, "config", None))
    except config_mod.ConfigError as exc:
        die(str(exc))
    return repo, cfg, Layout(repo).ensure()


def _print_json(doc):
    sys.stdout.write(json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True) + "\n")


def _select_candidates(layout, only):
    cands = store.read_candidates(layout)
    if not cands:
        die("没有候选：先跑 dv scan")
    if not only:
        return cands
    wanted = {x.strip() for x in only.split(",") if x.strip()}
    picked = [c for c in cands if c["cid"] in wanted]
    missing = wanted - {c["cid"] for c in picked}
    if missing:
        die("没有这些候选号：%s" % ", ".join(sorted(missing)))
    return picked


# ---------------- scan ----------------

def cmd_scan(args):
    log = Logger(args.quiet)
    repo, cfg, layout = _setup(args)
    try:
        result = pipeline.run_scan(
            repo, cfg, layout, log,
            index=args.index, adapter=args.adapter, layers=args.layers,
            bundles=args.bundles, no_types=args.no_types, skip_index=args.skip_index)
    except pipeline.ScanError as exc:
        die(str(exc), exc.exit_code)
    except config_mod.ConfigError as exc:
        die(str(exc))
    if args.json:
        _print_json(result)
    else:
        print("候选 %d 组，材料包 %d 份 -> %s"
              % (result["candidates"], result["bundles"], layout.bundles_dir))
    return EXIT_OK


# ---------------- judge ----------------

def cmd_judge(args):
    log = Logger(args.quiet)
    repo, cfg, layout = _setup(args)
    cands = _select_candidates(layout, args.only)
    todo, skipped = judge_run.plan(layout, cands, force=args.force)

    if args.dry_run:
        print("待判断 %d 组，跳过（已判且材料包未变）%d 组" % (len(todo), skipped))
        for c in todo:
            print("  %s  %s  %s" % (c["cid"], ",".join(c["layers"]),
                                    "; ".join(c["members"])[:120]))
        return EXIT_OK

    if not todo:
        log.info("没有需要判断的候选（跳过 %d）" % skipped)
        forks = store.collect(layout)
        return EXIT_FINDINGS if any(f["state"] == STATUS_ACTION for f in forks) else EXIT_OK

    endpoint = args.endpoint or cfg.get("judge.endpoint")
    model = args.model or cfg.get("judge.model")
    if not endpoint or not model:
        die("缺 judge.endpoint / judge.model（配置或 --endpoint/--model）", EXIT_USAGE)
    if not cfg.judge_key():
        log.info("提示：环境变量 %s 为空（有些本地服务不需要密钥）"
                 % (cfg.get("judge.api_key_env") or "OPENAI_API_KEY"))
    parallel = args.parallel or cfg.get("judge.parallel") or 1
    log.info("== 判断 %d 组（并行 %s，模型 %s）" % (len(todo), parallel, model))
    try:
        out = judge_run.run(cfg, layout, todo, endpoint=endpoint, model=model,
                            parallel=parallel, log=log)
    except FileNotFoundError as exc:
        die(str(exc), EXIT_USAGE)

    forks = store.collect(layout)
    if args.json:
        _print_json({"judged": out["judged"], "failed": out["failed"],
                     "results": out["results"]})
    else:
        print("判断完成 %d 组，失败 %d 组" % (out["judged"], out["failed"]))
    if out["failed"]:
        return EXIT_JUDGE_FAIL
    return EXIT_FINDINGS if any(f["state"] == STATUS_ACTION for f in forks) else EXIT_OK


def cmd_verdict(args):
    repo, cfg, layout = _setup(args)
    cands = _select_candidates(layout, args.cid)
    if len(cands) != 1:
        die("--cid 只给一个候选号")
    cand = cands[0]
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if args.clear:
        row = {"cid": cand["cid"], "key": cand["key"], "verdict": "", "consistent": "",
               "note": args.note or "", "source": "human", "at": now}
    else:
        if args.verdict not in VERDICTS:
            die("--verdict 必须是 %s 之一" % "/".join(VERDICTS))
        if args.consistent not in CONSISTENTS:
            die("--consistent 必须是 %s 之一" % "/".join(CONSISTENTS))
        if args.severity and args.severity not in SEVERITIES:
            die("--severity 必须是 %s 之一" % "/".join(SEVERITIES))
        row = {"cid": cand["cid"], "key": cand["key"],
               "verdict": args.verdict, "consistent": args.consistent,
               "severity": args.severity or "", "note": args.note or "",
               "author": args.author or "", "source": "human", "at": now}
    store.append_feedback(layout, row)
    forks = store.collect(layout)
    state = next((f["state"] for f in forks if f["cid"] == cand["cid"]), "未判断")
    if args.json:
        _print_json({"cid": cand["cid"], "state": state})
    else:
        print("%s 人工结论已记录 → %s" % (cand["cid"], state))
    return EXIT_OK


# ---------------- snapshot / diff / report ----------------

def cmd_snapshot(args):
    log = Logger(args.quiet)
    repo, cfg, layout = _setup(args)
    try:
        entry, meta, _forks = store.save_snapshot(layout, repo, cfg, force=args.force, log=log)
    except RuntimeError as exc:
        die(str(exc), EXIT_USAGE)
    if args.json:
        _print_json({"snapshot": entry, "meta": meta})
    else:
        print("快照 %s" % entry["name"])
    return EXIT_OK


def cmd_diff(args):
    repo, cfg, layout = _setup(args)
    try:
        ea = store.resolve_snapshot(layout, args.a)
        eb = store.resolve_snapshot(layout, args.b)
    except KeyError as exc:
        die(str(exc.args[0]) if exc.args else str(exc))
    from . import diff as diff_mod
    meta_a, forks_a = store.load_snapshot(layout, ea["name"])
    meta_b, forks_b = store.load_snapshot(layout, eb["name"])
    comparable, warnings = diff_mod.comparability(meta_a, meta_b)
    result = diff_mod.diff_forks(forks_a, forks_b)
    result["comparable"] = comparable
    result["warnings"] = warnings
    if args.format == "json":
        _print_json({"a": ea["name"], "b": eb["name"], "comparable": comparable,
                     "warnings": warnings, "diff": result})
    elif args.format == "md":
        print("```text\n%s\n```" % diff_mod.render_text(ea["name"], eb["name"], result, warnings))
    else:
        print(diff_mod.render_text(ea["name"], eb["name"], result, warnings))
    if not comparable:
        return EXIT_USAGE
    return EXIT_FINDINGS if diff_mod.has_action(result) else EXIT_OK


def cmd_report(args):
    repo, cfg, layout = _setup(args)
    try:
        entry = store.resolve_snapshot(layout, args.snapshot)
    except KeyError as exc:
        die(str(exc.args[0]) if exc.args else str(exc))
    meta, forks = store.load_snapshot(layout, entry["name"])
    if args.format == "json":
        print(render.snapshot_json(meta, forks))
    elif args.format == "md":
        print(render.snapshot_md(meta, forks))
    else:
        print(render.snapshot_text(meta, forks))
    return EXIT_FINDINGS if any(f.get("state") == STATUS_ACTION for f in forks) else EXIT_OK


# ---------------- 小命令 ----------------

def cmd_layers(args):
    rows = layers_mod.describe()
    if args.json:
        _print_json([{"name": n, "title": t} for n, t in rows])
    else:
        for n, t in rows:
            print("%-10s %s" % (n, t))
    return EXIT_OK


def cmd_adapters(args):
    rows = [{"name": n, "help": adapters.get(n).help} for n in adapters.names()]
    if args.json:
        _print_json(rows)
    else:
        for r in rows:
            print("%-16s %s" % (r["name"], r["help"]))
    return EXIT_OK


def cmd_doctor(args):
    repo = _repo(args)
    try:
        cfg = config_mod.load(repo, getattr(args, "config", None))
    except config_mod.ConfigError as exc:
        die(str(exc))
    rows = doctor_mod.check(repo, cfg)
    if args.json:
        _print_json([{"check": n, "ok": ok, "detail": d} for n, ok, d in rows])
    else:
        for name, ok, detail in rows:
            mark = "ok  " if ok else ("warn" if ok is None else "FAIL")
            print("[%s] %-14s %s" % (mark, name, detail))
    return EXIT_MISSING if doctor_mod.failed(rows) else EXIT_OK


# ---------------- 参数 ----------------

def build_parser():
    p = argparse.ArgumentParser(
        prog="dv",
        description="divergence：找出同一条业务规则被多处各写一份的代码，"
                    "并把判断结论按提交存档。进度走 stderr，结果走 stdout。")
    p.add_argument("--version", action="version", version="divergence " + __version__)
    sub = p.add_subparsers(dest="cmd")

    def add_common(sp):
        sp.add_argument("--repo", help="被测仓库根（默认：从当前目录往上找）")
        sp.add_argument("--config", help="配置文件（默认 <repo>/divergence.json）")
        sp.add_argument("--quiet", action="store_true", help="不打印进度")

    s = sub.add_parser("scan", help="索引 → 候选层 → 合并排序 → 材料包")
    add_common(s)
    s.add_argument("--adapter", help="适配器名（默认 scip-typescript）")
    s.add_argument("--index", help="直接用一个现成的 SCIP JSON（= prebuilt 适配器）")
    s.add_argument("--layers", help="候选层，逗号分隔（默认配置里的 layers）")
    s.add_argument("--bundles", type=int, help="只给前 N 个候选写材料包（0=全部）")
    s.add_argument("--no-types", action="store_true", help="材料包不带类型定义一节")
    s.add_argument("--skip-index", action="store_true", help="复用已有索引，不重建")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_scan)

    j = sub.add_parser("judge", help="对材料包做 AI 判断（模型只给判断，状态由脚本算）")
    add_common(j)
    j.add_argument("--only", help="只判这些候选号，逗号分隔")
    j.add_argument("--endpoint", help="OpenAI 兼容服务的 /v1 根")
    j.add_argument("--model", help="模型名")
    j.add_argument("--parallel", type=int, help="并发数")
    j.add_argument("--force", action="store_true", help="已有结论也重判")
    j.add_argument("--dry-run", action="store_true", help="只列出待判候选")
    j.add_argument("--json", action="store_true")
    j.set_defaults(func=cmd_judge)

    v = sub.add_parser("verdict", help="记录人工结论（覆盖 AI 判断）")
    add_common(v)
    v.add_argument("cid", metavar="CID")
    v.add_argument("--verdict", default="fork")
    v.add_argument("--consistent", default="unknown")
    v.add_argument("--severity", default="")
    v.add_argument("--note", default="")
    v.add_argument("--author", default="")
    v.add_argument("--clear", action="store_true", help="清掉这条候选的人工结论")
    v.add_argument("--json", action="store_true")
    v.set_defaults(func=cmd_verdict)

    sn = sub.add_parser("snapshot", help="把当前结果按提交存成快照")
    add_common(sn)
    sn.add_argument("--force", action="store_true", help="HEAD 与扫描时不一致也存")
    sn.add_argument("--json", action="store_true")
    sn.set_defaults(func=cmd_snapshot)

    d = sub.add_parser("diff", help="对比两期快照")
    add_common(d)
    d.add_argument("a", metavar="A", help="旧快照（名字或提交前缀）")
    d.add_argument("b", metavar="B", help="新快照（名字或提交前缀）")
    d.add_argument("--format", choices=("text", "md", "json"), default="text")
    d.set_defaults(func=cmd_diff)

    r = sub.add_parser("report", help="从快照出报告")
    add_common(r)
    r.add_argument("--snapshot", help="快照名（默认最新一期）")
    r.add_argument("--format", choices=("text", "md", "json"), default="text")
    r.set_defaults(func=cmd_report)

    ly = sub.add_parser("layers", help="列出候选层")
    ly.add_argument("--json", action="store_true")
    ly.set_defaults(func=cmd_layers)

    ad = sub.add_parser("adapters", help="列出索引适配器")
    ad.add_argument("--json", action="store_true")
    ad.set_defaults(func=cmd_adapters)

    doc = sub.add_parser("doctor", help="环境自检")
    add_common(doc)
    doc.add_argument("--json", action="store_true")
    doc.set_defaults(func=cmd_doctor)
    return p


def main(argv=None):
    p = build_parser()
    args = p.parse_args(argv)
    if not getattr(args, "func", None):
        p.print_help(sys.stderr)
        return EXIT_USAGE
    try:
        return args.func(args) or EXIT_OK
    except KeyboardInterrupt:
        sys.stderr.write("dv: 中断\n")
        return 130


if __name__ == "__main__":
    sys.exit(main())
