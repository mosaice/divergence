"""候选与成员的数据口径。

成员串是整条流水线的通用地址：

    <仓库内相对路径>:<起始行>-<结束行>:<名字>

行号 1 基、含首尾。跨层判重、材料包标题、证据行号校验、快照配对都用它。
"""
import hashlib


def parse_member(member):
    """成员串 -> (路径, 起始行, 结束行, 名字)。"""
    head, _, name = member.rpartition(":")
    path, _, rng = head.rpartition(":")
    if not path:
        path, rng = head, ""
    start, _, end = rng.partition("-")
    try:
        start_n = int(start)
    except ValueError:
        start_n = 1
    try:
        end_n = int(end) if end else start_n
    except ValueError:
        end_n = start_n
    return path, start_n, max(start_n, end_n), name


def format_member(path, start, end, name):
    """(路径, 起, 止, 名字) -> 成员串。"""
    return "%s:%d-%d:%s" % (path, int(start), int(end), name)


def member_key(member):
    """成员身份：行号不参与（同一文件同一名字算同一成员）。"""
    path, _start, _end, name = parse_member(member)
    return (path, name)


def group_key(members):
    """一组候选的稳定身份：成员「文件:名字」排序后的摘要。

    行号挪动、成员顺序变化都不改变它；成员增删会改变它（对比时另按重叠率配对）。
    """
    keys = sorted("%s:%s" % k for k in {member_key(m) for m in members})
    return hashlib.sha1("\n".join(keys).encode("utf-8")).hexdigest()[:16]


def overlap_ratio(a_keys, b_keys):
    """两组成员的重叠率：|交| / min(|A|, |B|)。"""
    if not a_keys or not b_keys:
        return 0.0
    return len(a_keys & b_keys) / float(min(len(a_keys), len(b_keys)))


def cid_of(index):
    """候选号：c001 起，按排序位置分配。"""
    return "c%03d" % index
