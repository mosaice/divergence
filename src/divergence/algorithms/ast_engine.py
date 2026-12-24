"""统一跨语言 AST 结构特征提取引擎（纯内存，严格遵守算法隔离约束）。

- 优先使用可选依赖 `tree-sitter`（覆盖 `.py`/`.ts`/`.tsx`/`.js`/`.jsx`/`.mjs`/`.cjs`/`.rs`）；
- 未安装 `tree-sitter-python` 时，`.py` 自动回退标准库 `ast`；
- 两个后端均降维到**同一套精简规范 IR**（剥离 CST 包装节点与标点 token），
  输出相同的结构特征字段：`branches / compares / binops / cli_calls / stmt_count /
  has_rule_logic / dec_syms / dec_nums / dec_strs / write_keys / read_keys / skel / backend`。
- 不 import `os`/`pathlib`/`shutil`/`glob`，不调用 `open()`；带 `(ext, sha1)` 纯内存 LRU 缓存。
"""
import ast as _py_ast
import hashlib
from collections import OrderedDict

# ------------------------------------------------------------------
# 可选 tree-sitter 惰性探测（装了才用，没装优雅降级）
# ------------------------------------------------------------------
_TS_LOADED = False
_TS_PARSERS = {}     # ext -> tree_sitter.Parser
_TS_BACKENDS = {}    # lang_tag -> "tree-sitter"

_EXT_LANG = {
    "py": "py",
    "ts": "ts", "tsx": "tsx",
    "js": "js", "jsx": "js", "mjs": "js", "cjs": "js",
    "rs": "rs",
}


def _ext_of(path):
    if not isinstance(path, str) or "." not in path:
        return ""
    return path.rsplit(".", 1)[-1].lower()


def _init_ts():
    global _TS_LOADED
    if _TS_LOADED:
        return
    _TS_LOADED = True
    try:
        from tree_sitter import Language, Parser  # pyright: ignore[reportMissingImports]
    except ImportError:
        return
    try:
        import tree_sitter_python as tspy  # pyright: ignore[reportMissingImports]
        _TS_PARSERS["py"] = Parser(Language(tspy.language()))
        _TS_BACKENDS["py"] = "tree-sitter"
    except Exception:
        pass
    try:
        import tree_sitter_typescript as tsts  # pyright: ignore[reportMissingImports]
        _TS_PARSERS["ts"] = Parser(Language(tsts.language_typescript()))
        _TS_PARSERS["tsx"] = Parser(Language(tsts.language_tsx()))
        _TS_BACKENDS["ts"] = "tree-sitter"
    except Exception:
        pass
    try:
        import tree_sitter_javascript as tsjs  # pyright: ignore[reportMissingImports]
        js_parser = Parser(Language(tsjs.language()))
        for ext in ("js", "jsx", "mjs", "cjs"):
            _TS_PARSERS[ext] = js_parser
        _TS_BACKENDS["js"] = "tree-sitter"
    except Exception:
        pass
    try:
        import tree_sitter_rust as tsrs  # pyright: ignore[reportMissingImports]
        _TS_PARSERS["rs"] = Parser(Language(tsrs.language()))
        _TS_BACKENDS["rs"] = "tree-sitter"
    except Exception:
        pass


def active_backends():
    """返回当前环境可用的 AST 后端映射，例如 `{"py": "tree-sitter", "ts": "tree-sitter", "js": "tree-sitter"}`。"""
    _init_ts()
    out = dict(_TS_BACKENDS)
    if "py" not in out:
        out["py"] = "stdlib-ast"
    return out


# ------------------------------------------------------------------
# 规范 IR 常量（tree-sitter CST 与 Python stdlib AST 共用同一集合）
# ------------------------------------------------------------------
_NON_RULE_CALLS = frozenset({"add_argument", "add_parser", "add_subparsers"})

