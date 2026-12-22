"""算法结果的格式契约：所有算法（任何版本）的输出都必须过这里。

这是「不同算法/不同版本产出同等格式结果」的可执行定义。

- 层算法输出 `{"groups": [Group...], "diagnostics": {...}, "artifacts": {文件名: 文本}}`
  `Group = {"members": [成员串, ...], "score": 0..1, "evidence": str, "extra"?: dict}`
- merge 算法输出 `{"candidates": [Candidate...], "diagnostics": {...}}`

改这里的规则 = 改协议：同步 `protocol.VERSIONS` 与 docs/protocol/*.md。
"""
import math
import re

from ..model import member_key, parse_member
from ..protocol import GROUP_MIN_MEMBERS

CANDIDATE_KEYS = {"cid", "key", "layers", "sources", "score", "size",
                  "evidence", "members", "extra"}
SOURCE_KEYS = {"kind", "name", "version", "score", "evidence", "extra"}
GROUP_KEYS = {"members", "score", "evidence", "extra"}
_MEMBER_RE = re.compile(r"^(.+):(\d+)(?:-(\d+))?:(.+)$")


class ContractError(Exception):
    """算法输出不符合契约。"""


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def normalize_group(group, where="group"):
    """校验并规范化一个组：成员去重排序、分数夹到 0~1、字段白名单。"""
    if not isinstance(group, dict):
        raise ContractError("%s 必须是对象" % where)
    unknown = sorted(set(group) - GROUP_KEYS)
    if unknown:
        raise ContractError("%s 有未知字段：%s" % (where, ", ".join(unknown)))
    raw = group.get("members")
    if not isinstance(raw, (list, tuple)):
        raise ContractError("%s.members 必须是数组" % where)
    members = []
    seen = set()
    for m in raw:
        if not isinstance(m, str) or ":" not in m or not _MEMBER_RE.match(m):
            raise ContractError("%s.members 里有非法成员串：%r" % (where, m))
        path, start, end, name = parse_member(m)
        if not path or not name or start < 1 or end < start:
            raise ContractError("%s.members 成员格式应为 文件:起-止:名字，收到 %r" % (where, m))
        if m not in seen:
            seen.add(m)
            members.append(m)
    members.sort()
    if len(members) < GROUP_MIN_MEMBERS:
        raise ContractError("%s 成员数 %d < %d" % (where, len(members), GROUP_MIN_MEMBERS))
    score = group.get("score", 0.0)
    if not _is_number(score):
        raise ContractError("%s.score 必须是 number" % where)
    score = round(max(0.0, min(1.0, float(score))), 4)
    evidence = group.get("evidence") or ""
    if not isinstance(evidence, str):
        raise ContractError("%s.evidence 必须是字符串" % where)
    out = {"members": members, "score": score, "evidence": evidence.strip()}
    extra = group.get("extra")
    if extra is not None:
        if not isinstance(extra, dict):
            raise ContractError("%s.extra 必须是对象" % where)
        out["extra"] = extra
    return out


def normalize_groups(groups, where="layer"):
    if groups is None:
        return []
    if not isinstance(groups, (list, tuple)):
        raise ContractError("%s 的 groups 必须是数组" % where)
    return [normalize_group(g, "%s[%d]" % (where, i)) for i, g in enumerate(groups)]


def validate_source(src, where="source"):
    if not isinstance(src, dict):
        raise ContractError("%s 必须是对象" % where)
    missing = {"kind", "name", "version", "score", "evidence"} - set(src)
    if missing:
        raise ContractError("%s 缺字段：%s" % (where, ", ".join(sorted(missing))))
    unknown = set(src) - SOURCE_KEYS
    if unknown:
        raise ContractError("%s 有未知字段：%s" % (where, ", ".join(sorted(unknown))))
    if not isinstance(src["kind"], str) or not src["kind"]:
        raise ContractError("%s.kind 必须是非空字符串" % where)
    if not isinstance(src["name"], str) or not src["name"]:
        raise ContractError("%s.name 必须是非空字符串" % where)
    if isinstance(src["version"], bool) or not isinstance(src["version"], int) or src["version"] < 1:
        raise ContractError("%s.version 必须是正整数" % where)
    if not _is_number(src["score"]):
        raise ContractError("%s.score 必须是 number" % where)
    if not isinstance(src["evidence"], str):
        raise ContractError("%s.evidence 必须是字符串" % where)
    return src


def validate_candidate(cand, where="candidate"):
    """校验一个候选（candidates.jsonl 的一行）。"""
    if not isinstance(cand, dict):
        raise ContractError("%s 必须是对象" % where)
    missing = {"cid", "key", "layers", "sources", "score", "size",
               "evidence", "members"} - set(cand)
    if missing:
        raise ContractError("%s 缺字段：%s" % (where, ", ".join(sorted(missing))))
    unknown = set(cand) - CANDIDATE_KEYS
    if unknown:
        raise ContractError("%s 有未知字段：%s" % (where, ", ".join(sorted(unknown))))
    if not isinstance(cand["cid"], str) or not cand["cid"]:
        raise ContractError("%s.cid 必须是非空字符串" % where)
    if not isinstance(cand["key"], str) or len(cand["key"]) != 16:
        raise ContractError("%s.key 必须是 16 位稳定身份" % where)
    sources = cand["sources"]
    if not isinstance(sources, list) or not sources:
        raise ContractError("%s.sources 必须是非空数组" % where)
    for i, src in enumerate(sources):
        validate_source(src, "%s.sources[%d]" % (where, i))
    layers = cand["layers"]
    if not isinstance(layers, list):
        raise ContractError("%s.layers 必须是数组" % where)
    uniq = []
    for s in sources:
        if s["name"] not in uniq:
            uniq.append(s["name"])
    if layers != uniq:
        raise ContractError("%s.layers 应等于 sources 里去重后的 name 顺序 %r" % (where, uniq))
    members = cand["members"]
    if not isinstance(members, list) or len(members) < GROUP_MIN_MEMBERS:
        raise ContractError("%s.members 至少 %d 个" % (where, GROUP_MIN_MEMBERS))
    if len({member_key(m) for m in members}) < GROUP_MIN_MEMBERS:
        raise ContractError("%s.members 去重后至少 %d 个不同成员" % (where, GROUP_MIN_MEMBERS))
    if cand["size"] != len(members):
        raise ContractError("%s.size 与 members 数不一致" % where)
    if not _is_number(cand["score"]):
        raise ContractError("%s.score 必须是 number" % where)
    if not isinstance(cand["evidence"], str):
        raise ContractError("%s.evidence 必须是字符串" % where)
    if "extra" in cand and not isinstance(cand["extra"], dict):
        raise ContractError("%s.extra 必须是对象" % where)
    return cand


def validate_candidates(cands, where="candidates"):
    if not isinstance(cands, list):
        raise ContractError("%s 必须是数组" % where)
    keys = set()
    for i, c in enumerate(cands, 1):
        validate_candidate(c, "%s[%d]" % (where, i))
        if c["cid"] != "c%03d" % i:
            raise ContractError("%s[%d] cid 应为 c%03d（位置编号）" % (where, i, i))
        if c["key"] in keys:
            raise ContractError("%s[%d] key 重复：%s" % (where, i, c["key"]))
        keys.add(c["key"])
    return cands
