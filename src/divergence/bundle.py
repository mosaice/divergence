"""材料包：每个候选一份 Markdown，是判断方（模型或人）看到的**全部**内容。

约定（docs/protocol/20-bundle.md）：

- 每个成员本体最多 member_lines 行（超出才截断并注明），前后各带 context 行上下文；
- 整份材料包（不含类型定义一节）不超过 max_lines 行，超了按成员顺序丢掉后面的成员；
- 最多列 max_members 个成员，并注明总数；
- 片段行首标源文件行号：``>`` 是成员本体行（标题里 `文件:起-止` 的范围），``|`` 是上下文行；
- 末尾可接「类型定义」一节。

判断方只读材料包，不需要也不允许再读仓库文件。
"""
import hashlib
import os

from . import typedecl
from .model import parse_member

DEFAULTS = {"context": 15, "member_lines": 120, "max_members": 8,
            "max_lines": 900, "types": True, "limit": 0}

_LANG = {"ts": "ts", "tsx": "tsx", "js": "js", "jsx": "jsx", "mjs": "js",
         "cjs": "js", "py": "python", "java": "java", "scala": "scala",
         "rb": "ruby", "go": "go", "rs": "rust", "c": "c", "h": "c",
         "cc": "cpp", "cpp": "cpp", "hpp": "cpp", "cs": "csharp", "php": "php"}


def _lang(path):
    ext = os.path.splitext(path)[1].lstrip(".").lower()
    return _LANG.get(ext, "")


def _read_lines(repo, path):
    try:
        with open(os.path.join(repo, path), encoding="utf-8", errors="replace") as fh:
            return fh.read().splitlines()
    except OSError:
        return None


def body_range(start, end, line_count):
    """成员本体在该文件里的实际行范围（夹到文件行数内）。"""
    n = max(1, line_count)
    lo = max(1, min(start, n))
    hi = max(lo, min(end, n))
    return lo, hi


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


def render(repo, cand, options=None, type_index=None):
    """生成一份材料包文本。"""
    opt = dict(DEFAULTS)
    opt.update(options or {})
    ctx = max(0, int(opt["context"]))
    member_lines = max(1, int(opt["member_lines"]))
    max_lines = max(10, int(opt["max_lines"]))
    max_members = max(1, int(opt["max_members"]))

    members = list(cand["members"])
    head = [
        "# %s 分叉候选" % cand["cid"],
        "",
        "- layers: %s" % ", ".join(cand["layers"]),
        "- score: %.4f" % cand["score"],
        "- size: %d" % len(members),
        "- evidence: %s" % (cand["evidence"] or "(无)"),
        "- 片段行号：> 成员本体（标题 文件:起-止），| 本体前后各 %d 行上下文" % ctx,
        "",
    ]
    shown = members[:max_members]
    blocks = []
    for i, member in enumerate(shown, 1):
        path, start, end, name = parse_member(member)
        block = ["## %d/%d `%s:%d-%d`:%s" % (i, len(members), path, start, end, name)]
        lines = _read_lines(repo, path)
        if lines is None:
            block.extend(["（读不到源码）", ""])
            blocks.append(block)
            continue
        rows = _slice(lines, start, end, ctx, member_lines)
        block.append("```%s" % _lang(path))
        for line_no, is_body, text in rows:
            block.append("%5d%s%s" % (line_no, ">" if is_body else "|", text))
        block.append("```")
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
            note = ["（共 %d 个成员，下面只列前 %d 个）" % (len(members), count), ""]
        out = head + note
        for block in blocks[:count]:
            out.extend(block)
        if count < len(blocks):
            out.append("（整包 %d 行上限，后续 %d 个成员未列出）"
                       % (max_lines, len(blocks) - count))
            out.append("")
        return out

    included = len(blocks)
    while included > 0 and len(assemble(included)) > max_lines:
        included -= 1
    text = assemble(included)
    if len(text) > max_lines:
        text = text[:max_lines - 1] + ["（内容截断）"]
    if type_index is not None and opt.get("types", True):
        parsed = [parse_member(m) for m in members]
        text = text + typedecl.render_section(parsed, type_index)
    return "\n".join(text).rstrip("\n") + "\n"


def write_bundles(repo, bundles_dir, candidates, options=None, type_index=None, log=None):
    """每个候选写一份 <cid>.md；返回 {cid: sha1}。候选变少时清掉旧文件。"""
    opt = dict(DEFAULTS)
    opt.update(options or {})
    os.makedirs(bundles_dir, exist_ok=True)
    limit = int(opt.get("limit") or 0)
    selected = candidates[:limit] if limit > 0 else list(candidates)
    keep = {c["cid"] + ".md" for c in selected}
    for name in os.listdir(bundles_dir):
        if name.endswith(".md") and name not in keep:
            os.remove(os.path.join(bundles_dir, name))
    hashes = {}
    for cand in selected:
        text = render(repo, cand, opt, type_index=type_index)
        with open(os.path.join(bundles_dir, cand["cid"] + ".md"), "w", encoding="utf-8") as fh:
            fh.write(text)
        hashes[cand["cid"]] = hashlib.sha1(text.encode("utf-8")).hexdigest()
    if log:
        log.info("[bundles] 写了 %d 份材料包" % len(hashes))
    return hashes
