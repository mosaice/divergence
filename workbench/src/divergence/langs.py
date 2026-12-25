"""跨语言规范数据与纯词法内核（L0，零内部依赖）。

声明式规则统一存放在 `spec/languages.json` 与 `spec/ast_ir.json`，供 Python（此处）
与未来 Rust 实现共享同一份配置；有状态的小型词法辅助函数（Rust 原始字符串、字符/
生命周期、数值后缀剥离与进制解析）收拢于此，避免 `profiles` / `fieldset` / `ast_engine`
各写一份。
"""
import json
import math
import os
import re
from decimal import Decimal, InvalidOperation


def _load_spec(filename):
    path = os.path.normpath(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "spec", filename))
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


_LANG_SPEC = _load_spec("languages.json")
_AST_IR_SPEC = _load_spec("ast_ir.json")

FENCE_LANG = {str(k): str(v) for k, v in _LANG_SPEC["fence_lang"].items()}
LANGUAGE_SPECS = {
    str(lang_id): {
        "extensions": tuple(str(e) for e in info["extensions"]),
        "ast_ext_lang": {str(k): str(v) for k, v in info["ast_ext_lang"].items()},
        "hash_comments": bool(info["hash_comments"]),
        "rust_lex": bool(info["rust_lex"]),
        "regex_literals": bool(info["regex_literals"]),
        "num_suffixes": tuple(str(s) for s in info["num_suffixes"]),
    }
    for lang_id, info in _LANG_SPEC["languages"].items()
}

AST_EXT_LANG = {}
_EXT_FLAGS = {}
for _info in LANGUAGE_SPECS.values():
    AST_EXT_LANG.update(_info["ast_ext_lang"])
    for _ext in _info["extensions"]:
        _EXT_FLAGS[_ext] = (_info["hash_comments"], _info["rust_lex"])

COMMON_LITERALS = frozenset(str(v) for v in _LANG_SPEC["common_literals"])
COMMON_IMPL_BASES = frozenset(str(v) for v in _LANG_SPEC["common_impl_bases"])
REGEX_PREV = frozenset(str(_LANG_SPEC["regex_prev"]))
SIGN_KEYWORDS = frozenset(str(v) for v in _LANG_SPEC["sign_keywords"])

RS_NUM_SUFFIXES = tuple(LANGUAGE_SPECS["rs"]["num_suffixes"])
RS_SUFFIX_RE = re.compile(
    r"(?:_?(?:" + "|".join(re.escape(s) for s in RS_NUM_SUFFIXES) + r"))\b"
)

AST_IR = {
    "non_rule_calls": frozenset(str(v) for v in _AST_IR_SPEC["non_rule_calls"]),
    "skip_keys": frozenset(str(v) for v in _AST_IR_SPEC["skip_keys"]),
    "ts_canon": {str(k): str(v) for k, v in _AST_IR_SPEC["ts_canon"].items()},
    "ts_func_nodes": frozenset(str(v) for v in _AST_IR_SPEC["ts_func_nodes"]),
    "ts_branch_nodes": frozenset(str(v) for v in _AST_IR_SPEC["ts_branch_nodes"]),
    "ts_ident_nodes": frozenset(str(v) for v in _AST_IR_SPEC["ts_ident_nodes"]),
    "ts_num_nodes": frozenset(str(v) for v in _AST_IR_SPEC["ts_num_nodes"]),
    "ts_str_nodes": frozenset(str(v) for v in _AST_IR_SPEC["ts_str_nodes"]),
    "ts_js_cmp_ops": frozenset(str(v) for v in _AST_IR_SPEC["ts_js_cmp_ops"]),
    "ts_js_arith_ops": frozenset(str(v) for v in _AST_IR_SPEC["ts_js_arith_ops"]),
}


def fence_lang(path):
    """相对路径 -> 代码块语言标注（不认识返回空串）。"""
    return FENCE_LANG.get(os.path.splitext(path)[1].lstrip(".").lower(), "")


def extensions_for(lang_id):
    """语言标识 -> 扩展名元组（如 `(".py", ".pyi")`）。"""
    return LANGUAGE_SPECS[lang_id]["extensions"]


def lang_flags(path):
    """按文件扩展名返回 `(hash_comments, rust_lex)`。"""
    ext = os.path.splitext(path or "")[1].lower()
    return _EXT_FLAGS.get(ext, (False, False))


def rs_raw_start(line, j):
    """从 `line[j]` 识别 Rust 原始字符串起点 `r"`/`r#"`/`br"`/`br#"`，返回 `(内容起点, # 个数)` 或 `None`。"""
    n = len(line)
    if j >= n:
        return None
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


def rs_char_end(line, j):
    """若 `line[j]` 是 Rust 字符字面量（如 `'a'`/`'\\n'`/`'\\u{...}'`），返回收尾引号后位置；生命周期返回 `None`。"""
    n = len(line)
    if j >= n or line[j] != "'":
        return None
    if j + 1 < n and line[j + 1] == "\\":
        k = j + 3
        while k < n and k <= j + 12:
            if line[k] == "'":
                return k + 1
            if line[k] in " \t\r\n":
                return None
            k += 1
        return None
    if j + 2 < n and line[j + 2] == "'":
        return j + 3
    return None


def strip_num_suffix(raw):
    """去掉下划线与 Rust 数值类型后缀（如 `0.13_f64` -> `0.13`，裸 `f64` 保持不变）。"""
    s = raw.replace("_", "")
    low = s.lower()
    body = low[1:] if low.startswith(("-", "+")) else low
    is_radix = body.startswith(("0x", "0b", "0o"))
    for suf in RS_NUM_SUFFIXES:
        if is_radix and suf in ("f32", "f64"):
            continue
        if low.endswith(suf) and len(s) > len(suf):
            return s[:-len(suf)]
    return s


def parse_number(tok):
    """把数值 token 解析成 `int` / `Decimal`；支持 `0x`/`0b`/`0o` 与下划线；不合法返回 `None`。"""
    raw = tok.replace("_", "")
    try:
        low = raw.lower()
        if low.startswith(("0x", "0b", "0o")):
            return int(raw, 0)
        if "." in raw or "e" in low:
            val = Decimal(raw)
            return val if val.is_finite() else None
        return int(raw)
    except (InvalidOperation, ValueError):
        return None


def parse_number_float(tok):
    """剥离数值后缀后复用 `parse_number` 转 `float`；不合法或非有限返回 `None`。"""
    val = parse_number(strip_num_suffix(tok))
    if val is None:
        return None
    try:
        out = float(val)
    except (OverflowError, ValueError):
        return None
    if not math.isfinite(out):
        return None
    return 0.0 if out == 0.0 else out