_TS_CANON = {
    "function_definition": "FN", "function_declaration": "FN",
    "method_definition": "FN", "arrow_function": "FN", "function_expression": "FN",
    "function_item": "FN", "closure_expression": "FN",
    "if_statement": "IF", "if_expression": "IF", "elif_clause": "ELIF",
    "conditional_expression": "TERNARY", "ternary_expression": "TERNARY",
    "switch_statement": "SWITCH", "match_statement": "SWITCH", "match_expression": "SWITCH",
    "for_statement": "LOOP", "for_in_statement": "LOOP", "while_statement": "LOOP",
    "for_expression": "LOOP", "while_expression": "LOOP", "loop_expression": "LOOP",
    "try_statement": "TRY", "try_expression": "TRY",
    "return_statement": "RET", "return_expression": "RET",
    "raise_statement": "RAISE", "throw_statement": "RAISE",
    "call": "CALL", "call_expression": "CALL",
    "comparison_operator": "CMP", "boolean_operator": "BOOL",
    "binary_operator": "BIN", "binary_expression": "BIN",
    "attribute": "ATTR", "member_expression": "ATTR", "field_expression": "ATTR",
    "subscript": "SUB", "subscript_expression": "SUB", "index_expression": "SUB",
    "assignment": "ASSIGN", "augmented_assignment": "ASSIGN",
    "assignment_expression": "ASSIGN", "compound_assignment_expr": "ASSIGN",
    "variable_declarator": "ASSIGN", "let_declaration": "ASSIGN",
    "identifier": "ID", "property_identifier": "ID", "field_identifier": "ID",
    "integer": "NUM", "float": "NUM", "number": "NUM",
    "integer_literal": "NUM", "float_literal": "NUM",
    "string": "STR", "string_literal": "STR", "raw_string_literal": "STR",
}

_TS_FUNC_NODES = frozenset({
    "function_definition", "function_declaration", "method_definition",
    "arrow_function", "function_expression",
    "function_item", "closure_expression",
})
_TS_BRANCH_NODES = frozenset({
    "if_statement", "if_expression", "elif_clause", "conditional_expression",
    "ternary_expression", "switch_statement", "match_statement", "match_expression",
})
_TS_IDENT_NODES = frozenset({"identifier", "property_identifier", "field_identifier"})
_TS_NUM_NODES = frozenset({"integer", "float", "number", "integer_literal", "float_literal"})
_TS_STR_NODES = frozenset({"string", "string_literal", "raw_string_literal"})
_TS_JS_CMP_OPS = frozenset({"==", "===", "!=", "!==", "<", "<=", ">", ">=", "&&", "||", "??"})
_TS_JS_ARITH_OPS = frozenset({"+", "-", "*", "/", "%", "**"})

_PY_CANON = {
    _py_ast.FunctionDef: "FN",
    _py_ast.AsyncFunctionDef: "FN",
    _py_ast.Lambda: "FN",
    _py_ast.If: "IF",
    _py_ast.IfExp: "TERNARY",
    _py_ast.For: "LOOP",
    _py_ast.AsyncFor: "LOOP",
    _py_ast.While: "LOOP",
    _py_ast.Try: "TRY",
    _py_ast.Return: "RET",
    _py_ast.Raise: "RAISE",
    _py_ast.Call: "CALL",
    _py_ast.Compare: "CMP",
    _py_ast.BoolOp: "BOOL",
    _py_ast.BinOp: "BIN",
    _py_ast.Attribute: "ATTR",
    _py_ast.Subscript: "SUB",
    _py_ast.Assign: "ASSIGN",
    _py_ast.AugAssign: "ASSIGN",
    _py_ast.AnnAssign: "ASSIGN",
    _py_ast.Name: "ID",
}
if hasattr(_py_ast, "Match"):
    _PY_CANON[_py_ast.Match] = "SWITCH"

# 纯内存 LRU 缓存：(ext, sha1) -> [{"name", "start", "end", "feat"}, ...]
_CACHE_MAX = 512
_CACHE = OrderedDict()


_SKIP_KEYS = frozenset({"self", "cls", "this", "super"})


def _clean_key(val):
    if not isinstance(val, str):
        return None
    s = val.strip()
    if 2 <= len(s) <= 80 and s not in _SKIP_KEYS:
        return s
    return None


def _nid(node):
    return (node.start_byte, node.end_byte, node.type)


_RS_NUM_SUFFIXES = (
    "usize", "isize", "u128", "i128", "u64", "i64", "u32", "i32",
    "u16", "i16", "f64", "f32", "u8", "i8",
)


def _strip_num_suffix(raw):
    s = raw.replace("_", "")
    low = s.lower()
    for suf in _RS_NUM_SUFFIXES:
        if low.endswith(suf) and len(s) > len(suf):
            return s[:-len(suf)]
    return s


