"""命令行入口：dv

只做四件事：参数解析 → 调对应阶段 → 输出（stdout）/进度（stderr）→ 映射退出码。
业务规则、算法、重试、编排都在 `pipeline.py` / `algorithms/` / `judge/run.py` / `store.py`。
"""
import argparse
import json
import os
import re
import sys
import time

from . import __version__, adapters, algorithms, params as params_mod
from . import bench as bench_mod
from . import bundle, config as config_mod, demo as demo_mod, diff as diff_mod
from . import doctor as doctor_mod
from . import eval as eval_mod
from . import render, settings as settings_mod, store
from . import pipeline
from .judge import run as judge_run, state_of as judge_state_of
from .layout import Layout, find_repo, resolve_feedback_path
from .log import Logger
from .params import ParamError, resolve as resolve_params
from .profiles import ProfileError
from .protocol import (CONSISTENTS, EXIT_FINDINGS, EXIT_JUDGE_FAIL, EXIT_MISSING,
                       EXIT_OK, EXIT_USAGE, SEVERITIES, STATUS_ACTION,
                       STATUS_NOT_FORK, VERDICTS)

_HEX_KEY_RE = re.compile(r"^[0-9a-f]{16}$")


def die(msg, code=EXIT_USAGE):
    sys.stderr.write("dv: %s\n" % msg)
    sys.exit(code)


def _repo(args):
    return os.path.abspath(os.path.expanduser(args.repo or find_repo(".")))


def _setup(args):
    """解析 repo/配置/layout。**不建目录**：只读命令（report/diff）不应有写盘副作用，
    目录由真正写盘的阶段（scan/judge/verdict/snapshot）按需创建。"""
    repo = _repo(args)
    try:
        cfg = config_mod.load(repo, getattr(args, "config", None))
    except config_mod.ConfigError as exc:
        die(str(exc))
    try:
        fb = resolve_feedback_path(repo, cfg.get("ledger.feedback_path") or "",
                                   getattr(args, "feedback", None))
    except ValueError as exc:
        die(str(exc))
    return repo, cfg, Layout(repo, feedback_path=fb)


def _resolve_change_scope(repo, changed_ref=None, files_spec=None):
    """解析 PR/本地变更范围 -> (changed_ranges, changed_files, scope_label)。"""
    if not changed_ref and not files_spec:
        return None, None, None
    ranges = None
    files = None
    parts = []
    if changed_ref:
        try:
            diff_text, untracked = store.git_diff_u0(repo, changed_ref)
        except RuntimeError as exc:
            die(str(exc), EXIT_USAGE)
        ranges = diff_mod.parse_unified_diff(diff_text)
        for p in untracked:
            norm = str(p).replace("\\", "/").lstrip("/")
            if norm.startswith("./"):
                norm = norm[2:]
            ranges.setdefault(norm, [])
        parts.append("changed:%s" % changed_ref)
    if files_spec:
        files = set()
        for raw in files_spec.split(","):
            norm = raw.strip().replace("\\", "/").lstrip("/")
            if norm.startswith("./"):
                norm = norm[2:]
            if norm:
                files.add(norm)
        if not files:
            die("--files 不能为空", EXIT_USAGE)
        parts.append("files:%s" % ",".join(sorted(files)[:3]))
    return ranges, files, " ".join(parts)


def _print_json(doc):
    sys.stdout.write(json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True) + "\n")


def _parse_algo_list(text, where):
    """CLI 简写：'fieldset@4,samename' -> [{'name': 'fieldset', 'version': 4}, {'name': 'samename'}]"""
    if not text:
        return None
    out = []
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        name, sep, ver = part.partition("@")
        entry = {"name": name.strip()}
        if sep:
            try:
                entry["version"] = int(ver)
            except ValueError:
                die("%s 的版本号必须是整数：%r" % (where, part))
        out.append(entry)
    return out


def _parse_algo_one(text, where):
    if not text:
        return None
    items = _parse_algo_list(text, where)
    if not items or len(items) != 1:
        die("%s 只能给一个算法：name[@version]" % where)
    return items[0]


