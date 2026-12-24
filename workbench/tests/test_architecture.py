"""架构约束（fitness tests）。

把 docs/zh/contributing/architecture.md 的分层、边界、单一来源、算法契约写成会失败的断言。
改规则 = 同时改文档和这个文件，并在提交信息里写原因。
"""
import ast
import os
import re
import unittest

from tests.helpers import ROOT, SRC

PKG_NAME = "divergence"
PKG = os.path.join(SRC, PKG_NAME)

# ---- 分层（数字越小越底层；只允许依赖同层或更低层）----
KERNEL = {"protocol", "model", "layout", "config", "log", "indexfile",
          "jsonio", "langs", "params", "scipdesc", "files"}
PRODUCERS = {"profiles", "adapters", "algorithms", "dataset", "typedecl"}
STAGES = {"bundle", "judge", "store", "diff", "render", "settings", "bench", "eval"}
ORCH = {"pipeline", "cli", "doctor", "demo", "__main__"}

# ---- 显式禁止的依赖（target 的 top 包名）----
DENY = {
    "algorithms": {"config", "layout", "log", "indexfile", "jsonio",
                   "pipeline", "cli", "store", "judge", "bundle", "diff", "render",
                   "settings", "bench", "adapters", "dataset", "typedecl", "profiles",
                   "doctor"},
    "dataset": {"config", "layout", "log", "algorithms", "typedecl", "profiles",
                "adapters", "store", "judge", "bundle", "diff", "render", "settings",
                "bench", "pipeline", "cli", "doctor"},
    "adapters": {"algorithms", "store", "judge", "bundle", "diff", "render",
                 "settings", "bench", "pipeline", "cli", "doctor"},
    "typedecl": {"algorithms", "adapters", "store", "judge", "bundle", "diff",
                 "render", "settings", "bench", "pipeline", "cli", "doctor"},
    "bundle": {"store", "judge", "diff", "render", "settings", "bench",
               "pipeline", "cli", "doctor", "algorithms", "adapters"},
    "judge": {"store", "bundle", "typedecl", "algorithms", "adapters", "diff",
              "render", "settings", "bench", "pipeline", "cli", "doctor"},
    "store": {"diff", "render", "settings", "bench", "pipeline", "cli", "doctor",
              "bundle", "algorithms", "adapters", "typedecl"},
    "diff": {"store", "judge", "bundle", "render", "settings", "bench",
             "pipeline", "cli", "doctor", "algorithms", "adapters", "typedecl"},
    "render": {"store", "judge", "bundle", "diff", "settings", "bench",
               "pipeline", "cli", "doctor", "algorithms"},
    "settings": {"store", "judge", "diff", "render", "pipeline", "cli", "doctor",
                 "bench", "adapters", "typedecl", "dataset"},
    "bench": {"store", "judge", "diff", "render", "pipeline", "cli", "doctor"},
}


def _py_files():
    out = []
    for dp, _ds, ns in os.walk(PKG):
        for n in sorted(ns):
            if n.endswith(".py"):
                out.append(os.path.join(dp, n))
    return out


def _rel(path):
    return os.path.relpath(path, PKG).replace(os.sep, "/")