def _ts_str_literal(node, data):
    if node is None or node.type not in _TS_STR_NODES:
        return None
    for ch in node.children:
        if ch.type == "interpolation":
            return None
    raw = data[node.start_byte:node.end_byte].decode("utf-8", "replace").strip()
    if node.type == "raw_string_literal":
        i = 0
        if i < len(raw) and raw[i] in "bB":
            i += 1
        if i < len(raw) and raw[i] in "rR":
            i += 1
        hashes = 0
        while i < len(raw) and raw[i] == "#":
            hashes += 1
            i += 1
        if i < len(raw) and raw[i] == '"':
            end = len(raw) - hashes - 1
            if end >= i + 1:
                return raw[i + 1:end]
        return None
    i = 0
    while i < len(raw) and raw[i] in "rRuUfFbB":
        if raw[i] in "fFbB":
            return None
        i += 1
    return _unquote(raw[i:])


def _unquote(s):
    s = s.strip()
    for q in ('"""', "'''", '"', "'", "`"):
        if len(s) >= 2 * len(q) and s.startswith(q) and s.endswith(q):
            return s[len(q):-len(q)]
    return s


def _make_feat(branches, compares, binops, cli_calls, stmt_count,
               dec_syms, dec_nums, dec_strs, skel, backend,
               write_keys=(), read_keys=()):
    has_rule_logic = (branches >= 1 or compares >= 1 or binops >= 1) and cli_calls < 2
    return {
        "branches": branches,
        "compares": compares,
        "binops": binops,
        "cli_calls": cli_calls,
        "stmt_count": stmt_count,
        "has_rule_logic": has_rule_logic,
        "dec_syms": frozenset(dec_syms),
        "dec_nums": frozenset(dec_nums),
        "dec_strs": frozenset(dec_strs),
        "write_keys": frozenset(write_keys),
        "read_keys": frozenset(read_keys),
        "skel": frozenset(skel),
        "backend": backend,
    }


def _js_binary_op(node, data):
    op = node.child_by_field_name("operator")
    if op is not None:
        return data[op.start_byte:op.end_byte].decode("utf-8", "replace").strip()
    for ch in node.children:
        if not ch.is_named:
            return data[ch.start_byte:ch.end_byte].decode("utf-8", "replace").strip()
    return ""


def _ts_canon_tag(node, data):
    nt = node.type
    if nt == "binary_expression":
        op = _js_binary_op(node, data)
        if op in _TS_JS_CMP_OPS:
            return "CMP" if op not in ("&&", "||", "??") else "BOOL"
        if op in _TS_JS_ARITH_OPS:
            return "BIN"
        return None
    return _TS_CANON.get(nt)


def _ts_nearest_canon_children(node, data):
    """跳过 CST 包装节点（block / expression_statement / parenthesized_expression），找最近规范子节点。"""
    out = []
    stack = list(reversed(node.children))
    while stack:
        ch = stack.pop()
        if not ch.is_named or ch.type == "comment":
            continue
        tag = _ts_canon_tag(ch, data)
        if tag is not None:
            out.append(tag)
        else:
            sub = ch.children
            if sub:
                stack.extend(reversed(sub))
    return out


