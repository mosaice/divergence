"""快照：把某个提交上的分叉集合存成不可变的一份，并维护清单 index.json。

    snapshots/<YYYYMMDD>-<sha10>/
        meta.json       versions / algorithms / fingerprint / commit / counts / stale
        forks.json.gz   [{key, cid, layers, sources, score, evidence, members, state, stale, ai, human}]

身份规则：
- 候选身份 = 稳定 `key`（成员「文件:名字」集合，行号/顺序无关）；
- 材料包按 `<key>.md` 存；判断按 `<key>.json` 存；
- 判断绑定材料包内容 hash（`bundle_sha`）：材料包变了（上下文/成员/类型定义变）就 stale，
  不参与状态；重跑 `dv judge` 重判；
- 人工结论（feedback.jsonl）只按稳定 `key` 归属；
- 快照绑定 HEAD（不一致拒绝，`--force` 才写并标 forced）；清单按存档顺序。
"""
import gzip
import json
import os
import subprocess
import tempfile
import time

from .jsonio import load_json, load_jsonl, write_json, write_jsonl
from .judge import provider as judge_provider
from .judge import state_of
from .protocol import (STATUS_ACTION, STATUS_PENDING, STATUSES, STATUS_UNJUDGED,
                       VERSIONS, count_states)

# 快照条目 ai 里保留 model/prompt_sha/judged_at 供审计；只剔掉身份绑定字段。
AI_META_KEYS = ("bundle_sha", "key", "cid")


# ---------- git ----------

def git(repo, *args, **kwargs):
    timeout = kwargs.get("timeout", 30)
    try:
        proc = subprocess.run(["git"] + list(args), cwd=repo, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, "", str(exc)
    return (proc.returncode, proc.stdout.decode("utf-8", "replace").strip(),
            proc.stderr.decode("utf-8", "replace").strip())


def git_diff_u0(repo, base_ref):
    """取相对 base_ref 的 unified=0 diff 及（当 base_ref=='HEAD' 时的）未跟踪文件列表。"""
    ref = str(base_ref or "").strip()
    if not ref or ref.startswith("-") or "\x00" in ref:
        raise RuntimeError("非法的 git ref：%r" % (base_ref,))
    if ref == "HEAD":
        rc, out, err = git(repo, "-c", "core.quotepath=false", "diff",
                           "--no-color", "--no-ext-diff", "-U0", "HEAD")
        if rc != 0:
            raise RuntimeError("git diff HEAD 失败：%s" % (err or rc))
        rc_u, out_u, _err_u = git(repo, "-c", "core.quotepath=false", "ls-files",
                                  "--others", "--exclude-standard")
        untracked = [ln.strip() for ln in out_u.splitlines() if ln.strip()] if rc_u == 0 else []
        return out, untracked
    spec = ref if ".." in ref else (ref + "...HEAD")
    rc, out, err = git(repo, "-c", "core.quotepath=false", "diff",
                       "--no-color", "--no-ext-diff", "-U0", spec)
    if rc != 0:
        raise RuntimeError("git diff %s 失败：%s" % (spec, err or rc))
    return out, []


def commit_info(repo, ref="HEAD"):
    """返回 {sha, short, branch, date, subject}；取不到返回 None。"""
    rc, sha, _ = git(repo, "rev-parse", ref)
    if rc != 0 or not sha:
        return None
    _rc, subject, _ = git(repo, "log", "-1", "--format=%s", ref)
    _rc, stamp, _ = git(repo, "log", "-1", "--format=%ct", ref)
    _rc, branch, _ = git(repo, "rev-parse", "--abbrev-ref", ref)
    date = ""
    if stamp.strip().isdigit():
        date = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(stamp)))
    return {"sha": sha, "short": sha[:10],
            "branch": branch if branch and branch != "HEAD" else "",
            "date": date, "subject": subject}


# ---------- 候选 / 材料包 hash / 人工结论 ----------

