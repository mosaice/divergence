"""快照：把某个提交上的分叉集合存成不可变的一份，并维护清单 index.json。

    snapshots/<YYYYMMDD>-<sha10>/
        meta.json       schema / adapter / layers / commit / 口径指纹 / 计数
        forks.json.gz   [{key, cid, layers, score, evidence, members, state, stale, ai, human}]

同一提交再存一次会覆盖同名快照。当前 HEAD 与工作目录记录的提交不一致时拒绝存档
（`--force` 才写并标注 forced），防止把结果归到别的提交上。

判断绑定材料包：`judge/<cid>.json` 的 `bundle_sha` 必须等于当前
`bundles.json[<cid>]`，否则这份 AI 判断记 stale（不参与状态推导，`ai` 记空）。
人工结论只按稳定 `key` 归属（`cid` 是位置号，重扫会变，不参与归属）。
"""
import gzip
import hashlib
import json
import os
import subprocess
import time

from .jsonio import load_json, load_jsonl, write_json, write_jsonl
from .judge import state_of
from .model import group_key
from .protocol import (SCHEMA_VERSION, STATUS_ACTION, STATUS_PENDING, STATUSES)


# ---------- git ----------

def git(repo, *args, **kwargs):
    timeout = kwargs.get("timeout", 30)
    try:
        proc = subprocess.run(["git"] + list(args), cwd=repo, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, "", str(exc)
    return proc.returncode, proc.stdout.decode("utf-8", "replace").strip(), \
        proc.stderr.decode("utf-8", "replace").strip()


def commit_info(repo, ref="HEAD"):
    """返回 {sha, short, branch, date, subject}；取不到返回 None。"""
    rc, sha, _ = git(repo, "rev-parse", "HEAD")
    if rc != 0 or not sha:
        return None
    rc, subject, _ = git(repo, "log", "-1", "--format=%s", ref)
    rc, stamp, _ = git(repo, "log", "-1", "--format=%ct", ref)
    rc, branch, _ = git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    date = ""
    if stamp.strip().isdigit():
        date = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(stamp)))
    return {
        "sha": sha,
        "short": sha[:10],
        "branch": branch if branch and branch != "HEAD" else "",
        "date": date,
        "subject": subject,
    }


# ---------- 候选 / 人工结论 ----------

def read_candidates(layout):
    return load_jsonl(layout.candidates_jsonl)


def read_bundles_hashes(layout):
    return load_json(layout.bundles_json, {}) or {}


def human_feedback(layout):
    """feedback.jsonl -> {key: 最新一条人工结论}。

    只按稳定 key 归属：candidate 的 cid 是每次扫描按排序位置重排的，不参与匹配。
    """
    out = {}
    for row in load_jsonl(layout.feedback_jsonl):
        key = row.get("key") or ""
        if key:
            out[key] = row
    return out


def append_feedback(layout, row):
    """追加一条人工结论（同 key 取最后一条生效）。"""
    rows = load_jsonl(layout.feedback_jsonl)
    rows.append(row)
    write_jsonl(layout.feedback_jsonl, rows)


def _human_for(cand, by_key):
    return by_key.get(cand["key"]) or None


def _fresh_ai(layout, cand, bundles):
    """取这个候选的 AI 判断；材料包变了（bundle_sha 不符）返回 (None, stale=True)。"""
    raw = load_json(layout.verdict_path(cand["cid"]))
    if not raw:
        return None, False
    expected = bundles.get(cand["cid"])
    if not expected or raw.get("bundle_sha") != expected:
        return None, True
    ai = {k: v for k, v in raw.items() if k not in ("bundle_sha", "model", "judged_at")}
    return ai, False


def build_forks(layout):
    """候选 + AI 判断 + 人工结论 -> 快照里的分叉条目列表。"""
    by_key = human_feedback(layout)
    bundles = read_bundles_hashes(layout)
    forks = []
    for cand in read_candidates(layout):
        cid = cand["cid"]
        key = cand.get("key") or group_key(cand["members"])
        ai, stale = _fresh_ai(layout, cand, bundles)
        human = _human_for(cand, by_key)
        if human:
            human = {k: v for k, v in human.items() if k in
                     ("verdict", "consistent", "severity", "note", "at", "author")}
        forks.append({
            "key": key,
            "cid": cid,
            "layers": cand.get("layers") or [],
            "score": cand.get("score"),
            "evidence": cand.get("evidence") or "",
            "members": cand.get("members") or [],
            "state": state_of(ai, human),
            "stale": stale,
            "ai": ai or {},
            "human": human or {},
        })
    return forks


# ---------- 工作目录 meta ----------

def work_meta_path(layout):
    return os.path.join(layout.work, "meta.json")


def write_work_meta(layout, meta):
    write_json(work_meta_path(layout), meta)


def read_work_meta(layout):
    return load_json(work_meta_path(layout), {}) or {}