def _ts_extract_node(node, data):
    branches = 0
    compares = 0
    binops = 0
    cli_calls = 0
    dec_syms = set()
    dec_nums = set()
    dec_strs = set()
    write_keys = set()
    read_keys = set()
    write_node_ids = set()
    del_node_ids = set()
    callee_node_ids = set()
    skel = set()

    body = node.child_by_field_name("body")
    stmt_count = 0
    if body is not None:
        stmt_count = sum(1 for ch in body.children if ch.is_named and ch.type != "comment")

    def collect_decision(expr):
        stack = [expr]
        while stack:
            cur = stack.pop()
            st = cur.type
            if st in _TS_IDENT_NODES:
                dec_syms.add(data[cur.start_byte:cur.end_byte].decode("utf-8", "replace"))
            elif st in _TS_NUM_NODES:
                raw = _strip_num_suffix(data[cur.start_byte:cur.end_byte].decode("utf-8", "replace"))
                try:
                    if raw.lower().startswith(("0x", "0b", "0o")):
                        dec_nums.add(float(int(raw, 0)))
                    else:
                        dec_nums.add(float(raw))
                except ValueError:
                    pass
            elif st in _TS_STR_NODES:
                val = _ts_str_literal(cur, data)
                if val is not None and len(val.strip()) >= 2:
                    dec_strs.add(val)
            ch = cur.children
            if ch:
                stack.extend(reversed(ch))

    stack = [node]
    while stack:
        cur = stack.pop()
        nt = cur.type
        if nt == "comment":
            continue
        tag = _ts_canon_tag(cur, data)
        if tag is not None:
            for ctag in _ts_nearest_canon_children(cur, data):
                skel.add((tag, ctag))
        if nt in ("assignment", "augmented_assignment", "assignment_expression",
                  "compound_assignment_expr"):
            lhs = cur.child_by_field_name("left")
            if lhs is not None:
                if lhs.type in ("pattern_list", "tuple_pattern", "list_pattern"):
                    for lc in lhs.children:
                        if lc.is_named:
                            write_node_ids.add(_nid(lc))
                else:
                    write_node_ids.add(_nid(lhs))
        elif nt == "delete_statement":
            for dc in cur.children:
                if dc.is_named:
                    del_node_ids.add(_nid(dc))
        elif nt in ("pair", "field_initializer"):
            key_node = cur.child_by_field_name("key") or cur.child_by_field_name("field")
            if key_node is None:
                for pc in cur.children:
                    if pc.is_named:
                        key_node = pc
                        break
            if key_node is not None:
                if key_node.type in _TS_STR_NODES:
                    k = _clean_key(_ts_str_literal(key_node, data))
                    if k:
                        write_keys.add(k)
                elif key_node.type in ("property_identifier", "field_identifier", "identifier"):
                    k = _clean_key(data[key_node.start_byte:key_node.end_byte].decode("utf-8", "replace"))
                    if k:
                        write_keys.add(k)
        elif nt in ("shorthand_property_identifier", "shorthand_field_initializer"):
            k = _clean_key(data[cur.start_byte:cur.end_byte].decode("utf-8", "replace"))
            if k:
                write_keys.add(k)
        elif nt in ("subscript", "subscript_expression", "index_expression"):
            key_node = cur.child_by_field_name("subscript") or cur.child_by_field_name("index")
            if key_node is not None and key_node.type in _TS_STR_NODES:
                k = _clean_key(_ts_str_literal(key_node, data))
                if k:
                    nid = _nid(cur)
                    if nid in write_node_ids:
                        write_keys.add(k)
                    elif nid not in del_node_ids:
                        read_keys.add(k)
        elif nt in ("attribute", "member_expression", "field_expression"):
            attr_node = (cur.child_by_field_name("attribute")
                         or cur.child_by_field_name("property")
                         or cur.child_by_field_name("field"))
            if attr_node is not None:
                k = _clean_key(data[attr_node.start_byte:attr_node.end_byte].decode("utf-8", "replace"))
                if k:
                    nid = _nid(cur)
                    if nid in write_node_ids:
                        write_keys.add(k)
                    elif nid not in callee_node_ids and nid not in del_node_ids:
                        read_keys.add(k)

        if nt in _TS_BRANCH_NODES:
            branches += 1
            cond = cur.child_by_field_name("condition") or cur.child_by_field_name("value")
            collect_decision(cond if cond is not None else cur)
        elif nt in ("comparison_operator", "boolean_operator"):
            compares += 1
            collect_decision(cur)
            if nt == "comparison_operator":
                has_in = any(
                    not cc.is_named
                    and data[cc.start_byte:cc.end_byte].decode("utf-8", "replace").strip() in ("in", "not in")
                    for cc in cur.children
                )
                if has_in:
                    first_named = next((cc for cc in cur.children if cc.is_named and cc.type != "comment"), None)
                    if first_named is not None and first_named.type == "string":
                        k = _clean_key(_ts_str_literal(first_named, data))
                        if k:
                            read_keys.add(k)
        elif nt == "binary_expression":
            op = _js_binary_op(cur, data)
            if op in _TS_JS_CMP_OPS:
                compares += 1
                collect_decision(cur)
            elif op in _TS_JS_ARITH_OPS:
                binops += 1
                collect_decision(cur)
            elif op == "in":
                lhs = cur.child_by_field_name("left")
                if lhs is not None and lhs.type == "string":
                    k = _clean_key(_ts_str_literal(lhs, data))
                    if k:
                        read_keys.add(k)
        elif nt == "binary_operator":
            op = _js_binary_op(cur, data)
            if op != "%":
                binops += 1
                collect_decision(cur)
        elif nt in ("call", "call_expression"):
            fn = cur.child_by_field_name("function")
            if fn is not None:
                callee_node_ids.add(_nid(fn))
                ft = data[fn.start_byte:fn.end_byte].decode("utf-8", "replace").split(".")[-1]
                if ft in _NON_RULE_CALLS:
                    cli_calls += 1
                args_node = cur.child_by_field_name("arguments")
                if args_node is not None:
                    named_args = [c for c in args_node.children if c.is_named and c.type != "comment"]
                    if (fn.type in ("attribute", "member_expression", "field_expression")
                            and named_args and named_args[0].type in _TS_STR_NODES):
                        k = _clean_key(_ts_str_literal(named_args[0], data))
                        if k:
                            if ft in ("get", "pop", "remove", "contains_key"):
                                read_keys.add(k)
                            elif ft in ("setdefault", "insert", "entry"):
                                write_keys.add(k)
                    if ft == "dict" or (ft and ft[0].isupper()):
                        for arg in named_args:
                            if arg.type == "keyword_argument":
                                nm = arg.child_by_field_name("name")
                                if nm is not None:
                                    k = _clean_key(data[nm.start_byte:nm.end_byte].decode("utf-8", "replace"))
                                    if k:
                                        write_keys.add(k)
        ch = cur.children
        if ch:
            stack.extend(reversed(ch))

    return _make_feat(branches, compares, binops, cli_calls, stmt_count,
                      dec_syms, dec_nums, dec_strs, skel, "tree-sitter",
                      write_keys, read_keys)