def read_candidates(layout):
    return load_jsonl(layout.candidates_jsonl)


def read_bundles_hashes(layout):
    """{key: sha1(材料包全文)}"""
    return load_json(os.path.join(layout.bundles_json), {}) or {}


def human_feedback(layout):
    """feedback.jsonl -> {key: 最新一条人工结论}（只按稳定 key 归属）。"""
    out = {}
    for row in load_jsonl(layout.feedback_jsonl):
        key = row.get("key") or ""
        if key:
            out[key] = row
    return out


def append_feedback(layout, row):
    rows = load_jsonl(layout.feedback_jsonl)
    rows.append(row)
    write_jsonl(layout.feedback_jsonl, rows)


def _fresh_ai(layout, cand, bundles):
    """取这个候选的 AI 判断；key/bundle_sha/prompt_sha 任一不符 -> (None, stale=True)。"""
    key = cand["key"]
    raw = load_json(layout.verdict_path(key))
    if not raw:
        return None, False
    if raw.get("key") != key or raw.get("bundle_sha") != bundles.get(key):
        return None, True
    if raw.get("prompt_sha") != judge_provider.prompt_sha():
        return None, True
    ai = {k: v for k, v in raw.items() if k not in AI_META_KEYS}
    return ai, False


def build_forks(layout):
    """候选 + AI 判断 + 人工结论 -> 快照里的分叉条目列表。"""
    by_key = human_feedback(layout)
    bundles = read_bundles_hashes(layout)
    forks = []
    for cand in read_candidates(layout):
        key = cand["key"]
        ai, stale = _fresh_ai(layout, cand, bundles)
        human = by_key.get(key)
        if human:
            human = {k: v for k, v in human.items() if k in
                     ("verdict", "consistent", "severity", "note", "at", "author")}
            if not human.get("verdict"):          # --clear 写入的空记录 → 视为没有人工结论
                human = None
        fork = {
            "key": key,
            "cid": cand.get("cid") or "",
            "layers": cand.get("layers") or [],
            "sources": cand.get("sources") or [],
            "score": cand.get("score"),
            "evidence": cand.get("evidence") or "",
            "members": cand.get("members") or [],
            "state": state_of(ai, human),
            "stale": stale,
            "ai": ai or {},
            "human": human or {},
        }
        if cand.get("extra"):
            fork["extra"] = cand["extra"]
        forks.append(fork)
    return forks


# ---------- 工作目录 meta ----------

def work_meta_path(layout):
    return os.path.join(layout.work, "meta.json")


def write_work_meta(layout, meta):
    write_json(work_meta_path(layout), meta)


def read_work_meta(layout):
    return load_json(work_meta_path(layout), {}) or {}


# ---------- 快照读写 ----------

def snapshot_name(sha, ts=None):
    when = time.strftime("%Y%m%d", time.localtime(ts if ts is not None else time.time()))
    return "%s-%s" % (when, sha[:10])


def read_index(layout):
    return load_json(layout.index_json, {"snapshots": []}) or {"snapshots": []}


def list_snapshots(layout):
    return list(read_index(layout).get("snapshots") or [])


def resolve_snapshot(layout, query=None):
    """快照名 / 提交前缀 / key 前缀 -> 清单条目；不写就取最新一期（最后存档）。"""
    entries = list_snapshots(layout)
    if not entries:
        raise KeyError("还没有任何快照：先 dv snapshot")
    if not query or query in ("latest", "HEAD"):
        return entries[-1]
    hits = [e for e in entries if e["name"] == query
            or (e.get("commit") or "").startswith(query)
            or e["name"].endswith("-" + query)]
    if not hits:
        raise KeyError("找不到快照 %r；已有：%s"
                       % (query, ", ".join(e["name"] for e in entries)))
    return hits[-1]


