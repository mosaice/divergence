"""语言档案（profile）：核心里唯一允许出现「某种语言语法知识」的地方。

SCIP 的符号描述符语法（`/` 命名空间、`#` 类型成员、`.` term、`().` 方法）是 SCIP 规范
的一部分，跨语言统一，所以 `samename` / `fieldset` 直接用，不算语言特判。

真正随语言变的是：
1. **类型声明的识别**（`typedecl` 要用：某一行源码是不是 interface/class/enum/type/struct/trait）；
2. **成员签名的结束位置**（从定义行扫到函数体 `{` / 箭头 `=>` / 声明 `;` / `:` 之前）。

这两件事由档案提供。内置 `ts`（TS/JS）、`py`（Python）、`rs`（Rust）与 `auto`（按扩展名自动路由）。
换语言、没有对应档案时：
- 可关掉类型定义一节：`bundle.types: false`；
- 或在这里加一个档案并配置 `index.profile`，核心代码一行不改。
"""
import os
import re


class ProfileError(Exception):
    """未知的语言档案。"""


class Profile(object):
    name = ""
    extensions = ()

    def for_path(self, path):
        """按文件路径选择具体档案（单一语言档案返回自身；auto 按扩展名路由）。"""
        return self

    def type_decl(self, text):
        """源码行 -> (kind, name)；不是类型声明返回 (None, None)。

        kind 只用 `"type"` 表示 type alias（签名范围取整个定义），其它（interface/enum/class/struct/trait）
        返回各自名字即可。
        """
        return None, None

    def scan_signature(self, lines, start, end):
        """签名扫描 -> (行, 列) 结束位置（0 基，不含）。"""
        raise NotImplementedError


class TsProfile(Profile):
    """TS / JS：`interface|type|enum|class Name`，签名止于 `{` / `=>` / `;`。"""
    name = "ts"
    extensions = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")

    _KIND_RE = re.compile(
        r"^\s*(?:export\s+)?(?:declare\s+)?(?:default\s+)?(?:const\s+)?(?:abstract\s+)?"
        r"(interface|type|enum|class)\s+([A-Za-z_$][\w$]*)")

    def type_decl(self, text):
        m = self._KIND_RE.match(text or "")
        if not m:
            return None, None
        return m.group(1), m.group(2)

    def scan_signature(self, lines, start, end):
        last = min(end - 1, len(lines) - 1)
        i = max(0, start)
        depth_p = depth_b = depth_c = 0          # 括号深度跨行延续
        in_block = False
        in_template = False
        regex_prev = set("=(:,[!&|?{};+-*%<>~^")
        while i <= last:
            line = lines[i]
            j = 0
            while j < len(line):
                if in_block:
                    k = line.find("*/", j)
                    if k < 0:
                        break
                    in_block = False
                    j = k + 2
                    continue
                if in_template:
                    if line[j] == "\\":
                        j += 2
                        continue
                    if line[j] == "`":
                        in_template = False
                    j += 1
                    continue
                ch = line[j]
                if ch == "`":
                    in_template = True
                    j += 1
                    continue
                if ch in "'\"":
                    quote = ch
                    j += 1
                    while j < len(line):
                        if line[j] == "\\":
                            j += 2
                            continue
                        if line[j] == quote:
                            j += 1
                            break
                        j += 1
                    continue
                if ch == "/" and j + 1 < len(line) and line[j + 1] == "/":
                    break
                if ch == "/" and j + 1 < len(line) and line[j + 1] == "*":
                    k = line.find("*/", j + 2)
                    if k < 0:
                        in_block = True
                        break
                    j = k + 2
                    continue
                if ch == "/":
                    k = j - 1
                    while k >= 0 and line[k] in " \t":
                        k -= 1
                    if k < 0 or line[k] in regex_prev:
                        j += 1
                        in_class = False
                        while j < len(line):
                            c = line[j]
                            if c == "\\":
                                j += 2
                                continue
                            if c == "[":
                                in_class = True
                            elif c == "]":
                                in_class = False
                            elif c == "/" and not in_class:
                                j += 1
                                break
                            j += 1
                        continue
                if ch == "(":
                    depth_p += 1
                elif ch == ")":
                    depth_p = max(0, depth_p - 1)
                elif ch == "[":
                    depth_b += 1
                elif ch == "]":
                    depth_b = max(0, depth_b - 1)
                elif ch == "{":
                    if depth_p == 0 and depth_b == 0 and depth_c == 0:
                        return i, j                     # 函数体开始
                    depth_c += 1
                elif ch == "}":
                    depth_c = max(0, depth_c - 1)
                elif ch == "=" and j + 1 < len(line) and line[j + 1] == ">" \
                        and depth_p == 0 and depth_b == 0 and depth_c == 0:
                    return i, j                         # 箭头函数体开始
                elif ch == ";" and depth_p == 0 and depth_b == 0 and depth_c == 0:
                    return i, j                         # 声明结束
                j += 1
            i += 1
        return last, len(lines[last])