def _ts_parse_functions(ext, raw_bytes):
    parser = _TS_PARSERS.get(ext)
    if parser is None:
        return None
    tree = parser.parse(raw_bytes)
    if tree is None or tree.root_node is None:
        return None
    out = []
    stack = [tree.root_node]
    while stack:
        cur = stack.pop()
        nt = cur.type
        if nt in _TS_FUNC_NODES:
            nm = cur.child_by_field_name("name")
            fn_name = data_text = ""
            if nm is not None:
                fn_name = raw_bytes[nm.start_byte:nm.end_byte].decode("utf-8", "replace")
            elif cur.parent is not None and cur.parent.type in (
                "variable_declarator", "assignment_expression", "pair"
            ):
                lhs = cur.parent.child_by_field_name("name") or cur.parent.child_by_field_name("left")
                if lhs is None and cur.parent.children:
                    lhs = cur.parent.children[0]
                if lhs is not None:
                    data_text = raw_bytes[lhs.start_byte:lhs.end_byte].decode("utf-8", "replace")
                    fn_name = data_text
            out.append({
                "name": fn_name,
                "start": cur.start_point[0] + 1,
                "end": cur.end_point[0] + 1,
                "feat": _ts_extract_node(cur, raw_bytes),
            })
        ch = cur.children
        if ch:
            stack.extend(reversed(ch))
    return out


def _py_canon_tag(node):
    if isinstance(node, _py_ast.Constant):
        if isinstance(node.value, bool):
            return None
        if isinstance(node.value, (int, float)):
            return "NUM"
        if isinstance(node.value, str):
            return "STR"
        return None
    return _PY_CANON.get(type(node))


def _py_nearest_canon_children(node):
    out = []
    stack = list(reversed(list(_py_ast.iter_child_nodes(node))))
    while stack:
        ch = stack.pop()
        tag = _py_canon_tag(ch)
        if tag is not None:
            out.append(tag)
        else:
            kids = list(_py_ast.iter_child_nodes(ch))
            if kids:
                stack.extend(reversed(kids))
    return out