def load_snapshot(layout, name):
    path = layout.snapshot_dir(name)
    meta = load_json(os.path.join(path, "meta.json"), {}) or {}
    forks_path = os.path.join(path, "forks.json.gz")
    forks = []
    if os.path.exists(forks_path):
        with gzip.open(forks_path, "rt", encoding="utf-8") as fh:
            forks = json.load(fh)
    return meta, forks


def load_baseline(layout, ref):
    """加载基线快照：支持 report --format json 文件、快照目录、或 layout 内快照名/提交前缀。"""
    raw = str(ref or "").strip()
    if not raw:
        raise ValueError("基线路径或快照名不能为空")
    expanded = os.path.abspath(os.path.expanduser(raw))
    if os.path.isfile(expanded):
        doc = load_json(expanded)
        if not isinstance(doc, dict) or not isinstance(doc.get("forks"), list):
            raise ValueError("基线 JSON 格式非法（需要含 forks 数组）：%s" % raw)
        meta = doc.get("snapshot") if isinstance(doc.get("snapshot"), dict) else {}
        return meta, doc["forks"]
    if os.path.isdir(expanded):
        meta_path = os.path.join(expanded, "meta.json")
        forks_path = os.path.join(expanded, "forks.json.gz")
        if not os.path.isfile(meta_path) and not os.path.isfile(forks_path):
            raise ValueError("基线目录缺少 meta.json / forks.json.gz：%s" % raw)
        meta = load_json(meta_path, {}) or {}
        forks = []
        if os.path.isfile(forks_path):
            with gzip.open(forks_path, "rt", encoding="utf-8") as fh:
                forks = json.load(fh)
        return meta, forks
    entry = resolve_snapshot(layout, raw)
    return load_snapshot(layout, entry["name"])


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
                "要么重跑 dv scan，要么 --force 强制存档"
                % (now_info["short"], recorded[:10]))
        forced = True
    name = snapshot_name(now_info["sha"])
    forks = build_forks(layout)
    snap_dir = layout.snapshot_dir(name)
    os.makedirs(snap_dir, exist_ok=True)
    forks_path = os.path.join(snap_dir, "forks.json.gz")
    fd, tmp_gz = tempfile.mkstemp(prefix=".tmp_", suffix=".tmp", dir=snap_dir)
    os.close(fd)
    try:
        with gzip.open(tmp_gz, "wt", encoding="utf-8") as fh:
            json.dump(forks, fh, ensure_ascii=False)
        os.replace(tmp_gz, forks_path)
    except BaseException:
        try:
            os.unlink(tmp_gz)
        except OSError:
            pass
        raise
    counts = count_states(forks)
    meta = {
        "versions": dict(VERSIONS),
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
        "ast_backends": wmeta.get("ast_backends") or {},
        "algorithms": wmeta.get("algorithms") or {},
        "fingerprint": wmeta.get("fingerprint") or "",
        "bundle": wmeta.get("bundle") or {},
        "index": wmeta.get("index") or {},
        "counts": counts,
        "total": len(forks),
        "stale": sum(1 for f in forks if f.get("stale")),
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "judge": {
            "prompt_sha": judge_provider.prompt_sha(),
            "models": sorted({(f.get("ai") or {}).get("model") for f in forks
                              if (f.get("ai") or {}).get("model")}),
            "prompt_shas": sorted({(f.get("ai") or {}).get("prompt_sha") for f in forks
                                   if (f.get("ai") or {}).get("prompt_sha")}),
            "judged": sum(1 for f in forks if (f.get("ai") or {}).get("model")),
        },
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
        "versions": {"candidates": VERSIONS["candidates"], "snapshot": VERSIONS["snapshot"]},
        "counts": counts,
        "total": len(forks),
    }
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
    counts = count_states(forks)
    write_json(layout.states_json, {
        "counts": counts,
        "by_cid": {f["cid"]: f["state"] for f in forks},
        "by_key": {f["key"]: f["state"] for f in forks},
    })
    return forks
