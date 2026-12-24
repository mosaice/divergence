"""SCIP 符号描述符语法的唯一实现（内核，纯函数）。

SCIP 描述的符号形如：

    scip-typescript npm pkg 0.1.0 src/`src/rules.ts`/rowHeightPx().

描述符在最后一个空格之后；实从这里统一取**短描述符**（去掉文件路径前缀）：
`rowHeightPx().`、`Row#heightTwips.`、`Row#`、`rowHeightPx().`。

约定（SCIP 规范，跨语言一致）：
- `/` 命名空间、`#` 类型成员、`.` term/字段、`().` 函数/方法、`:` meta 描述符。
"""
import re

_SPLIT = re.compile(r"[#.:/]|\(\)\.?")
_MEMBER_CHARS = "#.:/()"


def desc_of(sym):
    """SCIP 符号 -> 短描述符（去掉包/文件路径前缀）；local 或空返回 ""。"""
    if not sym or sym.startswith("local "):
        return ""
    if "`/" in sym:
        return sym.split("`/", 1)[-1]
    parts = sym.split(" ", 4)
    if len(parts) == 5:
        return parts[4]
    return sym.rsplit(" ", 1)[-1]


def split_sym(sym):
    """类 SCIP 符号 -> 短描述符；格式异常（不是 5 段式/local）返回 None。"""
    if not sym or sym.startswith("local "):
        return None
    if "`/" not in sym and len(sym.split(" ", 4)) != 5:
        return None
    desc = desc_of(sym)
    return desc or None


def is_unit_desc(desc):
    """定义单元：函数/方法（`().`）或顶层 term（`.`，含箭头函数常量）。

    类型成员字段（`Type#field.`）不算单元——它们只是被读的特征；
    早期把它们算进单元会污染单元计数/df 阈值，也会让 bench 克隆出没有意义的“函数”。
    """
    if desc.endswith("()."):
        return True
    if not desc.endswith(".") or desc.endswith(")."):
        return False
    return "#" not in desc


def is_feature_desc(desc):
    """特征：字段/属性、枚举成员、模块级常量（以 `.` 结尾且不含 `:`）。"""
    return desc.endswith(".") and not desc.endswith(").") and ":" not in desc


def short_name(desc):
    """短描述符 -> 名字（去掉路径与 '#' 前缀、尾部 '.' / '()'）。"""
    body = desc[:-1] if desc.endswith(".") else desc
    if body.endswith("()"):
        body = body[:-2]
    tok = body.rsplit("/", 1)[-1]
    tok = tok.rsplit("#", 1)[-1]
    return tok.strip("`") or body


def range_lines(rng):
    """SCIP range -> (起始行, 结束行)，0 基。"""
    if not rng:
        return 0, 0
    if len(rng) >= 4:
        return int(rng[0]), int(rng[2])
    return int(rng[0]), int(rng[0])


def top_name(sym):
    """顶层定义的短名；不是顶层定义（含成员层级/匿名/模块）返回 None。

    允许无反引号的模块命名空间前缀（如 Rust `mod_a/my_fn().` -> `my_fn`），
    但拒绝类型成员（`Row#member.` / `Row#method().`）。
    """
    if not sym or sym.startswith("local "):
        return None
    desc = desc_of(sym)
    # 以 '/' 结尾是模块符号，以 ':' 结尾是 SCIP meta 描述符（匿名成员），都不是定义
    if not desc or desc.endswith("/") or desc.endswith(":"):
        return None
    leaf = desc.rsplit("/", 1)[-1] if "/" in desc else desc
    parts = [x for x in _SPLIT.split(leaf) if x]
    if len(parts) != 1:
        return None
    name = parts[0].strip("`")
    return name or None


def type_name(sym):
    """「模块/文件下第一层的类型定义」的短名（描述符以 `#` 结尾）；否则 None。"""
    if not sym or sym.startswith("local "):
        return None
    desc = desc_of(sym)
    if not desc.endswith("#"):
        return None
    leaf = desc.rsplit("/", 1)[-1] if "/" in desc else desc
    inner = leaf[:-1]
    if not inner or inner.endswith("/"):
        return None
    if any(ch in inner for ch in _MEMBER_CHARS) or any(ch.isspace() for ch in inner):
        return None
    return inner.strip("`") or None


def field_owners(sym):
    """字段/属性符号 -> 可能声明它的类型符号（由内到外）。"""
    if not sym or sym.startswith("local "):
        return []
    desc = desc_of(sym)
    if not desc.endswith(".") or desc.endswith(").") or "#" not in desc:
        return []
    prefix = sym[:len(sym) - len(desc)]
    body = desc[:-1]
    owners = []
    while "#" in body:
        body = body.rsplit("#", 1)[0]
        owners.append(prefix + body + "#")
    return owners


def method_owners(sym):
    """方法符号 -> 可能声明它的类型符号（由内到外，保留完整包/路径前缀避免同名碰撞）。"""
    if not sym or sym.startswith("local "):
        return []
    desc = desc_of(sym)
    if not desc.endswith("().") or "#" not in desc:
        return []
    prefix = sym[:len(sym) - len(desc)]
    body = desc[:-3]
    owners = []
    while "#" in body:
        body = body.rsplit("#", 1)[0]
        owners.append(prefix + body + "#")
    return owners