def _py_extract_node(node):
    branches = 0
    compares = 0
    binops = 0
    cli_calls = 0
    dec_syms = set()
    dec_nums = set()
    dec_strs = set()
    write_keys = set()
    read_keys = set()
    callee_attr_ids = {
        id(n.func) for n in _py_ast.walk(node)
        if isinstance(n, _py_ast.Call) and isinstance(n.func, _py_ast.Attribute)
    }
    skel = set()
    stmt_count = len(getattr(node, "body", ()))

    def collect_decision(expr):
        for sub in _py_ast.walk(expr):
            if isinstance(sub, _py_ast.Name):
                dec_syms.add(sub.id)
            elif isinstance(sub, _py_ast.Attribute):
                dec_syms.add(sub.attr)
            elif isinstance(sub, _py_ast.Constant):
                if isinstance(sub.value, bool):
                    continue
                if isinstance(sub.value, (int, float)):
                    dec_nums.add(float(sub.value))
                elif isinstance(sub.value, str) and len(sub.value.strip()) >= 2:
                    dec_strs.add(sub.value)

    match_cls = getattr(_py_ast, "Match", ())
    for cur in _py_ast.walk(node):
        tag = _py_canon_tag(cur)
        if tag is not None:
            for ctag in _py_nearest_canon_children(cur):
                skel.add((tag, ctag))
        if isinstance(cur, (_py_ast.If, _py_ast.IfExp)):
            branches += 1
            collect_decision(cur.test)
        elif match_cls and isinstance(cur, match_cls):
            branches += 1
            collect_decision(cur.subject)  # pyright: ignore[reportAttributeAccessIssue]
        elif isinstance(cur, _py_ast.Dict):
            for k_node in cur.keys:
                if isinstance(k_node, _py_ast.Constant) and isinstance(k_node.value, str):
                    k = _clean_key(k_node.value)
                    if k:
                        write_keys.add(k)
        elif isinstance(cur, _py_ast.Subscript):
            if isinstance(cur.slice, _py_ast.Constant) and isinstance(cur.slice.value, str):
                k = _clean_key(cur.slice.value)
                if k:
                    if isinstance(cur.ctx, _py_ast.Store):
                        write_keys.add(k)
                    elif isinstance(cur.ctx, _py_ast.Load):
                        read_keys.add(k)
        elif isinstance(cur, _py_ast.Attribute):
            k = _clean_key(cur.attr)
            if k:
                if isinstance(cur.ctx, _py_ast.Store):
                    write_keys.add(k)
                elif isinstance(cur.ctx, _py_ast.Load) and id(cur) not in callee_attr_ids:
                    read_keys.add(k)
        elif isinstance(cur, _py_ast.Compare):
            compares += 1
            collect_decision(cur)
            if cur.ops and isinstance(cur.ops[0], (_py_ast.In, _py_ast.NotIn)):
                if isinstance(cur.left, _py_ast.Constant) and isinstance(cur.left.value, str):
                    k = _clean_key(cur.left.value)
                    if k:
                        read_keys.add(k)
        elif isinstance(cur, _py_ast.BoolOp):
            compares += 1
            collect_decision(cur)
        elif isinstance(cur, _py_ast.BinOp) and not isinstance(cur.op, _py_ast.Mod):
            binops += 1
            collect_decision(cur)
        elif isinstance(cur, _py_ast.Call):
            fn = cur.func
            fn_name = fn.attr if isinstance(fn, _py_ast.Attribute) else (
                fn.id if isinstance(fn, _py_ast.Name) else "")
            if fn_name in _NON_RULE_CALLS:
                cli_calls += 1
            if isinstance(fn, _py_ast.Attribute) and cur.args:
                a0 = cur.args[0]
                if isinstance(a0, _py_ast.Constant) and isinstance(a0.value, str):
                    k = _clean_key(a0.value)
                    if k:
                        if fn.attr in ("get", "pop"):
                            read_keys.add(k)
                        elif fn.attr == "setdefault":
                            write_keys.add(k)
            if fn_name == "dict" or (fn_name and fn_name[0].isupper()):
                for kw in cur.keywords:
                    if kw.arg:
                        k = _clean_key(kw.arg)
                        if k:
                            write_keys.add(k)

    return _make_feat(branches, compares, binops, cli_calls, stmt_count,
                      dec_syms, dec_nums, dec_strs, skel, "stdlib-ast",
                      write_keys, read_keys)