def config_fingerprint(cfg):
    """口径指纹：换层、换源码口径、换层参数都会变；变了就不能当同一口径比。"""
    payload = {
        "layers": cfg.get("layers"),
        "index": cfg.get("index"),
        "fieldset": cfg.get("fieldset"),
        "bundle": cfg.get("bundle"),
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


# ---------- 快照读写 ----------

def snapshot_name(sha, ts=None):
    when = time.strftime("%Y%m%d", time.localtime(ts if ts is not None else time.time()))
    return "%s-%s" % (when, sha[:10])


def read_index(layout):
    return load_json(layout.index_json, {"snapshots": []}) or {"snapshots": []}


def list_snapshots(layout):
    return list(read_index(layout).get("snapshots") or [])


def resolve_snapshot(layout, query=None):
    """快照名或提交前缀 -> 清单条目；不写就取最新一期。"""
    entries = list_snapshots(layout)
    if not entries:
        raise KeyError("还没有任何快照：先 dv snapshot")
    if not query or query in ("latest", "HEAD"):
        return entries[-1]
    hits = [e for e in entries if e["name"] == query or e.get("commit", "").startswith(query)
            or e["name"].endswith("-" + query)]
    if not hits:
        raise KeyError("找不到快照 %r；已有：%s" % (query, ", ".join(e["name"] for e in entries)))
    return hits[-1]


def load_snapshot(layout, name):
    path = os.path.join(layout.snapshots_dir, name)
    meta = load_json(os.path.join(path, "meta.json"), {}) or {}
    forks_path = os.path.join(path, "forks.json.gz")
    forks = []
    if os.path.exists(forks_path):
        with gzip.open(forks_path, "rt", encoding="utf-8") as fh:
            forks = json.load(fh)
    return meta, forks


def save_snapshot(layout, repo, cfg, force=False, log=None, extra_meta=None):
    """把当前工作目录的结果存成快照。返回 (entry, meta, forks)。"""
    wmeta = read_work_meta(layout)
    if not wmeta:
        raise RuntimeError("工作目录里没有 meta.json：先跑 dv scan")
    now_info = commit_info(repo)
    if not now_info:
        raise RuntimeError("%s 不是 git 仓库（或还没有提交），无法按提交存档" % repo)
    recorded = wmeta.get("commit") or ""
    forced = False
    if recorded and recorded != now_info["sha"]:
        if not force:
            raise RuntimeError(
                "当前 HEAD（%s）与扫描时记录的提交（%s）不一致；"
                "要么重跑 dv scan，要么 --force 强制存档" % (now_info["short"], recorded[:10]))
        forced = True
    name = snapshot_name(now_info["sha"])
    forks = build_forks(layout)
    snap_dir = os.path.join(layout.snapshots_dir, name)
    os.makedirs(snap_dir, exist_ok=True)
    with gzip.open(os.path.join(snap_dir, "forks.json.gz"), "wt", encoding="utf-8") as fh:
        json.dump(forks, fh, ensure_ascii=False)
    counts = {}
    for f in forks:
        counts[f["state"]] = counts.get(f["state"], 0) + 1
    meta = {
        "schema_version": SCHEMA_VERSION,
        "name": name,
        "commit": now_info["sha"],
        "commit_short": now_info["short"],
        "branch": now_info["branch"],
        "commit_date": now_info["date"],
        "commit_subject": now_info["subject"],
        "scanned_commit": recorded or now_info["sha"],
        "forced": forced,
        "adapter": wmeta.get("adapter") or "",
        "adapter_version": wmeta.get("adapter_version") or "",
        "layers": wmeta.get("layers") or [],
        "fingerprint": wmeta.get("fingerprint") or "",
        "schema_version_at_scan": wmeta.get("schema_version") or SCHEMA_VERSION,
        "counts": counts,
        "total": len(forks),
        "stale": sum(1 for f in forks if f.get("stale")),
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    if extra_meta:
        meta.update(extra_meta)
    write_json(os.path.join(snap_dir, "meta.json"), meta)

    index = read_index(layout)
    entries = list(index.get("snapshots") or [])
    entry = {
        "name": name,
        "commit": meta["commit"],
        "commit_short": meta["commit_short"],
        "branch": meta["branch"],
        "date": meta["commit_date"],
        "subject": meta["commit_subject"],
        "adapter": meta["adapter"],
        "fingerprint": meta["fingerprint"],
        "schema_version": SCHEMA_VERSION,
        "counts": counts,
        "total": len(forks),
    }
    # 同一快照重存：原地替换；新快照：追加到末尾。列表顺序 = 存档顺序，
    # 不按名字排（同一天里提交号的字典序与提交先后无关）。
    for i, e in enumerate(entries):
        if e.get("name") == name:
            entries[i] = entry
            break
    else:
        entries.append(entry)
    write_json(layout.index_json, {"snapshots": entries})
    if log:
        log.info("[snapshot] %s：%d 组候选 %s" % (name, len(forks), _counts_text(counts)))
    return entry, meta, forks


def _counts_text(counts):
    return " / ".join("%s %d" % (k, counts.get(k, 0)) for k in STATUSES if counts.get(k))


def collect(layout):
    """把当前判断结果汇总成 judged.jsonl / review.jsonl / states.json；返回 forks。"""
    forks = build_forks(layout)
    judged, review = [], []
    for f in forks:
        ai = f.get("ai") or {}
        if ai:
            judged.append({
                "cid": f["cid"], "key": f["key"], "state": f["state"],
                "verdict": ai.get("verdict"), "consistent": ai.get("consistent"),
                "severity": ai.get("severity"), "confidence": ai.get("confidence"),
                "title": ai.get("title") or "",
            })
        if f["state"] in (STATUS_ACTION, STATUS_PENDING):
            review.append({
                "cid": f["cid"], "key": f["key"], "state": f["state"],
                "title": (ai.get("title") or ""),
                "severity": (f.get("human") or {}).get("severity") or ai.get("severity") or "",
                "members": f["members"],
            })
    write_jsonl(layout.judged_jsonl, judged)
    write_jsonl(os.path.join(layout.judge_dir, "review.jsonl"), review)
    counts = {}
    for f in forks:
        counts[f["state"]] = counts.get(f["state"], 0) + 1
    write_json(layout.states_json, {
        "counts": counts,
        "by_cid": {f["cid"]: f["state"] for f in forks},
        "by_key": {f["key"]: f["state"] for f in forks},
    })
    return forks