def _src(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _short_id(path):
    rel = _rel(path)[:-3].replace("/", ".")
    if rel == "__init__":
        return ""
    if rel.endswith(".__init__"):
        rel = rel[:-len(".__init__")]
    return rel


def _full_id(path):
    short = _short_id(path)
    return PKG_NAME + ("." + short if short else "")


def _all_ids():
    return {_full_id(p) for p in _py_files()}


def _imports(path, all_ids):
    """内部依赖（短模块名集合）。"""
    full = _full_id(path)
    is_pkg = os.path.basename(path) == "__init__.py"
    package = full if is_pkg else full.rsplit(".", 1)[0]
    tree = ast.parse(_src(path))
    out = set()

    def add(name):
        if name == PKG_NAME:
            out.add("")
        elif name.startswith(PKG_NAME + "."):
            out.add(name[len(PKG_NAME) + 1:])

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                add(a.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0:
                if node.module:
                    add(node.module)
                continue
            base = package.split(".")
            up = node.level - 1
            if up:
                base = base[:max(0, len(base) - up)]
            prefix = ".".join(base)
            if node.module:
                add(prefix + "." + node.module)
            else:
                for a in node.names:
                    target = prefix + "." + a.name
                    if target in all_ids:
                        add(target)
    return out


def _layer_of(mod):
    if mod == "":
        return 3
    top = mod.split(".")[0]
    if top in KERNEL:
        return 0
    if top in PRODUCERS:
        return 1
    if top in STAGES:
        return 2
    if top in ORCH:
        return 3
    raise AssertionError("模块 %r 没有登记分层：请更新 docs/zh/contributing/architecture.md 和本测试" % mod)


class LayeringTest(unittest.TestCase):
    def test_only_allowed_direction(self):
        all_ids = _all_ids()
        for p in _py_files():
            me = _short_id(p)
            my_layer = _layer_of(me)
            for dep in _imports(p, all_ids):
                dep_layer = _layer_of(dep)
                self.assertLessEqual(
                    dep_layer, my_layer,
                    "%s(L%d) 依赖了上层模块 %s(L%d)：%s"
                    % (me or "<pkg>", my_layer, dep, dep_layer, _rel(p)))

    def test_deny_boundaries(self):
        all_ids = _all_ids()
        for p in _py_files():
            me = _short_id(p)
            banned = DENY.get(me.split(".")[0], set())
            for dep in _imports(p, all_ids):
                self.assertNotIn(dep.split(".")[0], banned,
                                 "%s 不得依赖 %s（%s）" % (me, dep, _rel(p)))

    def test_network_only_in_judge_provider(self):
        for p in _py_files():
            if _rel(p) == "judge/provider.py":
                continue
            tree = ast.parse(_src(p))
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name.split(".")[0] for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module.split(".")[0]]
                for n in names:
                    self.assertNotIn(n, ("urllib", "socket", "http", "requests"),
                                     "%s 出现网络依赖 %s（只允许 judge/provider.py）"
                                     % (_rel(p), n))

    def test_only_cli_prints_and_exits(self):
        for p in _py_files():
            rel = _rel(p)
            if rel == "cli.py":
                continue
            tree = ast.parse(_src(p))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                        and node.func.id == "print":
                    self.fail("%s 用了 print（进度用 logger，结果只在 cli 输出）" % rel)
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                        and node.func.attr == "print" \
                        and isinstance(node.func.value, ast.Name) \
                        and node.func.value.id == "builtins":
                    self.fail("%s 用了 builtins.print（进度用 logger，结果只在 cli 输出）" % rel)
                if isinstance(node, ast.Attribute) and node.attr == "exit" \
                        and isinstance(node.value, ast.Name) and node.value.id == "sys" \
                        and rel != "__main__.py":
                    self.fail("%s 调用了 sys.exit（退出码只在 cli 决定）" % rel)
                if isinstance(node, ast.Attribute) and node.attr == "_exit" \
                        and isinstance(node.value, ast.Name) and node.value.id == "os":
                    self.fail("%s 调用了 os._exit（退出码只在 cli 决定）" % rel)
                if isinstance(node, ast.Attribute) and node.attr in ("stdout", "stderr") \
                        and isinstance(node.value, ast.Name) and node.value.id == "sys" \
                        and rel not in ("log.py",):
                    self.fail("%s 直接写了 sys.%s（只允许 cli / log）" % (rel, node.attr))
                if isinstance(node, ast.ImportFrom) and node.module == "sys":
                    names = {a.name for a in node.names}
                    if "exit" in names and rel != "__main__.py":
                        self.fail("%s 从 sys 导入了 exit（退出码只在 cli 决定）" % rel)
                    for bad in ("stdout", "stderr"):
                        if bad in names and rel not in ("log.py",):
                            self.fail("%s 从 sys 导入了 %s（只允许 cli / log）" % (rel, bad))

    def test_workdir_literal_only_in_layout(self):
        for p in _py_files():
            rel = _rel(p)
            tree = ast.parse(_src(p))
            parents = {}
            for n in ast.walk(tree):
                for c in ast.iter_child_nodes(n):
                    parents[c] = n
            for n in ast.walk(tree):
                if isinstance(n, ast.Constant) and isinstance(n.value, str) \
                        and ".divergence" in n.value:
                    par = parents.get(n)
                    grand = parents.get(par)
                    if isinstance(par, ast.Expr) and isinstance(
                            grand, (ast.Module, ast.FunctionDef,
                                    ast.AsyncFunctionDef, ast.ClassDef)) \
                            and getattr(grand, "body", None) \
                            and grand.body[0] is par:
                        continue
                    self.assertEqual(rel, "layout.py",
                                     "%s 硬编码了工作目录名（只用 layout.Layout）" % rel)

    def test_algorithms_are_isolated(self):
        """算法模块不读配置、不碰文件系统、不打日志（由 import 边界保证）。"""
        banned_fs = ("os", "shutil", "glob", "pathlib")
        for p in _py_files():
            rel = _rel(p)
            if not rel.startswith("algorithms/") or rel.endswith("__init__.py") \
                    or rel == "algorithms/contract.py":
                continue
            tree = ast.parse(_src(p))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                        and node.func.id == "open":
                    self.fail("%s 里的算法打开了文件（算法只拿 data，不碰 fs）" % rel)
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                        and node.func.attr == "open" \
                        and isinstance(node.func.value, ast.Name) \
                        and node.func.value.id == "io":
                    self.fail("%s 里的算法调用了 io.open（算法只拿 data，不碰 fs）" % rel)
                if isinstance(node, ast.Import):
                    for a in node.names:
                        self.assertNotIn(a.name.split(".")[0], banned_fs,
                                         "%s 里的算法 import 了 %s" % (rel, a.name))
                if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    self.assertNotIn(node.module.split(".")[0], banned_fs,
                                     "%s 里的算法 import 了 %s" % (rel, node.module))
                if isinstance(node, ast.Attribute) and node.attr == "get" \
                        and isinstance(node.value, ast.Name) and node.value.id == "params":
                    self.fail("%s 对 params 用了 .get()（生效参数已完整，直接 params[key]）"
                              % rel)


PROTOCOL_CONSTANTS = {
    "VERSIONS", "VERDICTS", "CONSISTENTS", "SEVERITIES", "STATUSES",
    "STATUS_ACTION", "STATUS_PENDING", "STATUS_CONSISTENT", "STATUS_NOT_FORK",
    "STATUS_UNJUDGED", "GROUP_MIN_MEMBERS", "MIN_EVIDENCE", "MAX_TITLE",
    "MAX_EXTRA_READS", "EXIT_OK", "EXIT_FINDINGS", "EXIT_USAGE", "EXIT_MISSING",
    "EXIT_JUDGE_FAIL",
}


class SingleSourceTest(unittest.TestCase):
    def _assignments(self, collector):
        for p in _py_files():
            tree = ast.parse(_src(p))
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign):
                    for t in node.targets:
                        if isinstance(t, ast.Name):
                            collector(_rel(p), t.id, node.value)
                elif isinstance(node, ast.AnnAssign) and node.value is not None:
                    if isinstance(node.target, ast.Name):
                        collector(_rel(p), node.target.id, node.value)

    def test_protocol_constants_defined_once(self):
        bad = []

        def visit(rel, name, value):
            if name in PROTOCOL_CONSTANTS and rel != "protocol.py":
                bad.append("%s 定义了协议常量 %s（应只从 protocol.py import）" % (rel, name))

        self._assignments(visit)
        self.assertEqual(bad, [])

    def test_spec_files_exist_and_load(self):
        """跨语言规范 JSON 必须存在、合法且与 L0 导出值一致。"""
        import json

        from divergence import langs, protocol
        spec_dir = os.path.join(ROOT, "spec")
        required = {
            "protocol.json": ("versions", "standards", "verdicts", "consistents",
                              "severities", "statuses", "status_order", "exit_codes"),
            "languages.json": ("fence_lang", "languages", "common_literals",
                               "common_impl_bases", "regex_prev", "sign_keywords"),
            "ast_ir.json": ("non_rule_calls", "skip_keys", "ts_canon",
                            "ts_func_nodes", "ts_branch_nodes", "ts_ident_nodes",
                            "ts_num_nodes", "ts_str_nodes", "ts_js_cmp_ops", "ts_js_arith_ops"),
        }
        loaded = {}
        for name, keys in required.items():
            path = os.path.join(spec_dir, name)
            self.assertTrue(os.path.isfile(path), "缺少跨语言规范 spec 文件：%s" % name)
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            for k in keys:
                self.assertIn(k, data, "spec/%s 缺少键 %s" % (name, k))
            loaded[name] = data
        self.assertEqual(protocol.VERSIONS, loaded["protocol.json"]["versions"])
        self.assertEqual(protocol.GROUP_MIN_MEMBERS,
                         loaded["protocol.json"]["standards"]["group_min_members"])
        self.assertEqual(langs.FENCE_LANG, loaded["languages.json"]["fence_lang"])
        self.assertEqual(langs.AST_IR["ts_canon"], loaded["ast_ir.json"]["ts_canon"])

    def test_defaults_single_dict(self):
        bad = []

        def visit(rel, name, value):
            if name == "DEFAULTS" and isinstance(value, ast.Dict) and rel != "config.py":
                bad.append("%s 又写了一份 DEFAULTS 字面量" % rel)

        self._assignments(visit)
        self.assertEqual(bad, [])

    def test_params_only_in_owners(self):
        """PARAMS 字面量只允许出现在算法模块、bundle、diff（默认值的唯一来源）。"""
        allowed_prefix = "algorithms/"
        allowed_files = {"bundle.py", "diff.py"}
        bad = []

        def visit(rel, name, value):
            if name == "PARAMS" and isinstance(value, ast.Dict):
                if rel.startswith(allowed_prefix) or rel in allowed_files:
                    return
                bad.append("%s 定义了 PARAMS（只允许 algorithms/*、bundle.py、diff.py）" % rel)

        self._assignments(visit)
        self.assertEqual(bad, [])

    def test_config_defaults_has_no_algorithm_params(self):
        from divergence import config as config_mod
        d = config_mod.DEFAULTS
        self.assertEqual(d["bundle"], {})
        for entry in d["layers"]:
            self.assertNotIn("params", entry)
            self.assertNotIn("version", entry)   # 默认跟当前版本（不写死版本号）
        self.assertEqual(d["merge"], {"name": "overlap"})
        self.assertNotIn("fieldset", d)

    def test_params_no_literal_fallback_in_owners(self):
        """owner 模块里禁止 `params.get(key, 字面量)` 这类默认回退（默认值只在 PARAMS）。"""
        for p in _py_files():
            rel = _rel(p)
            if not (rel.startswith("algorithms/") or rel in ("bundle.py", "diff.py")):
                continue
            tree = ast.parse(_src(p))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                        and node.func.attr == "get" \
                        and isinstance(node.func.value, ast.Name) \
                        and node.func.value.id in ("params", "p", "bopt") \
                        and (len(node.args) > 1
                             or any(kw.arg == "default" for kw in node.keywords)):
                    self.fail("%s 对 params 写了默认值回退：params.get(key, 默认)" % rel)

    def test_config_get_keys_exist(self):
        from divergence import config as config_mod
        keys = set()
        for p in _py_files():
            src = _src(p)
            for m in re.finditer(r"""\b(?:cfg|self)\.get\(\s*["']([a-z][a-z0-9_.]*)["']""", src):
                keys.add(m.group(1))
        self.assertTrue(keys)
        missing = []
        for k in sorted(keys):
            cur = config_mod.DEFAULTS
            ok = True
            for part in k.split("."):
                if not isinstance(cur, dict) or part not in cur:
                    ok = False
                    break
                cur = cur[part]
            if not ok:
                missing.append(k)
        self.assertEqual(missing, [], "代码里读了配置里不存在的键（会回退默认值）")

    def test_layer_and_adapter_contracts(self):
        from divergence import adapters, algorithms
        from divergence.params import Spec
        self.assertTrue(adapters.names())
        for n in adapters.names():
            a = adapters.get(n)
            self.assertEqual(a.name, n)
            for m in ("available", "version", "build"):
                self.assertTrue(callable(getattr(a, m)))
        self.assertEqual(algorithms.names("layer"), ["ast_shape", "fieldset", "name_sim", "samename"])
        self.assertEqual(algorithms.names("merge"), ["overlap"])
        for kind in ("layer", "merge"):
            for row in algorithms.describe(kind):
                self.assertIsInstance(row["version"], int)
                self.assertTrue(row["title"])
                for k, v in row["params"].items():
                    self.assertIn("default", v, "%s.%s" % (row["name"], k))
                    self.assertIn("type", v)
                algo = algorithms.get(kind, row["name"], row["version"])
                for _k, spec in algo.PARAMS.items():
                    self.assertIsInstance(spec, Spec)