def _attach_config_params(entries, cfg_entries):
    """CLI 的 --layers/--merge 只覆盖选择（name/version）；同名算法的配置 params 保留。"""
    if not entries:
        return entries
    by_name = {}
    for e in cfg_entries or []:
        if isinstance(e, dict) and isinstance(e.get("name"), str) \
                and isinstance(e.get("params"), dict):
            by_name.setdefault(e["name"], dict(e["params"]))
    out = []
    for e in entries:
        e2 = dict(e)
        if "params" not in e2 and e2.get("name") in by_name:
            e2["params"] = dict(by_name[e2["name"]])
        out.append(e2)
    return out


def _select_candidates(layout, spec):
    """按 cid 或 key 过滤候选（`--only` / `verdict` 的输入）。"""
    cands = store.read_candidates(layout)
    if not cands:
        die("没有候选：先跑 dv scan")
    if not spec:
        return cands
    wanted = [x.strip() for x in spec.split(",") if x.strip()]
    rest = list(wanted)
    picked = []
    for c in cands:
        for w in list(rest):
            if w == c["cid"] or w == c["key"]:
                picked.append(c)
                rest.remove(w)
                break
    if rest:
        die("没有这些候选（cid/key）：%s" % ", ".join(sorted(rest)))
    return picked


# ---------------- scan ----------------

