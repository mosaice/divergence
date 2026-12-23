"""材料包：每个候选（按稳定 key 命名）一份 Markdown，是判断方看到的**全部**内容。

参数默认值在 `PARAMS`（唯一来源）；渲染时传入 `params.resolve` 后的完整参数。
文件名 `<key>.md`，内容不依赖 cid（cid 只是展示位置号），所以换算法/换顺序重排 cid
不会让已有的判断无谓失效——材料没变，`bundle_sha` 就不变。

成员超上限时**列出被省略成员的 `文件:行:名字`**，不让 judge 在不知情下判断
（`VERSIONS["bundle"] == 3`；默认 `max_members=16`）。
"""
import hashlib
import os
import re

from . import typedecl
from .files import read_lines
from .jsonio import atomic_write_text
from .langs import fence_lang
from .model import parse_member
from .params import Spec

PARAMS = {
    "context": Spec(int, 15, min=0, doc="成员本体前后各带几行上下文"),
    "member_lines": Spec(int, 120, min=1, doc="每个成员本体最多显示几行"),
    "max_members": Spec(int, 16, min=1, doc="最多列几个成员（超出时列出被省略者）"),
    "max_lines": Spec(int, 900, min=10, doc="整包上限（不含类型定义一节）"),
    "types": Spec(bool, True, doc="末尾是否带类型定义一节"),
    "limit": Spec(int, 0, min=0, doc="只给前 N 个候选写材料包（0=全部）"),
}


def body_range(start, end, line_count):
    """成员本体在该文件里的实际行范围（夹到文件行数内）。"""
    n = max(1, line_count)
    lo = max(1, min(start, n))
    return lo, max(lo, min(end, n))


def window(start, end, context, line_count):
    """成员「本体 ± context」的显示范围，夹到文件行数内。"""
    lo, hi = body_range(start, end, line_count)
    ctx = max(0, int(context))
    return max(1, lo - ctx), min(max(1, line_count), hi + ctx)


def _slice(lines, start, end, ctx, per):
    """挑要显示的行 -> [(行号, 是否本体, 文本)]；per 是本成员最多显示的本体行数。"""
    n = len(lines)
    if n == 0:
        return []
    body_lo, body_hi = body_range(start, end, n)
    shown_hi = min(body_hi, body_lo + max(1, int(per)) - 1)
    ctx = max(0, int(ctx))
    lo = max(1, body_lo - ctx)
    hi = min(n, shown_hi + ctx)
    return [(i, body_lo <= i <= shown_hi, lines[i - 1]) for i in range(lo, hi + 1)]