class PyProfile(Profile):
    """Python：`class Name` 是类型声明；成员签名止于行尾深度 0 的 `:`。"""
    name = "py"
    extensions = (".py", ".pyi")
    _CLASS_RE = re.compile(r"^\s*class\s+([A-Za-z_]\w*)")

    def type_decl(self, text):
        m = self._CLASS_RE.match(text or "")
        if not m:
            return None, None
        return "class", m.group(1)

    def scan_signature(self, lines, start, end):
        last = min(end - 1, len(lines) - 1)
        i = max(0, start)
        depth_p = depth_b = depth_c = 0          # 括号深度跨行延续
        in_triple = None
        while i <= last:
            line = lines[i]
            j = 0
            while j < len(line):
                if in_triple is not None:
                    if line[j] == "\\":
                        j += 2
                        continue
                    if line.startswith(in_triple, j):
                        in_triple = None
                        j += 3
                        continue
                    j += 1
                    continue
                ch = line[j]
                if ch in "'\"" and line.startswith(ch * 3, j):
                    in_triple = ch * 3
                    j += 3
                    continue
                if ch in "'\"":
                    quote = ch
                    j += 1
                    while j < len(line):
                        if line[j] == "\\":
                            j += 2
                            continue
                        if line[j] == quote:
                            j += 1
                            break
                        j += 1
                    continue
                if ch == "#":
                    break
                if ch == "(":
                    depth_p += 1
                elif ch == ")":
                    depth_p = max(0, depth_p - 1)
                elif ch == "[":
                    depth_b += 1
                elif ch == "]":
                    depth_b = max(0, depth_b - 1)
                elif ch == "{":
                    depth_c += 1
                elif ch == "}":
                    depth_c = max(0, depth_c - 1)
                elif ch == ":" and depth_p == 0 and depth_b == 0 and depth_c == 0:
                    return i, j
                j += 1
            i += 1
        return last, len(lines[last])


def _rs_raw_start(line, j):
    """从 line[j] 识别 Rust 原始字符串起点 r" / r#" / br" / br#"，返回 (结束索引, # 个数) 或 None。"""
    n = len(line)
    k = j
    if line[k] == "b" and k + 1 < n and line[k + 1] == "r":
        k += 2
    elif line[k] == "r":
        k += 1
    else:
        return None
    if j > 0 and (line[j - 1].isalnum() or line[j - 1] == "_"):
        return None
    hashes = 0
    while k < n and line[k] == "#":
        hashes += 1
        k += 1
    if k < n and line[k] == '"':
        return k + 1, hashes
    return None


def _rs_char_end(line, j):
    """若 line[j] 是 Rust 字符字面量（如 'a' / '\\n' / '\\u{...}'），返回收尾引号后位置；生命周期返回 None。"""
    n = len(line)
    if j >= n or line[j] != "'":
        return None
    if j + 1 < n and line[j + 1] == "\\":
        k = j + 2
        while k < n and k <= j + 12:
            if line[k] == "'":
                return k + 1
            k += 1
        return None
    if j + 2 < n and line[j + 2] == "'":
        return j + 3
    return None