def cmd_scan(args):
    log = Logger(args.quiet)
    repo, cfg, layout = _setup(args)
    layers = _parse_algo_list(args.layers, "--layers")
    if layers:
        layers = _attach_config_params(layers, cfg.get("layers"))
    merge = _parse_algo_one(args.merge, "--merge")
    if merge:
        merge = _attach_config_params([merge], [cfg.get("merge")])[0]
    try:
        result = pipeline.run_scan(
            repo, cfg, layout, log,
            index=args.index, adapter=args.adapter, layers=layers, merge=merge,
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
    scoped = bool(args.only or args.changed or args.files)
    if args.changed or args.files:
        changed_ranges, changed_files, scope_label = _resolve_change_scope(
            repo, args.changed, args.files)
        total = len(cands)
        cands, out_of_scope = diff_mod.filter_by_changes(
            cands, changed_ranges=changed_ranges, changed_files=changed_files)
        log.info("范围 %s：命中 %d / %d 组（跳过 %d 组）"
                 % (scope_label, len(cands), total, out_of_scope))
        if not cands:
            if args.json:
                _print_json({"judged": 0, "failed": 0, "skipped": total, "results": {}})
            else:
                print("没有命中变更范围的候选（全仓 %d 组）" % total)
            return EXIT_OK

    human_not_fork = set()
    if not args.force:
        for key, fb in store.human_feedback(layout).items():
            if fb.get("verdict") and judge_state_of(None, fb) == STATUS_NOT_FORK:
                human_not_fork.add(key)

    todo, skipped, missing = judge_run.plan(
        layout, cands, force=args.force, skip_keys=human_not_fork)

    if args.dry_run:
        print("待判断 %d 组，跳过（已判且材料包未变或人工已标非分叉）%d 组，无材料包 %d 组"
              % (len(todo), skipped, len(missing)))
        for c in todo:
            print("  %s  %s  %s" % (c["cid"], c["key"],
                                    "; ".join(c["members"])[:120]))
        return EXIT_OK

    if missing and args.only:
        die("这些候选没有材料包：%s（scan 时 bundle.limit 限制了？重跑 dv scan）"
            % ", ".join(c["cid"] for c in missing))
    if missing:
        log.info("跳过 %d 个没有材料包的候选（bundle.limit）" % len(missing))

    scope_keys = {c["key"] for c in cands} if scoped else None
    if not todo:
        log.info("没有需要判断的候选（跳过 %d）" % skipped)
        forks = store.collect(layout)
        check = [f for f in forks if scope_keys is None or f["key"] in scope_keys]
        return EXIT_FINDINGS if any(f["state"] == STATUS_ACTION for f in check) else EXIT_OK

    endpoint = args.endpoint or cfg.get("judge.endpoint")
    model = args.model or cfg.get("judge.model")
    if not endpoint or not model:
        die("缺 judge.endpoint / judge.model（配置或 --endpoint/--model）", EXIT_USAGE)
    if not cfg.judge_key():
        log.info("提示：环境变量 %s 为空（有些本地服务不需要密钥）"
                 % (cfg.get("judge.api_key_env") or "OPENAI_API_KEY"))
    try:
        settings_mod.validate_ops(cfg)
        bparams = resolve_params(bundle.PARAMS, cfg.get("bundle"), where="bundle")
    except ParamError as exc:
        die(str(exc), EXIT_USAGE)
    if args.parallel is not None:
        if args.parallel < 1:
            die("--parallel 必须 ≥ 1", EXIT_USAGE)
        parallel = args.parallel
    else:
        parallel = cfg.get("judge.parallel")
    log.info("== 判断 %d 组（并行 %s，模型 %s）" % (len(todo), parallel, model))
    try:
        out = judge_run.run(cfg, layout, todo, endpoint=endpoint, model=model,
                            parallel=parallel, context=bparams["context"], log=log)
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
    check = [f for f in forks if scope_keys is None or f["key"] in scope_keys]
    return EXIT_FINDINGS if any(f["state"] == STATUS_ACTION for f in check) else EXIT_OK


def cmd_verdict(args):
    repo, cfg, layout = _setup(args)
    target = (args.target or "").strip()
    has_cands = os.path.isfile(layout.candidates_jsonl)
    cand = None
    if has_cands:
        cands = store.read_candidates(layout)
        wanted = [x.strip() for x in target.split(",") if x.strip()]
        if len(wanted) != 1:
            die("verdict 一次只接受一个候选（cid 或 key）")
        hits = [c for c in cands if c["cid"] == wanted[0] or c["key"] == wanted[0]]
        if hits:
            cand = hits[0]
        elif _HEX_KEY_RE.match(wanted[0]):
            cand = {"cid": "", "key": wanted[0]}
        else:
            die("没有这些候选（cid/key）：%s" % wanted[0])
    elif _HEX_KEY_RE.match(target):
        cand = {"cid": "", "key": target}
    else:
        die("没有候选：先跑 dv scan（或直接传 16 位 key）")

    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if args.clear:
        row = {"cid": cand["cid"], "key": cand["key"], "verdict": "", "consistent": "",
               "note": args.note or "", "author": args.author or "", "source": "human", "at": now}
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
    if has_cands and cand["cid"]:
        forks = store.collect(layout)
        state = next((f["state"] for f in forks if f["key"] == cand["key"]), "未判断")
    else:
        state = judge_state_of(None, row if row.get("verdict") else None)
    label = cand["cid"] or cand["key"]
    if args.json:
        _print_json({"cid": cand["cid"], "key": cand["key"], "state": state})
    else:
        print("%s（%s）人工结论已记录 → %s" % (label, cand["key"], state))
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
    over = {}
    if args.match_overlap_min is not None:
        over["match_overlap_min"] = args.match_overlap_min
    try:
        dparams = resolve_params(diff_mod.PARAMS, over, where="diff")
    except ParamError as exc:
        die(str(exc))
    meta_a, forks_a = store.load_snapshot(layout, ea["name"])
    meta_b, forks_b = store.load_snapshot(layout, eb["name"])
    comparable, warnings = diff_mod.comparability(meta_a, meta_b)
    result = diff_mod.diff_forks(forks_a, forks_b,
                                 match_overlap_min=dparams["match_overlap_min"])
    result["comparable"] = comparable
    result["warnings"] = warnings
    if args.format == "json":
        _print_json({"a": ea["name"], "b": eb["name"], "comparable": comparable,
                     "warnings": warnings, "match_overlap_min": dparams["match_overlap_min"],
                     "diff": result})
    elif args.format == "md":
        print("```text\n%s\n```" % diff_mod.render_text(ea["name"], eb["name"], result, warnings))
    else:
        print(diff_mod.render_text(ea["name"], eb["name"], result, warnings))
    if not comparable:
        return EXIT_USAGE
    return EXIT_FINDINGS if diff_mod.has_action(result) else EXIT_OK


def cmd_report(args):
    repo, cfg, layout = _setup(args)
    use_work = bool(args.work or (not args.snapshot and (args.changed or args.files)))
    if args.snapshot:
        try:
            entry = store.resolve_snapshot(layout, args.snapshot)
        except KeyError as exc:
            die(str(exc.args[0]) if exc.args else str(exc))
        meta, forks = store.load_snapshot(layout, entry["name"])
    elif use_work:
        if not os.path.isfile(layout.candidates_jsonl):
            die("没有候选：先跑 dv scan", EXIT_USAGE)
        meta = store.read_work_meta(layout)
        forks = store.build_forks(layout)
    else:
        try:
            entry = store.resolve_snapshot(layout, None)
        except KeyError as exc:
            die(str(exc.args[0]) if exc.args else str(exc))
        meta, forks = store.load_snapshot(layout, entry["name"])

    total_candidates = len(forks)
    touched_by_key = None
    scope_label = None
    if args.changed or args.files:
        changed_ranges, changed_files, scope_label = _resolve_change_scope(
            repo, args.changed, args.files)
        forks, _skipped = diff_mod.filter_by_changes(
            forks, changed_ranges=changed_ranges, changed_files=changed_files)
        touched_by_key = {
            f["key"]: diff_mod.touched_members(
                f, changed_ranges=changed_ranges, changed_files=changed_files)
            for f in forks if f.get("key")
        }

    baseline_info = None
    if args.baseline:
        try:
            base_meta, base_forks = store.load_baseline(layout, args.baseline)
        except (KeyError, ValueError, OSError) as exc:
            die(str(exc.args[0]) if exc.args else str(exc), EXIT_USAGE)
        comparable, warnings = diff_mod.comparability(base_meta, meta)
        baseline_info = {
            "name": base_meta.get("name") or args.baseline,
            "comparable": comparable,
            "warnings": warnings,
            "by_key": diff_mod.annotate_baseline(forks, base_forks),
        }

    if args.format == "json":
        extra = {}
        if scope_label is not None:
            extra["scope"] = {"label": scope_label, "total_candidates": total_candidates,
                              "matched": len(forks), "touched": touched_by_key or {}}
        if baseline_info is not None:
            extra["baseline"] = baseline_info
        print(render.snapshot_json(meta, forks, extra=extra or None))
    elif args.format == "pr-md":
        print(render.pr_md(meta, forks, baseline_info=baseline_info,
                           touched_by_key=touched_by_key,
                           total_candidates=total_candidates if scope_label is not None else None,
                           scope_label=scope_label))
    elif args.format == "md":
        print(render.snapshot_md(meta, forks))
    else:
        print(render.snapshot_text(meta, forks))
    return EXIT_FINDINGS if any(f.get("state") == STATUS_ACTION for f in forks) else EXIT_OK


def cmd_demo(args):
    log = Logger(args.quiet)
    try:
        out = demo_mod.run(workdir=args.keep, log=log)
    except demo_mod.DemoError as exc:
        die(str(exc), EXIT_USAGE)
    if args.json:
        _print_json(out)
        return EXIT_OK
    print("examples/shop：同一条「税额计算」写在 3 个文件里")
    print("  src/rules/cart.ts:6      非 CN 地区 -> 8%")
    print("  src/rules/invoice.ts:6   与 cart 一致")
    print("  src/rules/checkout.ts:6  非 CN 地区 -> 13%   <- 已经分道")
    print()
    print("1) scan（prebuilt 索引，不走 Node/SCIP）  -> 候选 %d 组、材料包 %d 份"
          % (out["scan"]["candidates"], out["scan"]["bundles"]))
    state = out["forks"][0]["state"] if out["forks"] else "?"
    print("2) judge（canned 回复，仍过同一套 validate）-> 状态：%s" % state)
    print("3) snapshot -> %s" % out["snapshot"]["name"])
    print("4) report ->")
    print()
    print(out["report"])
    print()
    caps = out.get("capabilities") or {}
    print("5) v2 能力边界（examples/edge，离线）")
    print("   同文件配对=%s  字面量差异=%s  hex/科学计数=%s  私有字段=%s  正则不吞行=%s"
          % (caps.get("same_file_pair"), caps.get("literal_diff"),
             caps.get("hex_sci_literals"), caps.get("private_field_kept"),
             caps.get("regex_not_leaked")))
    print("   complete-link 不串链=%s  merge 分层截断=%s（省略 %d 个成员）  name_sim 线索=%d 组"
          % (caps.get("complete_link_no_chain"), caps.get("merge_truncated"),
             len(caps.get("omitted") or []), caps.get("name_sim_candidates", 0)))
    print()
    if out["kept"]:
        print("已保留演示仓库：%s" % out["dir"])
        print("  cd %s && dv config show   # 继续探索；dv report / dv diff 也可用" % out["dir"])
    else:
        print("临时目录已清理；加 --keep DIR 可保留（可 cd 进去继续 dv report / dv config show）")
    return EXIT_OK


# ---------------- 小命令 ----------------

def cmd_layers(args):
    rows = algorithms.describe("layer") + algorithms.describe("merge")
    if args.json:
        _print_json(rows)
        return EXIT_OK
    for r in rows:
        label = "%s@%d" % (r["name"], r["version"])
        defaults = ", ".join("%s=%s" % (k, v["default"])
                             for k, v in (r["params"] or {}).items()) or "-"
        print("%-6s %-16s %-28s %s  [%s]"
              % (r["kind"], label, r["title"], defaults, r["impl_sha"]))
    return EXIT_OK


def cmd_adapters(args):
    rows = [{"name": n, "help": adapters.get(n).help} for n in adapters.names()]
    if args.json:
        _print_json(rows)
    else:
        for r in rows:
            print("%-16s %s" % (r["name"], r["help"]))
    return EXIT_OK


def cmd_config(args):
    repo = _repo(args)
    try:
        cfg = config_mod.load(repo, getattr(args, "config", None))
        st = settings_mod.resolve(cfg)
    except (config_mod.ConfigError, settings_mod.SettingsError, ParamError,
            algorithms.AlgorithmError, ProfileError) as exc:
        die(str(exc))
    pub = st.public(cfg)
    if args.json:
        _print_json(pub)
        return EXIT_OK
    print("fingerprint %s" % pub["fingerprint"])
    print("versions    %s" % json.dumps(pub["versions"], sort_keys=True))
    for layer in pub["layers"]:
        print("layer       %s@%d  %s  impl=%s" % (layer["name"], layer["version"],
                                                   layer["title"], layer["impl_sha"]))
        for k in sorted(layer["params"]):
            print("    %-24s = %-10r (%s)" % (k, layer["params"][k],
                                               layer["param_sources"][k]))
    m = pub["merge"]
    print("merge       %s@%d  %s  impl=%s" % (m["name"], m["version"], m["title"], m["impl_sha"]))
    for k in sorted(m["params"]):
        print("    %-24s = %-10r (%s)" % (k, m["params"][k], m["param_sources"][k]))
    print("bundle:")
    for k in sorted(pub["bundle"]["params"]):
        print("    %-24s = %-10r (%s)" % (k, pub["bundle"]["params"][k],
                                           pub["bundle"]["param_sources"][k]))
    print("index       profile=%s include=%s exclude=%s"
          % (pub["index"]["profile"], pub["index"]["include"], pub["index"]["exclude"]))
    print("adapter     %s" % json.dumps(pub["adapter"], ensure_ascii=False))
    print("judge       %s" % json.dumps(pub["judge"], ensure_ascii=False))
    return EXIT_OK


def cmd_bench(args):
    log = Logger(args.quiet)
    repo = _repo(args)
    try:
        cfg = config_mod.load(repo, getattr(args, "config", None))
    except config_mod.ConfigError as exc:
        die(str(exc))
    layers = _parse_algo_list(args.layers, "--layers")
    if layers:
        layers = _attach_config_params(layers, cfg.get("layers"))
    try:
        report = bench_mod.run(repo, os.path.abspath(os.path.expanduser(args.index)),
                               layers=layers, clone_count=args.clones,
                               seed=args.seed, log=log)
    except (bench_mod.BenchError, config_mod.ConfigError, FileNotFoundError) as exc:
        die(str(exc))
    if args.out:
        from .jsonio import write_json
        write_json(args.out, report)
    if args.json:
        _print_json(report)
    else:
        print(bench_mod.render_text(report))
    return EXIT_OK


def cmd_eval(args):
    repo, cfg, layout = _setup(args)
    try:
        entry = store.resolve_snapshot(layout, args.snapshot)
    except KeyError as exc:
        die(str(exc))
    meta, forks = store.load_snapshot(layout, entry["name"])
    labels_path = (os.path.abspath(os.path.expanduser(args.labels))
                   if args.labels else layout.eval_labels_jsonl)
    try:
        _rows, by_key = eval_mod.load_labels(labels_path)
    except eval_mod.EvalError as exc:
        die(str(exc))
    report = eval_mod.evaluate(forks, by_key)
    if args.second_labels:
        second_path = os.path.abspath(os.path.expanduser(args.second_labels))
        try:
            _rows2, by_key2 = eval_mod.load_labels(second_path)
        except eval_mod.EvalError as exc:
            die(str(exc))
        report["label_agreement"] = eval_mod.agreement(by_key, by_key2)
    if args.json:
        doc = dict(report)
        doc["snapshot"] = {"name": meta.get("name") or entry["name"],
                           "commit": meta.get("commit") or entry.get("commit") or ""}
        _print_json(doc)
    else:
        print(eval_mod.render_text(report, meta))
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
        sp.add_argument("--config", help="配置文件（默认 <repo>/divergence.json，或 $DIVERGENCE_CONFIG）")
        sp.add_argument("--quiet", action="store_true", help="不打印进度")

    s = sub.add_parser("scan", help="索引 → 候选算法 → merge → 材料包")
    add_common(s)
    s.add_argument("--adapter", help="适配器名（默认配置里的 adapter.name）")
    s.add_argument("--index", help="直接用一个现成的 SCIP JSON（= prebuilt 适配器）")
    s.add_argument("--layers", help="覆盖 layers：name[@version],…（不带参数的覆盖写法）")
    s.add_argument("--merge", help="覆盖 merge：name[@version]")
    s.add_argument("--bundles", type=int, help="只给前 N 个候选写材料包（0=全部）")
    s.add_argument("--no-types", action="store_true", help="材料包不带类型定义一节")
    s.add_argument("--skip-index", action="store_true", help="复用已有索引，不重建")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_scan)

    j = sub.add_parser("judge", help="对材料包做 AI 判断（模型只给判断，状态由脚本算）")
    add_common(j)
    j.add_argument("--only", help="只判这些候选（cid 或 key，逗号分隔）")
    j.add_argument("--changed", help="只判与 git diff <ref> 改动行相交的候选（如 origin/main）")
    j.add_argument("--files", help="只判涉及这些仓库相对路径的候选（逗号分隔）")
    j.add_argument("--feedback", help="覆盖 feedback.jsonl 路径（默认配置或工作目录内）")
    j.add_argument("--endpoint", help="OpenAI 兼容服务的 /v1 根")
    j.add_argument("--model", help="模型名")
    j.add_argument("--parallel", type=int, help="并发数")
    j.add_argument("--force", action="store_true", help="已有结论/人工非分叉也重判")
    j.add_argument("--dry-run", action="store_true", help="只列出待判候选")
    j.add_argument("--json", action="store_true")
    j.set_defaults(func=cmd_judge)

    v = sub.add_parser("verdict", help="记录人工结论（覆盖 AI 判断）")
    add_common(v)
    v.add_argument("target", metavar="CID_OR_KEY")
    v.add_argument("--verdict", default="fork")
    v.add_argument("--consistent", default="unknown")
    v.add_argument("--severity", default="")
    v.add_argument("--note", default="")
    v.add_argument("--author", default="")
    v.add_argument("--clear", action="store_true", help="清掉这条候选的人工结论")
    v.add_argument("--feedback", help="覆盖 feedback.jsonl 路径（默认配置或工作目录内）")
    v.add_argument("--json", action="store_true")
    v.set_defaults(func=cmd_verdict)

    sn = sub.add_parser("snapshot", help="把当前结果按提交存成快照")
    add_common(sn)
    sn.add_argument("--force", action="store_true", help="HEAD 与扫描时不一致也存")
    sn.add_argument("--feedback", help="覆盖 feedback.jsonl 路径（默认配置或工作目录内）")
    sn.add_argument("--json", action="store_true")
    sn.set_defaults(func=cmd_snapshot)

    d = sub.add_parser("diff", help="对比两期快照")
    add_common(d)
    d.add_argument("a", metavar="A", help="旧快照（名字或提交前缀）")
    d.add_argument("b", metavar="B", help="新快照（名字或提交前缀）")
    d.add_argument("--match-overlap-min", type=float, default=None,
                   help="对比配对阈值（默认 0.5）")
    d.add_argument("--format", choices=("text", "md", "json"), default="text")
    d.set_defaults(func=cmd_diff)

    r = sub.add_parser("report", help="从快照或工作目录出报告")
    add_common(r)
    r.add_argument("--snapshot", help="快照名（默认最新一期；指定 --work/--changed/--files 时改读工作目录）")
    r.add_argument("--work", action="store_true", help="直接读取工作目录当前候选与判断（不要求先 dv snapshot）")
    r.add_argument("--changed", help="只报与 git diff <ref> 改动行相交的候选（如 origin/main）")
    r.add_argument("--files", help="只报涉及这些仓库相对路径的候选（逗号分隔）")
    r.add_argument("--baseline", help="可选基线快照（JSON 文件 / 快照目录 / 快照名）")
    r.add_argument("--feedback", help="覆盖 feedback.jsonl 路径（默认配置或工作目录内）")
    r.add_argument("--format", choices=("text", "md", "pr-md", "json"), default="text")
    r.set_defaults(func=cmd_report)

    ly = sub.add_parser("layers", help="列出候选算法（含版本与默认参数）")
    ly.add_argument("--json", action="store_true")
    ly.set_defaults(func=cmd_layers)

    ad = sub.add_parser("adapters", help="列出索引适配器")
    ad.add_argument("--json", action="store_true")
    ad.set_defaults(func=cmd_adapters)

    cf = sub.add_parser("config", help="配置")
    csub = cf.add_subparsers(dest="config_cmd", required=True)
    cf_show = csub.add_parser("show", help="打印生效参数、来源与口径指纹")
    add_common(cf_show)
    cf_show.add_argument("--json", action="store_true")
    cf_show.set_defaults(func=cmd_config)

    dm = sub.add_parser("demo", help="离线自包含演示：examples/shop（prebuilt 索引 + canned 判断）")
    dm.add_argument("--keep", metavar="DIR", help="把演示仓库保留到 DIR（默认临时目录跑完即删）")
    dm.add_argument("--quiet", action="store_true")
    dm.add_argument("--json", action="store_true")
    dm.set_defaults(func=cmd_demo)

    bn = sub.add_parser("bench", help="候选算法基准：植入克隆召回 + 标签口径 + 成本")
    add_common(bn)
    bn.add_argument("--index", required=True, help="SCIP JSON 索引（bench 只读索引）")
    bn.add_argument("--layers", help="要测的算法：name[@version],…（默认用配置里的 layers）")
    bn.add_argument("--clones", type=int, default=24, help="抽多少个定义单元做克隆")
    bn.add_argument("--seed", type=int, default=0)
    bn.add_argument("--out", help="把报告写到文件（JSON）")
    bn.add_argument("--json", action="store_true")
    bn.set_defaults(func=cmd_bench)

    ev = sub.add_parser("eval", help="真实标注评估：precision@k / AI 改判率 / 堆积 / 未判断")
    add_common(ev)
    ev.add_argument("--snapshot", help="快照名（默认最新一期）")
    ev.add_argument("--labels", help="labels.jsonl（默认用工作目录 eval/labels.jsonl）")
    ev.add_argument("--second-labels", help="第二遍独立标注（报一致率 / Cohen's kappa）")
    ev.add_argument("--json", action="store_true")
    ev.set_defaults(func=cmd_eval)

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
