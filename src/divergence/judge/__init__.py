"""判断协议：模型只给「判断」，状态由脚本算。

- 模型/人读材料包，回一段 JSON（字段口径见 docs/protocol/30-judge.md）；
- `validate()` 只管格式：缺键、取值不在枚举、证据行号不在材料范围内，都算不合规；
- `state_of(ai, human)` 把判断换算成报告里的状态（要处理 / 待复核 / 一致 / 非分叉 / 未判断）：
  人工结论优先，其次 AI；状态永远不由模型直接给。
"""
import json
import os
import re

from ..model import parse_member

VERDICTS = ("fork", "shared-shape", "unrelated", "unsure")
CONSISTENTS = ("yes", "no", "unknown")
SEVERITIES = ("high", "medium", "low")
STATUSES = ("要处理", "待复核", "一致", "非分叉", "未判断")

MIN_EVIDENCE = 2
MAX_TITLE = 25
MAX_EXTRA_READS = 0

FORK_FIELDS = ("title", "impact", "severity")
_RANGE_RE = re.compile(r"([^\s`'\"()（），,]+):(\d+)(?:-(\d+))?")


class Invalid(Exception):
    """判断结果不合规。"""


def parse_json_reply(text):
    """从模型回复里取一个 JSON 对象（允许包在 ```json 代码块里）。"""
    if not isinstance(text, str):
        raise Invalid("回复不是字符串")
    s = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", s, re.S)
    if m:
        s = m.group(1).strip()
    start = s.find("{")
    end = s.rfind("}")
    if start < 0 or end < start:
        raise Invalid("回复里没有 JSON 对象")
    try:
        doc = json.loads(s[start:end + 1])
    except ValueError as exc:
        raise Invalid("回复 JSON 解析失败：%s" % exc)
    if not isinstance(doc, dict):
        raise Invalid("回复必须是 JSON 对象")
    return doc


def _member_windows(members, context=15):
    """成员路径 -> [(起, 止)]，含上下文窗口。"""
    out = {}
    for m in members:
        path, start, end, _name = parse_member(m)
        out.setdefault(path, []).append((max(1, start - context), end + context))
    return out


def _refs_in(text):
    return [(m.group(1), int(m.group(2))) for m in _RANGE_RE.finditer(text or "")]


def _check_refs(text, windows):
    """文本里出现的「路径:行号」必须落在某个成员窗口内；没有引用则放行。"""
    for m in _RANGE_RE.finditer(text or ""):
        path = m.group(1)
        line = int(m.group(2))
        if path not in windows:
            continue      # 只校验落在成员文件上的引用，其它文字（如 URL）不管
        spans = windows[path]
        if not any(lo <= line <= hi for lo, hi in spans):
            raise Invalid("证据行号不在材料包范围内：%s:%d" % (path, line))


def validate(doc, members, context=15):
    """检查一段判断 JSON 是否符合协议；不合规抛 Invalid（含全部问题）。"""
    problems = []
    if not isinstance(doc, dict):
        raise Invalid("判断必须是 JSON 对象")

    def bad(msg):
        problems.append(msg)

    verdict = doc.get("verdict")
    if verdict not in VERDICTS:
        bad("verdict 必须是 %s 之一" % "/".join(VERDICTS))
    consistent = doc.get("consistent", "unknown")
    if consistent not in CONSISTENTS:
        bad("consistent 必须是 %s 之一" % "/".join(CONSISTENTS))
    confidence = doc.get("confidence")
    if confidence not in SEVERITIES:
        bad("confidence 必须是 %s 之一" % "/".join(SEVERITIES))
    fact = doc.get("fact")
    if not isinstance(fact, str) or not fact.strip():
        bad("fact 必填：这组在算什么（非分叉写为什么不算同一规则）")
    if doc.get("extra_reads", 0) not in (0, None):
        bad("extra_reads 必须为 0：只凭材料包判断")

    if verdict == "fork":
        title = doc.get("title")
        if not isinstance(title, str) or not title.strip():
            bad("fork 必填 title")
        elif len(title) > MAX_TITLE:
            bad("title 超过 %d 字" % MAX_TITLE)
        if not isinstance(doc.get("impact"), str) or not doc.get("impact").strip():
            bad("fork 必填 impact（一句话：什么情况会不同、可能什么后果）")
        if doc.get("severity") not in SEVERITIES:
            bad("fork 必填 severity（%s）" % "/".join(SEVERITIES))
        if consistent == "no":
            points = doc.get("diff_points")
            if not isinstance(points, list) or not points:
                bad("consistent=no 必须给 diff_points（同一个输入下两边各算出什么）")
            else:
                for i, p in enumerate(points):
                    if not isinstance(p, dict) or "when" not in p:
                        bad("diff_points[%d] 缺 when" % i)
                        continue
                    for side in ("a", "b"):
                        sd = p.get(side)
                        if not isinstance(sd, dict) or "ref" not in sd or "result" not in sd:
                            bad("diff_points[%d].%s 需要 ref 与 result" % (i, side))
            if not isinstance(doc.get("divergence"), str) or not doc.get("divergence").strip():
                bad("consistent=no 必须给 divergence（哪两处、什么输入下不同）")

    evidence = doc.get("evidence")
    if not isinstance(evidence, list) or len(evidence) < MIN_EVIDENCE:
        bad("evidence 至少 %d 项" % MIN_EVIDENCE)
    else:
        windows = _member_windows(members, context)
        for i, ev in enumerate(evidence):
            if not isinstance(ev, str) or not ev.strip():
                bad("evidence[%d] 必须是非空字符串" % i)
                continue
            try:
                _check_refs(ev, windows)
            except Invalid as exc:
                bad("evidence[%d] %s" % (i, exc))
        for field in ("divergence", "fact", "impact"):
            if isinstance(doc.get(field), str):
                try:
                    _check_refs(doc[field], windows)
                except Invalid as exc:
                    bad("%s %s" % (field, exc))
    if problems:
        raise Invalid("；".join(problems))
    return doc


def state_of(ai=None, human=None):
    """判断 -> 状态。人工结论优先，其次 AI；都没有是「未判断」。"""
    ai = ai or {}
    human = human or {}

    if human.get("verdict"):
        # 人一旦给了 verdict，一致性也只听人的（没写就是未知，不回退到 AI）
        verdict = human.get("verdict")
        consistent = human.get("consistent") or "unknown"
    else:
        verdict = ai.get("verdict")
        consistent = human.get("consistent") or ai.get("consistent") or "unknown"
    if verdict == "fork":
        if consistent == "no":
            return "要处理"
        if consistent == "yes":
            return "一致"
        return "待复核"
    if verdict in ("shared-shape", "unrelated"):
        return "非分叉"
    return "未判断"


def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def write_json(path, doc, indent=1):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=indent)
        fh.write("\n")


def load_jsonl(path):
    out = []
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out


def write_jsonl(path, rows):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
