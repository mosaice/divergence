"""命令行入口：dv

退出码：
  0  正常
  1  有要处理的分叉（judge / report / diff 用；CI 可把它当门禁）
  2  用法或配置错误
  3  缺工具 / 环境不满足（doctor 不过、适配器不可用）
  4  判断调用失败
"""
import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from . import SCHEMA_VERSION, __version__, adapters, bundle, config as config_mod
from . import diff as diff_mod, indexfile
from . import layers as layers_mod
from . import doctor as doctor_mod
from . import merge as merge_mod
from . import render, store, typedecl
from .judge import Invalid, load_json, parse_json_reply, state_of, validate, write_json
from .judge import provider as provider_mod
from .layout import Layout, find_repo
from .log import Logger
from .model import group_key

OK, FINDINGS, USAGE, MISSING, JUDGE_FAIL = 0, 1, 2, 3, 4


def die(msg, code=USAGE):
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


# ---------------- scan ----------------

def _write_candidates(layout, cands):
    with open(layout.candidates_jsonl, "w", encoding="utf-8") as fh:
        for c in cands:
            row = dict(c)
            row["key"] = group_key(c["members"])
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    with open(layout.candidates_tsv, "w", encoding="utf-8") as fh:
        fh.write("cid\tlayers\tscore\tsize\tevidence\tmembers\n")
        for c in cands:
            fh.write("%s\t%s\t%.4f\t%d\t%s\t%s\n" % (
                c["cid"], ",".join(c["layers"]), c["score"], c["size"],
                (c["evidence"] or "").replace("\t", " ").replace("\n", " "),
                ";".join(c["members"])))


