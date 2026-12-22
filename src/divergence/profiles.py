"""语言档案（profile）：核心里唯一允许出现「某种语言语法知识」的地方。

SCIP 的符号描述符语法（`/` 命名空间、`#` 类型成员、`.` term、`().` 方法）是 SCIP 规范
的一部分，跨语言统一，所以 `samename` / `fieldset` 直接用，不算语言特判。

真正随语言变的是：
1. **类型声明的识别**（`typedecl` 要用：某一行源码是不是 interface/class/enum/type）；
2. **成员签名的结束位置**（从定义行扫到函数体 `{` / 箭头 `=>` / 声明 `;` 之前）。

这两件事由档案提供。内置 `ts`（TS/JS）与 `py`（Python）。换语言、没有对应档案时：
- 可关掉类型定义一节：`bundle.types: false`；
- 或在这里加一个档案并配置 `index.profile`，核心代码一行不改。
"""
import re


class ProfileError(Exception):
    """未知的语言档案。"""


class Profile(object):
    name = ""

    def type_decl(self, text):
        """源码行 -> (kind, name)；不是类型声明返回 (None, None)。

        kind 只用 `"type"` 表示 type alias（签名范围取整个定义），其它（interface/enum/class）
        返回各自名字即可。
        """
        return None, None

    def scan_signature(self, lines, start, end):
        """签名扫描 -> (行, 列) 结束位置（0 基，不含）。"""
        raise NotImplementedError


class TsProfile(Profile):
    """TS / JS：`interface|type|enum|class Name`，签名止于 `{` / `=>` / `;`。"""
    name = "ts"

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


PROFILES = {
    TsProfile.name: TsProfile(),
    PyProfile.name: PyProfile(),
}


def names():
    return sorted(PROFILES)


def get(name):
    key = (name or "ts").strip()
    if key not in PROFILES:
        raise ProfileError("未知的语言档案 %r；可用：%s（或 bundle.types=false 关掉类型定义节）"
                           % (key, ", ".join(names())))
    return PROFILES[key]