def render(repo, cand, params, type_index=None):
    """生成一份材料包文本。`params` 必须是完整解析后的参数（无默认值回退）。"""
    ctx = params["context"]
    member_lines = params["member_lines"]
    max_lines = params["max_lines"]
    max_members = params["max_members"]
    members = list(cand["members"])
    sources = cand.get("sources") or []
    layer_labels = ", ".join("%s@%d" % (s["name"], s["version"]) for s in sources) \
        if sources else ", ".join(cand.get("layers") or [])
    extra = cand.get("extra") or {}
    sig_parts = []
    if extra.get("numeric_diff"):
        nums = extra.get("diff_numbers") or []
        sig_parts.append("numeric_diff(%s)" % ", ".join(str(x) for x in nums[:4])
                         if nums else "numeric_diff")
    if extra.get("ast_skel_sim") is not None:
        sig_parts.append("ast_skel=%.2f" % float(extra["ast_skel_sim"]))
    if extra.get("same_base_impl"):
        sig_parts.append("same_base_impl(可能为多态并行)")
    if extra.get("producer_consumer"):
        sig_parts.append("producer_consumer(可能为写方→读方)")
    head = [
        "# 分叉候选 %s" % cand["key"],
        "",
        "- key: %s" % cand["key"],
        "- layers: %s" % layer_labels,
        "- score: %.4f" % cand["score"],
        "- size: %d" % len(members),
        "- evidence: %s" % (cand["evidence"] or "(无)"),
    ]
    if sig_parts:
        head.append("- signals: %s" % " · ".join(sig_parts))
    head.extend([
        "- 片段行号：> 成员本体（标题 文件:起-止），| 本体前后各 %d 行上下文" % ctx,
        "",
    ])
    shown = members[:max_members]
    blocks = []
    for i, member in enumerate(shown, 1):
        path, start, end, name = parse_member(member)
        block = ["## %d/%d `%s:%d-%d`:%s" % (i, len(members), path, start, end, name)]
        lines = read_lines(repo, path)
        if lines is None:
            block.extend(["（读不到源码）", ""])
            blocks.append(block)
            continue
        rows = _slice(lines, start, end, ctx, member_lines)
        snippet = ["%5d%s%s" % (line_no, ">" if is_body else "|", text)
                   for line_no, is_body, text in rows]
        longest = max((len(m.group(0)) for line in snippet
                       for m in re.finditer(r"`+", line)), default=0)
        fence = "`" * max(3, longest + 1)
        block.append("%s%s" % (fence, fence_lang(path)))
        block.extend(snippet)
        block.append(fence)
        body_lo, body_hi = body_range(start, end, len(lines))
        want_lo, want_hi = window(start, end, ctx, len(lines))
        shown_hi = min(body_hi, body_lo + member_lines - 1)
        if not rows or rows[0][0] > want_lo or rows[-1][0] < min(want_hi, shown_hi + ctx) \
                or body_hi > shown_hi:
            block.append("…（片段截断，本体原行 %d-%d，名字 %s）" % (body_lo, body_hi, name))
        block.append("")
        blocks.append(block)

    def assemble(count):
        note = []
        if len(members) > count:
            omitted = members[count:]
            shown_omitted = "、".join(omitted[:30]) + ("…" if len(omitted) > 30 else "")
            note = ["（共 %d 个成员，下面只列前 %d 个；未列出：%s）"
                    % (len(members), count, shown_omitted), ""]
        out = head + note
        for block in blocks[:count]:
            out.extend(block)
        if count < len(blocks):
            rest = members[count:]
            out.append("（整包 %d 行上限，后续 %d 个成员未列出：%s）"
                       % (max_lines, len(blocks) - count,
                          "、".join(rest[:30]) + ("…" if len(rest) > 30 else "")))
            out.append("")
        return out

    included = len(blocks)
    while included > 0 and len(assemble(included)) > max_lines:
        included -= 1
    text = assemble(included)
    if len(text) > max_lines:
        text = text[:max_lines - 1] + ["（内容截断）"]
    if type_index is not None and params["types"]:
        parsed = [parse_member(m) for m in members]
        text = text + typedecl.render_section(parsed, type_index)
    return "\n".join(text).rstrip("\n") + "\n"


def write_bundles(repo, bundles_dir, candidates, params, type_index=None, log=None):
    """每个候选写 <key>.md；返回 {key: sha1}。候选变少时清掉旧文件。"""
    os.makedirs(bundles_dir, exist_ok=True)
    limit = int(params["limit"])
    selected = candidates[:limit] if limit > 0 else list(candidates)
    keep = {c["key"] + ".md" for c in selected}
    for name in os.listdir(bundles_dir):
        if name.endswith(".md") and name not in keep:
            os.remove(os.path.join(bundles_dir, name))
    hashes = {}
    for cand in selected:
        text = render(repo, cand, params, type_index=type_index)
        atomic_write_text(os.path.join(bundles_dir, cand["key"] + ".md"), text)
        hashes[cand["key"]] = hashlib.sha1(text.encode("utf-8")).hexdigest()
    if log:
        log.info("[bundles] 写了 %d 份材料包" % len(hashes))
    return hashes