def cmd_scan(args):
    log = Logger(args.quiet)
    repo, cfg, layout = _setup(args)

    if args.index:
        cfg.raw.setdefault("adapter", {})
        cfg.raw["adapter"]["path"] = os.path.abspath(os.path.expanduser(args.index))
        cfg.raw["adapter"]["name"] = "prebuilt"
    elif args.adapter:
        cfg.raw.setdefault("adapter", {})["name"] = args.adapter
    adapter_name = "prebuilt" if cfg.get("adapter.path") else cfg.get("adapter.name")
    try:
        adapter = adapters.get(adapter_name)
    except adapters.AdapterError as exc:
        die(str(exc), MISSING)
    ok, reason = adapter.available(cfg)
    if not ok:
        die("适配器 %s 不可用：%s" % (adapter_name, reason), MISSING)

    layer_names = None
    if args.layers:
        cfg.raw["layers"] = [x.strip() for x in args.layers.split(",") if x.strip()]
    try:
        layer_names = layers_mod.resolve(cfg.get("layers"))
    except ValueError as exc:
        die(str(exc))

    log.info("== 1/4 建索引（%s）" % adapter_name)
    if args.skip_index and os.path.exists(layout.scip_json):
        log.info("  复用已有索引：%s" % layout.scip_json)
    else:
        try:
            adapter.build(repo, layout.index_dir, cfg, log)
        except adapters.AdapterError as exc:
            die("建索引失败：%s" % exc, MISSING)
    idx_meta = adapters.read_meta(layout.index_dir)

    log.info("== 2/4 候选层：%s" % ", ".join(layer_names))
    ctx = layers_mod.LayerContext(repo, layout.scip_json, cfg, layout.layers_dir, log)
    groups = []
    for name in layer_names:
        for g in layers_mod.run_layer(name, ctx):
            groups.append((name, g))

    log.info("== 3/4 合并去重排序")
    cands = merge_mod.merge(groups, layer_names)
    _write_candidates(layout, cands)
    log.info("  候选 %d 组" % len(cands))

    log.info("== 4/4 材料包")
    bopt = dict(bundle.DEFAULTS)
    bopt.update(cfg.get("bundle") or {})
    if args.bundles is not None:
        bopt["limit"] = int(args.bundles)
    if args.no_types:
        bopt["types"] = False
    type_index = None
    if bopt.get("types") and cands:
        paths = {}
        for c in cands:
            for m in c["members"]:
                p = m.rsplit(":", 2)[0]
                paths.setdefault(p, None)
        try:
            type_index = typedecl.build(
                repo, layout.scip_json, list(paths), cfg.kept,
                iter_docs=lambda: indexfile.iter_documents(layout.scip_json), log=log)
        except Exception as exc:                      # 类型定义拿不到不该拖垮扫描
            log.info("  （类型定义跳过：%s）" % exc)
            type_index = None
    hashes = bundle.write_bundles(repo, layout.bundles_dir, cands, bopt, type_index, log)
    write_json(os.path.join(layout.bundles_dir, "bundles.json"), hashes)

    cinfo = store.commit_info(repo)
    wmeta = {
        "schema_version": SCHEMA_VERSION,
        "repo": repo,
        "commit": (cinfo or {}).get("sha") or "",
        "branch": (cinfo or {}).get("branch") or "",
        "adapter": adapter_name,
        "adapter_version": idx_meta.get("adapter_version") or adapter.version(cfg) or "",
        "layers": layer_names,
        "fingerprint": store.config_fingerprint(cfg),
        "counts": {"candidates": len(cands), "bundles": len(hashes)},
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    store.write_work_meta(layout, wmeta)

    if args.json:
        _print_json({
            "repo": repo,
            "commit": wmeta["commit"],
            "adapter": adapter_name,
            "layers": layer_names,
            "candidates": len(cands),
            "bundles": len(hashes),
            "fingerprint": wmeta["fingerprint"],
        })
    else:
        print("候选 %d 组，材料包 %d 份 -> %s" % (len(cands), len(hashes), layout.bundles_dir))
    return OK


# ---------------- judge ----------------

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


def _bundle_text(layout, cid):
    path = layout.bundle_path(cid)
    if not os.path.exists(path):
        die("候选 %s 没有材料包：%s（重跑 dv scan）" % (cid, path))
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _judge_one(cand, layout, cfg, system, endpoint, model, log):
    """跑一次模型判断；格式不合规时带问题重问一次。返回 (doc, error)。"""
    cid = cand["cid"]
    user = "候选号：%s\n\n%s" % (cid, _bundle_text(layout, cid))
    last = None
    for attempt in range(2):
        prompt_user = user if attempt == 0 else (
            user + "\n\n上一次输出不合规：%s\n请只回修正后的 JSON 对象。" % last)
        try:
            reply = provider_mod.complete(endpoint, cfg.judge_key(), model, system,
                                         prompt_user,
                                         timeout=int(cfg.get("judge.timeout_sec") or 120))
        except provider_mod.ProviderError as exc:
            return None, "调用失败：%s" % exc
        try:
            doc = parse_json_reply(reply)
            validate(doc, cand["members"], context=int(cfg.get("bundle.context") or 15))
            return doc, None
        except Invalid as exc:
            last = str(exc)
    return None, "格式不合规：%s" % last


def cmd_judge(args):
    log = Logger(args.quiet)
    repo, cfg, layout = _setup(args)
    cands = _select_candidates(layout, args.only)
    hashes = store.read_bundles_hashes(layout)
    endpoint = args.endpoint or cfg.get("judge.endpoint")
    model = args.model or cfg.get("judge.model")
    todo, skipped = [], 0
    for c in cands:
        cid = c["cid"]
        old = load_json(layout.verdict_path(cid))
        if old and not args.force and old.get("bundle_sha") == hashes.get(cid):
            skipped += 1
            continue
        todo.append(c)
    if args.dry_run:
        print("待判断 %d 组，跳过（已判且材料包未变）%d 组" % (len(todo), skipped))
        for c in todo:
            print("  %s  %s  %s" % (c["cid"], ",".join(c["layers"]), "; ".join(c["members"])[:120]))
        return OK
    if not todo:
        log.info("没有需要判断的候选（跳过 %d）" % skipped)
        forks = store.collect(layout)
        return FINDINGS if any(f["state"] == "要处理" for f in forks) else OK
    if not endpoint or not model:
        die("缺 judge.endpoint / judge.model（配置或 --endpoint/--model）", USAGE)
    if not cfg.judge_key():
        log.info("提示：环境变量 %s 为空（有些本地服务不需要密钥）"
                 % (cfg.get("judge.api_key_env") or "OPENAI_API_KEY"))

    system = provider_mod.system_prompt()
    parallel = max(1, int(args.parallel or cfg.get("judge.parallel") or 1))
    log.info("== 判断 %d 组（并行 %d，模型 %s）" % (len(todo), parallel, model))
    results = {}

    def work(c):
        doc, err = _judge_one(c, layout, cfg, system, endpoint, model, log)
        return c, doc, err

    if parallel == 1:
        it = (work(c) for c in todo)
    else:
        pool = ThreadPoolExecutor(max_workers=parallel)
        it = pool.map(work, todo)
    failed = 0
    for c, doc, err in it:
        cid = c["cid"]
        if err:
            failed += 1
            log.info("  %s 失败：%s" % (cid, err))
            results[cid] = {"cid": cid, "error": err}
            continue
        doc["bundle_sha"] = hashes.get(cid) or ""
        doc["model"] = model
        doc["judged_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        write_json(layout.verdict_path(cid), doc)
        results[cid] = {"cid": cid, "verdict": doc.get("verdict"),
                        "consistent": doc.get("consistent"),
                        "state": state_of(doc, None)}
        log.info("  %s → %s / consistent=%s" % (cid, doc.get("verdict"), doc.get("consistent")))

    forks = store.collect(layout)
    failed += sum(1 for r in results.values() if r.get("error"))
    if args.json:
        _print_json({"judged": len(todo) - failed, "failed": failed, "results": results})
    else:
        print("判断完成 %d 组，失败 %d 组" % (len(todo) - failed, failed))
    if failed:
        return JUDGE_FAIL
    return FINDINGS if any(f["state"] == "要处理" for f in forks) else OK


def cmd_verdict(args):
    repo, cfg, layout = _setup(args)
    cands = _select_candidates(layout, args.cid)
    if len(cands) != 1:
        die("--cid 只给一个候选号")
    cand = cands[0]
    if args.clear:
        row = {"cid": cand["cid"], "key": cand["key"], "verdict": "", "consistent": "",
               "note": args.note or "", "source": "human",
               "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    else:
        if args.verdict not in ("fork", "shared-shape", "unrelated", "unsure"):
            die("--verdict 必须是 fork/shared-shape/unrelated/unsure")
        if args.consistent not in ("yes", "no", "unknown"):
            die("--consistent 必须是 yes/no/unknown")
        row = {"cid": cand["cid"], "key": cand["key"],
               "verdict": args.verdict, "consistent": args.consistent,
               "severity": args.severity or "", "note": args.note or "",
               "author": args.author or "", "source": "human",
               "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    rows = []
    if os.path.exists(layout.feedback_jsonl):
        with open(layout.feedback_jsonl, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    try:
                        rows.append(json.loads(line))
                    except ValueError:
                        pass
    rows.append(row)
    from .judge import write_jsonl
    write_jsonl(layout.feedback_jsonl, rows)
    forks = store.collect(layout)
    state = next((f["state"] for f in forks if f["cid"] == cand["cid"]), "未判断")
    if args.json:
        _print_json({"cid": cand["cid"], "state": state})
    else:
        print("%s 人工结论已记录 → %s" % (cand["cid"], state))
    return OK


# ---------------- snapshot / diff / report ----------------

def cmd_snapshot(args):
    log = Logger(args.quiet)
    repo, cfg, layout = _setup(args)
    try:
        entry, meta, forks = store.save_snapshot(layout, repo, cfg, force=args.force, log=log)
    except RuntimeError as exc:
        die(str(exc), USAGE)
    if args.json:
        _print_json({"snapshot": entry, "meta": meta})
    else:
        print("快照 %s" % entry["name"])
    return OK


def cmd_diff(args):
    repo, cfg, layout = _setup(args)
    try:
        ea = store.resolve_snapshot(layout, args.a)
        eb = store.resolve_snapshot(layout, args.b)
    except KeyError as exc:
        die(str(exc.args[0]) if exc.args else str(exc))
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
        return USAGE
    return FINDINGS if diff_mod.has_action(result) else OK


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
    return FINDINGS if any(f.get("state") == "要处理" for f in forks) else OK


# ---------------- 小命令 ----------------

def cmd_layers(args):
    rows = layers_mod.describe()
    if args.json:
        _print_json([{"name": n, "title": t} for n, t in rows])
    else:
        for n, t in rows:
            print("%-10s %s" % (n, t))
    return OK


def cmd_adapters(args):
    rows = []
    for name in adapters.names():
        adapter = adapters.get(name)
        rows.append({"name": name, "help": adapter.help})
    if args.json:
        _print_json(rows)
    else:
        for r in rows:
            print("%-16s %s" % (r["name"], r["help"]))
    return OK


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
    return MISSING if doctor_mod.failed(rows) else OK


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
        return USAGE
    try:
        return args.func(args) or OK
    except KeyboardInterrupt:
        sys.stderr.write("dv: 中断\n")
        return 130


if __name__ == "__main__":
    sys.exit(main())
