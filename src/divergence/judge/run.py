"""judge 阶段编排：选待判 → 读材料包 → 调模型 → 校验 → 落盘。

不决定退出码、不打印结果（那是 cli 的事）；只用 logger 报进度。
"""
import os
import time
from concurrent.futures import ThreadPoolExecutor

from ..jsonio import load_json, write_json
from . import Invalid, parse_json_reply, validate
from . import provider as provider_mod


def bundle_hashes(layout):
    return load_json(layout.bundles_json, {}) or {}


def plan(layout, cands, force=False):
    """(待判候选列表, 跳过数)：已有判断且 bundle_sha 等于当前材料包 hash 的跳过。"""
    hashes = bundle_hashes(layout)
    todo, skipped = [], 0
    for c in cands:
        old = load_json(layout.verdict_path(c["cid"]))
        if old and not force and old.get("bundle_sha") == hashes.get(c["cid"]):
            skipped += 1
            continue
        todo.append(c)
    return todo, skipped


def bundle_text(layout, cid):
    path = layout.bundle_path(cid)
    if not os.path.exists(path):
        raise FileNotFoundError("候选 %s 没有材料包：%s（重跑 dv scan）" % (cid, path))
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def judge_one(cand, layout, cfg, system, endpoint, model, api_key):
    """跑一次判断；格式不合规带问题重问一次。返回 (doc, error)。"""
    cid = cand["cid"]
    user = "候选号：%s\n\n%s" % (cid, bundle_text(layout, cid))
    timeout = int(cfg.get("judge.timeout_sec") or 120)
    context = int(cfg.get("bundle.context") or 15)
    last = None
    for attempt in range(2):
        prompt_user = user if attempt == 0 else (
            user + "\n\n上一次输出不合规：%s\n请只回修正后的 JSON 对象。" % last)
        try:
            reply = provider_mod.complete(endpoint, api_key, model, system,
                                          prompt_user, timeout=timeout)
        except provider_mod.ProviderError as exc:
            return None, "调用失败：%s" % exc
        try:
            doc = parse_json_reply(reply)
            validate(doc, cand["members"], context=context)
            return doc, None
        except Invalid as exc:
            last = str(exc)
    return None, "格式不合规：%s" % last


def run(cfg, layout, todo, endpoint, model, parallel=1, log=None):
    """对 todo 里的候选逐个判断，落 `<cid>.json`。返回 {judged, failed, results}。"""
    system = provider_mod.system_prompt()
    api_key = cfg.judge_key()
    hashes = bundle_hashes(layout)
    parallel = max(1, int(parallel or 1))

    def work(c):
        try:
            doc, err = judge_one(c, layout, cfg, system, endpoint, model, api_key)
        except FileNotFoundError as exc:
            return c, None, str(exc)
        return c, doc, err

    if parallel == 1:
        results_iter = (work(c) for c in todo)
        pool = None
    else:
        pool = ThreadPoolExecutor(max_workers=parallel)
        results_iter = pool.map(work, todo)

    results, failed = {}, 0
    try:
        for c, doc, err in results_iter:
            cid = c["cid"]
            if err:
                failed += 1
                results[cid] = {"cid": cid, "error": err}
                if log:
                    log.info("  %s 失败：%s" % (cid, err))
                continue
            doc["bundle_sha"] = hashes.get(cid) or ""
            doc["model"] = model
            doc["judged_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            write_json(layout.verdict_path(cid), doc)
            results[cid] = {"cid": cid, "verdict": doc.get("verdict"),
                            "consistent": doc.get("consistent")}
            if log:
                log.info("  %s → %s / consistent=%s"
                         % (cid, doc.get("verdict"), doc.get("consistent")))
    finally:
        if pool is not None:
            pool.shutdown(wait=True)
    return {"judged": len(todo) - failed, "failed": failed, "results": results}