class DocsTest(unittest.TestCase):
    REQUIRED = [
        "README.md",
        "README.zh-CN.md",
        "LICENSE",
        "AGENTS.md",
        "docs/en/index.md",
        "docs/en/getting-started.md",
        "docs/en/benchmarks.md",
        "docs/en/reference/cli.md",
        "docs/en/reference/config.md",
        "docs/en/reference/protocols.md",
        "docs/en/contributing/architecture.md",
        "docs/en/contributing/algorithms.md",
        "docs/en/contributing/quality-gates.md",
        "docs/zh/index.md",
        "docs/zh/getting-started.md",
        "docs/zh/benchmarks.md",
        "docs/zh/reference/cli.md",
        "docs/zh/reference/config.md",
        "docs/zh/reference/protocols.md",
        "docs/zh/contributing/architecture.md",
        "docs/zh/contributing/algorithms.md",
        "docs/zh/contributing/quality-gates.md",
    ]

    def test_required_docs_exist(self):
        for rel in self.REQUIRED:
            self.assertTrue(os.path.isfile(os.path.join(ROOT, rel)), "缺文档：" + rel)

    def test_readme_links_core_docs(self):
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as fh:
            readme = fh.read()
        for needle in ("docs/en/contributing/architecture.md",
                       "docs/en/contributing/algorithms.md", "AGENTS.md",
                       "docs/en/reference/protocols.md", "README.zh-CN.md", "LICENSE",
                       "docs/en/benchmarks.md", "docs/en/getting-started.md"):
            self.assertIn(needle, readme)
        with open(os.path.join(ROOT, "README.zh-CN.md"), encoding="utf-8") as fh:
            zh = fh.read()
        for needle in ("README.md", "docs/zh/contributing/architecture.md",
                       "docs/zh/contributing/algorithms.md", "AGENTS.md", "LICENSE",
                       "docs/zh/benchmarks.md", "docs/zh/getting-started.md"):
            self.assertIn(needle, zh)


if __name__ == "__main__":
    unittest.main()