class RustProfile(Profile):
    """Rust：`struct|enum|trait|union|type`，签名止于深度 0 的 `{` 或 `;`。

    处理 Rust 特有语法：生命周期 `'a`、字符字面量 `'{'`、原始字符串 `r#"..."#`、
    嵌套块注释 `/* /* */ */`、`pub(crate)` / `unsafe` / `r#ident`。
    """
    name = "rs"
    extensions = (".rs",)
    _TYPE_RE = re.compile(
        r"^\s*(?:pub(?:\s*\([^)]*\))?\s+)?"
        r"(?:(?:unsafe|auto)\s+)*"
        r"(struct|enum|trait|union|type)\s+(?:r#)?([A-Za-z_]\w*)"
    )

    def type_decl(self, text):
        m = self._TYPE_RE.match(text or "")
        if not m:
            return None, None
        return m.group(1), m.group(2)

    def scan_signature(self, lines, start, end):
        last = min(end - 1, len(lines) - 1)
        i = max(0, start)
        depth_p = depth_b = depth_c = 0
        block_depth = 0
        in_raw = None          # 原始字符串所需的收尾 `#` 个数
        while i <= last:
            line = lines[i]
            n = len(line)
            j = 0
            while j < n:
                if block_depth > 0:
                    if j + 1 < n and line[j] == "/" and line[j + 1] == "*":
                        block_depth += 1
                        j += 2
                        continue
                    if j + 1 < n and line[j] == "*" and line[j + 1] == "/":
                        block_depth -= 1
                        j += 2
                        continue
                    j += 1
                    continue
                if in_raw is not None:
                    closer = '"' + ("#" * in_raw)
                    k = line.find(closer, j)
                    if k < 0:
                        break
                    in_raw = None
                    j = k + len(closer)
                    continue
                ch = line[j]
                if ch == "/" and j + 1 < n and line[j + 1] == "/":
                    break
                if ch == "/" and j + 1 < n and line[j + 1] == "*":
                    block_depth = 1
                    j += 2
                    continue
                raw = _rs_raw_start(line, j)
                if raw is not None:
                    j, in_raw = raw
                    closer = '"' + ("#" * in_raw)
                    k = line.find(closer, j)
                    if k >= 0:
                        in_raw = None
                        j = k + len(closer)
                        continue
                    break
                if ch == '"':
                    j += 1
                    while j < n:
                        if line[j] == "\\":
                            j += 2
                            continue
                        if line[j] == '"':
                            j += 1
                            break
                        j += 1
                    continue
                if ch == "'":
                    ce = _rs_char_end(line, j)
                    j = ce if ce is not None else (j + 1)
                    continue
                if ch == "(":
                    depth_p += 1
                elif ch == ")":
                    depth_p = max(0, depth_p - 1)
                elif ch == "[":
                    depth_b += 1
                elif ch == "]":
                    depth_b = max(0, depth_b - 1)
                elif ch == "{":
                    if depth_p == 0 and depth_b == 0 and depth_c == 0:
                        return i, j
                    depth_c += 1
                elif ch == "}":
                    depth_c = max(0, depth_c - 1)
                elif ch == ";" and depth_p == 0 and depth_b == 0 and depth_c == 0:
                    return i, j
                j += 1
            i += 1
        return last, len(lines[last])


class _NullProfile(Profile):
    name = ""

    def scan_signature(self, lines, start, end):
        last = min(end - 1, len(lines) - 1)
        return max(0, last), len(lines[last]) if lines and last >= 0 else 0


class AutoProfile(Profile):
    """按文件扩展名自动路由到具体语言档案（支持多语言混合仓库）。"""
    name = "auto"

    def __init__(self, concrete):
        self._by_ext = {}
        for prof in concrete:
            for ext in prof.extensions:
                self._by_ext[ext.lower()] = prof
        self._null = _NullProfile()

    def for_path(self, path):
        ext = os.path.splitext(str(path or ""))[1].lower()
        return self._by_ext.get(ext, self._null)

    def scan_signature(self, lines, start, end):
        return self._null.scan_signature(lines, start, end)


_CONCRETE_PROFILES = (TsProfile(), PyProfile(), RustProfile())

PROFILES = {p.name: p for p in (*_CONCRETE_PROFILES, AutoProfile(_CONCRETE_PROFILES))}


def names():
    return sorted(PROFILES)


def get(name):
    key = (name or "auto").strip()
    if key not in PROFILES:
        raise ProfileError("未知的语言档案 %r；可用：%s（或 bundle.types=false 关掉类型定义节）"
                           % (key, ", ".join(names())))
    return PROFILES[key]
