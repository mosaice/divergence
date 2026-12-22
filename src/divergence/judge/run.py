"""judge 阶段编排：选待判 → 读材料包 → 调模型 → 校验 → 落盘。

身份：判断结果按稳定 `key` 存 `50-judge/<key>.json`（内含 key/cid/bundle_sha），
`cid` 只作展示；`bundle_sha` 绑定材料包全文——材料包变了就重判。
运营旋钮（不从结果身份里来）：`judge.retries`（不合规/调用失败时重问次数）、
`judge.timeout_sec`、`judge.parallel`。
"""
import os
import time
from concurrent.futures import ThreadPoolExecutor

from ..jsonio import load_json, write_json
from ..protocol import VERSIONS
from . import Invalid, parse_json_reply, validate
from . import provider as provider_mod


def bundle_hashes(layout):
    """{key: sha1}"""
    return load_json(layout.bundles_json, {}) or {}


def plan(layout, cands, force=False):
    """(待判列表, 跳过数, 无材料包列表)。

    没写材料包的候选（scan 时 `bundle.limit` 限制了）不进待判；
    已有判断且 bundle_sha 等于当前材料包 hash 的跳过。
    """
    hashes = bundle_hashes(layout)
    todo, skipped, missing = [], 0, []
    for c in cands:
        key = c["key"]
        if key not in hashes:
            missing.append(c)
            continue
        old = load_json(layout.verdict_path(key))
        if old and not force and old.get("key") == key \
                and old.get("bundle_sha") == hashes.get(key):
            skipped += 1
            continue
        todo.append(c)
    return todo, skipped, missing


def bundle_text(layout, key):
    path = layout.bundle_path(key)
    if not os.path.exists(path):
        raise FileNotFoundError("候选 %s 没有材料包：%s（重跑 dv scan）" % (key, path))
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def judge_one(cand, layout, context, timeout, retries, endpoint, model, api_key, system):
    """跑一次判断；不合规/调用失败时按 retries 重问。返回 (doc, error)。"""
    key = cand["key"]
    user = "候选号：%s（key=%s）\n\n%s" % (cand["cid"], key, bundle_text(layout, key))
    last = None
    for attempt in range(max(1, retries + 1)):
        prompt_user = user if last is None else (
            user + "\n\n上一次输出不合规：%s\n请只回修正后的 JSON 对象。" % last)
        try:
            reply = provider_mod.complete(endpoint, api_key, model, system,
                                          prompt_user, timeout=timeout)
        except provider_mod.ProviderError as exc:
            last = "调用失败：%s" % exc
            continue
        try:
            doc = parse_json_reply(reply)
            validate(doc, cand["members"], context=context)
            return doc, None
        except Invalid as exc:
            last = "格式不合规：%s" % exc
    return None, last


def run(cfg, layout, todo, endpoint, model, parallel, context, log=None):
    """对 todo 里的候选逐个判断，落 `<key>.json`。返回 {judged, failed, results}。"""
    system = provider_mod.system_prompt()
    api_key = cfg.judge_key()
    timeout = int(cfg.get("judge.timeout_sec"))
    retries = int(cfg.get("judge.retries"))
    hashes = bundle_hashes(layout)
    parallel = max(1, int(parallel or 1))

    def work(c):
        try:
            doc, err = judge_one(c, layout, context, timeout, retries,
                                 endpoint, model, api_key, system)
        except FileNotFoundError as exc:
            return c, None, str(exc)
        return c, doc, err

    pool = None
    if parallel == 1:
        results_iter = (work(c) for c in todo)
    else:
        pool = ThreadPoolExecutor(max_workers=parallel)
        results_iter = pool.map(work, todo)

    results, failed = {}, 0
    try:
        for c, doc, err in results_iter:
            key = c["key"]
            if err:
                failed += 1
                results[key] = {"key": key, "cid": c["cid"], "error": err}
                if log:
                    log.info("  %s 失败：%s" % (c["cid"], err))
                continue
            doc["key"] = key
            doc["cid"] = c["cid"]
            doc["bundle_sha"] = hashes.get(key) or ""
            doc["model"] = model
            doc["prompt_sha"] = provider_mod.prompt_sha()
            doc["versions"] = {"judge": VERSIONS["judge"]}
            doc["judged_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            write_json(layout.verdict_path(key), doc)
            results[key] = {"key": key, "cid": c["cid"], "verdict": doc.get("verdict"),
                            "consistent": doc.get("consistent")}
            if log:
                log.info("  %s → %s / consistent=%s"
                         % (c["cid"], doc.get("verdict"), doc.get("consistent")))
    finally:
        if pool is not None:
            pool.shutdown(wait=True)
    return {"judged": len(todo) - failed, "failed": failed, "results": results}