def _py_parse_functions(raw_bytes):
    try:
        src = raw_bytes.decode("utf-8", "replace")
        tree = _py_ast.parse(src)
    except SyntaxError:
        return None
    out = []
    for cur in _py_ast.walk(tree):
        if isinstance(cur, (_py_ast.FunctionDef, _py_ast.AsyncFunctionDef)):
            start = getattr(cur, "lineno", 1)
            end = getattr(cur, "end_lineno", start) or start
            out.append({
                "name": cur.name,
                "start": start,
                "end": end,
                "feat": _py_extract_node(cur),
            })
    return out


def _get_parsed_functions(path, lines):
    ext = _ext_of(path)
    if ext not in _EXT_LANG or not lines:
        return None
    raw_bytes = "\n".join(lines).encode("utf-8", "replace")
    ckey = (ext, hashlib.sha1(raw_bytes).hexdigest())
    if ckey in _CACHE:
        _CACHE.move_to_end(ckey)
        return _CACHE[ckey]
    _init_ts()
    if ext in _TS_PARSERS:
        parsed = _ts_parse_functions(ext, raw_bytes)
    elif ext == "py":
        parsed = _py_parse_functions(raw_bytes)
    else:
        parsed = None
    if len(_CACHE) >= _CACHE_MAX:
        _CACHE.popitem(last=False)
    _CACHE[ckey] = parsed
    return parsed


def extract_all_functions(path, lines):
    """批量提取单文件内所有函数特征；不支持或解析失败返回 None。"""
    return _get_parsed_functions(path, lines)


def extract_function(path, lines, start_line, end_line, name):
    """提取指定成员函数（1-based 行号）的统一 AST 特征；未解析返回 None。"""
    funcs = _get_parsed_functions(path, lines)
    if not funcs:
        return None
    short = str(name or "").split(".")[-1]
    best = None
    best_dist = 999999
    for item in funcs:
        dist = abs(item["start"] - start_line)
        if item["name"] == short and dist <= 5 and dist < best_dist:
            best = item
            best_dist = dist
    if best is None:
        for item in funcs:
            dist = abs(item["start"] - start_line)
            if item["start"] <= start_line <= item["end"] and dist <= 5 and dist < best_dist:
                best = item
                best_dist = dist
    return best["feat"] if best is not None else None


def pair_ast_metrics(f1, f2):
    """返回 `(dec_shared, skel_sim, num_diff, diff_nums)`。"""
    dec_shared = len((f1["dec_syms"] | f1["dec_strs"]) & (f2["dec_syms"] | f2["dec_strs"]))
    s1, s2 = f1["skel"], f2["skel"]
    if not s1 and not s2:
        skel_sim = 0.0
    else:
        skel_sim = len(s1 & s2) / float(len(s1 | s2))
    n1, n2 = f1["dec_nums"], f2["dec_nums"]
    num_diff = False
    diff_nums = []
    if n1 and n2 and n1 != n2 and ((f1["dec_syms"] & f2["dec_syms"]) or (f1["dec_strs"] & f2["dec_strs"])):
        num_diff = True
        diff_nums = sorted("%g" % x for x in (n1 ^ n2))[:6]
    return dec_shared, round(skel_sim, 4), num_diff, diff_nums


def group_producer_consumer(feats):
    """判断候选组成员是否整体呈「写方→读方（生产者-消费者）」反向互补关系。"""
    n = len(feats)
    if n < 2:
        return False
    pc_pairs = 0
    same_w_pairs = 0
    consumers = set()
    for i in range(n):
        w1 = feats[i].get("write_keys") or frozenset()
        r1 = feats[i].get("read_keys") or frozenset()
        for j in range(i + 1, n):
            w2 = feats[j].get("write_keys") or frozenset()
            r2 = feats[j].get("read_keys") or frozenset()
            o12 = len((w1 - r1) & (r2 - w2))
            o21 = len((w2 - r2) & (r1 - w1))
            opp = max(o12, o21)
            same = len((w1 & w2) | (r1 & r2))
            if opp >= 2 and opp > same and (o12 == 0 or o21 == 0):
                pc_pairs += 1
                consumers.add(j if o12 > 0 else i)
            if len(w1 & w2) >= 2:
                same_w_pairs += 1
    return bool(
        pc_pairs > 0
        and (
            same_w_pairs == 0
            or (pc_pairs >= 3 and same_w_pairs <= 1 and len(consumers) >= n - 2)
        )
    )
