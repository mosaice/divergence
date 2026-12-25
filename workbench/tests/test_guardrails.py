"""护栏自测（mutation test）：证明架构 fitness 真的会红，不是摆设。

做法：把 src/、docs/、README.md、AGENTS.md 与 tests/test_architecture.py 拷到临时目录，
往受保护位置注入一条已知违规，运行对应 fitness 测试，断言它失败且错误信息指向那条规则。
`test_every_fitness_rule_has_mutation_case` 保证 test_architecture 里**每条规则**
至少有一个注入用例——这就是本仓库的 mutation gate（对应 docs/zh/contributing/quality-gates.md）。
"""
import concurrent.futures
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.helpers import ROOT

# (name, 相对路径, 旧串, 新串, 目标测试 id, 失败信息应含)
#   旧串 == ""     → 追加到文件末尾
#   旧串 非空      → 精确替换一次
#   新串 is None   → 删除该文件
MUTATIONS = [
    # ---- LayeringTest ----
    ("layer-violation", "workbench/src/divergence/config.py", "", "\nfrom . import algorithms\n",
     "tests.test_architecture.LayeringTest.test_only_allowed_direction", "依赖了上层"),
    ("algorithms-import-config", "workbench/src/divergence/algorithms/samename/v1.py", "",
     "\nfrom ... import config\n",
     "tests.test_architecture.LayeringTest.test_deny_boundaries", "不得依赖"),
    ("network-outside-provider", "workbench/src/divergence/diff.py", "",
     "\nimport urllib.request\n",
     "tests.test_architecture.LayeringTest.test_network_only_in_judge_provider", "网络"),
    ("print-outside-cli", "workbench/src/divergence/bundle.py", "", "\nprint('debug')\n",
     "tests.test_architecture.LayeringTest.test_only_cli_prints_and_exits", "print"),
    ("from-sys-exit", "workbench/src/divergence/bundle.py", "", "\nfrom sys import exit\n",
     "tests.test_architecture.LayeringTest.test_only_cli_prints_and_exits", "exit"),
    ("workdir-literal", "workbench/src/divergence/render.py", "", "\nWORKDIR_NAME = '.divergence'\n",
     "tests.test_architecture.LayeringTest.test_workdir_literal_only_in_layout", "工作目录"),
    ("algorithms-touch-fs", "workbench/src/divergence/algorithms/samename/v1.py", "", "\nimport os\n",
     "tests.test_architecture.LayeringTest.test_algorithms_are_isolated", "import 了 os"),
    ("algorithms-importfrom-os", "workbench/src/divergence/algorithms/samename/v1.py", "",
     "\nfrom os import listdir\n",
     "tests.test_architecture.LayeringTest.test_algorithms_are_isolated", "import 了 os"),
    # ---- SingleSourceTest ----
    ("duplicate-protocol-constant", "workbench/src/divergence/store.py", "",
     "\nGROUP_MIN_MEMBERS = 2\n",
     "tests.test_architecture.SingleSourceTest.test_protocol_constants_defined_once",
     "协议常量"),
    ("missing-spec-json", "spec/languages.json", "", None,
     "tests.test_architecture.SingleSourceTest.test_spec_files_exist_and_load",
     "spec"),
    ("annassign-protocol-constant", "workbench/src/divergence/store.py", "",
     "\nGROUP_MIN_MEMBERS: int = 2\n",
     "tests.test_architecture.SingleSourceTest.test_protocol_constants_defined_once",
     "协议常量"),
    ("duplicate-defaults", "workbench/src/divergence/store.py", "", "\nDEFAULTS = {}\n",
     "tests.test_architecture.SingleSourceTest.test_defaults_single_dict", "DEFAULTS"),
    ("params-in-non-owner", "workbench/src/divergence/store.py", "", "\nPARAMS = {}\n",
     "tests.test_architecture.SingleSourceTest.test_params_only_in_owners", "PARAMS"),
    ("config-defaults-has-version", "workbench/src/divergence/config.py",
     '{"name": "samename"}', '{"name": "samename", "version": 1}',
     "tests.test_architecture.SingleSourceTest.test_config_defaults_has_no_algorithm_params",
     "version"),
    ("params-literal-fallback", "workbench/src/divergence/algorithms/fieldset/core.py", "",
     "\ndef _probe(params):\n    return params.get('min_shared', 2)\n",
     "tests.test_architecture.SingleSourceTest.test_params_no_literal_fallback_in_owners",
     "默认值回退"),
    ("params-keyword-fallback", "workbench/src/divergence/algorithms/fieldset/core.py", "",
     "\ndef _probe(params):\n    return params.get('min_shared', default=2)\n",
     "tests.test_architecture.SingleSourceTest.test_params_no_literal_fallback_in_owners",
     "默认值回退"),
    ("config-unknown-key", "workbench/src/divergence/bundle.py", "",
     '\ndef _probe_cfg(cfg):\n    return cfg.get("nope.key")\n',
     "tests.test_architecture.SingleSourceTest.test_config_get_keys_exist", "不存在的键"),
    ("algorithm-renamed", "workbench/src/divergence/algorithms/samename/v1.py",
     'NAME = "samename"', 'NAME = "samename_x"',
     "tests.test_architecture.SingleSourceTest.test_layer_and_adapter_contracts",
     "samename_x"),
    # ---- DocsTest ----
    ("missing-doc", "docs/en/contributing/algorithms.md", "", None,
     "tests.test_architecture.DocsTest.test_required_docs_exist", "缺文档"),
    ("readme-missing-link", "README.md", "docs/en/contributing/architecture.md", "docs/removed.md",
     "tests.test_architecture.DocsTest.test_readme_links_core_docs",
     "docs/en/contributing/architecture.md"),
]

COPY_FILES = ("README.md", "README.zh-CN.md", "AGENTS.md", "LICENSE")
COPY_DIRS = ("docs", "spec")


def _prepare(dest):
    for name in COPY_DIRS:
        shutil.copytree(os.path.join(ROOT, name), os.path.join(dest, name),
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copytree(os.path.join(ROOT, "workbench", "src"), os.path.join(dest, "workbench", "src"),
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for name in COPY_FILES:
        shutil.copyfile(os.path.join(ROOT, name), os.path.join(dest, name))
    tests_dir = os.path.join(dest, "workbench", "tests")
    os.makedirs(tests_dir, exist_ok=True)
    shutil.copyfile(os.path.join(ROOT, "workbench", "tests", "__init__.py"),
                    os.path.join(tests_dir, "__init__.py"))
    for name in ("helpers.py", "test_architecture.py"):
        shutil.copyfile(os.path.join(ROOT, "workbench", "tests", name), os.path.join(tests_dir, name))


def _apply(root, rel, old, new):
    path = os.path.join(root, rel)
    if new is None:
        os.remove(path)
        return
    if old:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        if old not in text:
            raise AssertionError("注入用例的旧串在 %s 里找不到：%r" % (rel, old))
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text.replace(old, new))
        return
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(new)


def _run_test(root, test_id):
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    return subprocess.run([sys.executable, "-m", "unittest", test_id],
                          cwd=os.path.join(root, "workbench"), env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True)


def _check_one(mutation):
    name, rel, old, new, test_id, needle = mutation
    tmp = tempfile.mkdtemp(prefix="dv_guard_")
    try:
        _prepare(tmp)
        _apply(tmp, rel, old, new)
        proc = _run_test(tmp, test_id)
        return name, test_id, needle, proc.returncode, proc.stdout + proc.stderr
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _architecture_test_ids():
    from tests import test_architecture as ta
    out = set()
    for cls in (ta.LayeringTest, ta.SingleSourceTest, ta.DocsTest):
        for name in dir(cls):
            if name.startswith("test_"):
                out.add("tests.test_architecture.%s.%s" % (cls.__name__, name))
    return out


class GuardrailMutationTest(unittest.TestCase):
    def test_each_rule_catches_injected_violation(self):
        workers = min(8, (os.cpu_count() or 2))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(_check_one, MUTATIONS))
        for name, test_id, needle, code, output in results:
            self.assertNotEqual(code, 0,
                                "%s: 注入违规后 %s 竟然还是绿的" % (name, test_id))
            self.assertIn(needle, output,
                          "%s: 失败信息没指向规则（%r）" % (name, needle))

    def test_every_fitness_rule_has_mutation_case(self):
        covered = {m[4] for m in MUTATIONS}
        missing = sorted(_architecture_test_ids() - covered)
        self.assertEqual(missing, [],
                         "这些 fitness 规则没有注入用例证明会红（补进 MUTATIONS）：%s" % missing)

    def test_clean_copy_is_green(self):
        tmp = tempfile.mkdtemp(prefix="dv_guard_ok_")
        try:
            _prepare(tmp)
            proc = _run_test(tmp, "tests.test_architecture")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class WorkflowFilesTest(unittest.TestCase):
    def test_gate_files_exist_and_are_executable(self):
        rels = ["scripts/ci.sh", "scripts/gate.py", "scripts/self_check.py",
                "scripts/install.sh", ".githooks/pre-commit", ".githooks/pre-push"]
        for rel in rels:
            path = os.path.join(ROOT, rel)
            self.assertTrue(os.path.isfile(path), "缺文件：" + rel)
            self.assertTrue(os.access(path, os.X_OK), "缺可执行位：" + rel)

    def test_workflow_docs_exist(self):
        for rel in ("docs/en/contributing/quality-gates.md",
                    "docs/zh/contributing/quality-gates.md",
                    ".github/workflows/ci.yml",
                    ".github/workflows/release.yml",
                    ".github/workflows/docs.yml",
                    ".github/workflows/divergence-pr.yml",
                    ".github/pull_request_template.md"):
            self.assertTrue(os.path.isfile(os.path.join(ROOT, rel)), "缺文件：" + rel)

    def test_rules_have_single_source(self):
        """hook/gate 必须调用 fitness 测试，不得在脚本里重写一套约束规则。"""
        with open(os.path.join(ROOT, ".githooks", "pre-commit"), encoding="utf-8") as fh:
            hook = fh.read()
        self.assertIn("tests.test_architecture", hook)
        self.assertIn("tests.test_guardrails", hook)
        self.assertIn("tests.test_invariants", hook)
        self.assertIn("rust/", hook)
        self.assertIn("spec/", hook)
        self.assertIn("xargs -0", hook)
        self.assertNotIn("py_compile $FILES", hook)
        with open(os.path.join(ROOT, "scripts", "gate.py"), encoding="utf-8") as fh:
            gate = fh.read()
        self.assertIn('"discover"', gate)
        self.assertIn("tests.test_architecture", gate)
        self.assertIn("scripts/self_check.py", gate)
        self.assertIn('"rust/"', gate)
        self.assertIn('"spec/"', gate)

    def test_pre_push_blocks_main(self):
        hook = os.path.join(ROOT, ".githooks", "pre-push")
        env = {k: v for k, v in os.environ.items() if k != "ALLOW_PUSH_MAIN"}
        blocked = subprocess.run([hook, "origin", "git@example.com:x/y.git"],
                                 input="refs/heads/feat aaaa refs/heads/main bbbb\n",
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 universal_newlines=True, env=env)
        self.assertNotEqual(blocked.returncode, 0)
        self.assertIn("main", blocked.stderr)
        allowed = subprocess.run([hook, "origin", "git@example.com:x/y.git"],
                                 input="refs/heads/feat aaaa refs/heads/feat bbbb\n",
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 universal_newlines=True, env=env)
        self.assertEqual(allowed.returncode, 0)
        override = subprocess.run([hook, "origin", "git@example.com:x/y.git"],
                                  input="refs/heads/feat aaaa refs/heads/main bbbb\n",
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  universal_newlines=True,
                                  env=dict(env, ALLOW_PUSH_MAIN="1"))
        self.assertEqual(override.returncode, 0)


class GateTierTest(unittest.TestCase):
    """风险分级：改到高风险路径 → deep；只改文档 → fast；其余 → full。"""

    def _gate(self):
        import importlib.util
        path = os.path.join(ROOT, "scripts", "gate.py")
        spec = importlib.util.spec_from_file_location("dv_gate_under_test", path)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)  # pyright: ignore[reportAttributeAccessIssue]
        return mod

    def test_classify(self):
        gate = self._gate()
        self.assertEqual(gate.classify(None)[0], "full")
        self.assertEqual(gate.classify(set())[0], "full")
        self.assertEqual(gate.classify({"docs/zh/contributing/quality-gates.md", "README.md"})[0], "fast")
        self.assertEqual(gate.classify({"workbench/tests/test_cli.py", "README.md"})[0], "full")
        self.assertEqual(gate.classify({"rust/src/protocol.rs"})[0], "deep")
        self.assertEqual(gate.classify({"spec/protocol.json"})[0], "deep")
        # 规则/护栏/门禁文件与关键输出文件 → deep（改规则必须跑满）
        for path in ("scripts/gate.py", "scripts/self_check.py",
                     "workbench/tests/test_architecture.py", "workbench/tests/test_guardrails.py",
                     "workbench/tests/test_invariants.py", "workbench/src/divergence/bundle.py",
                     "workbench/src/divergence/diff.py", "workbench/src/divergence/render.py",
                     "AGENTS.md", "docs/en/contributing/architecture.md",
                     "docs/zh/contributing/architecture.md",
                     ".github/workflows/ci.yml", ".githooks/pre-commit",
                     "examples/self-check/baseline.json",
                     "workbench/src/divergence/model.py", "workbench/src/divergence/eval.py",
                     "rust/src/main.rs", "spec/judge-prompt.md"):
            self.assertEqual(gate.classify({path})[0], "deep", path)
        self.assertEqual(
            gate.classify({"workbench/src/divergence/algorithms/fieldset/v7.py"})[0], "deep")
        self.assertEqual(
            gate.classify({"workbench/src/divergence/judge/run.py",
                           "docs/zh/contributing/quality-gates.md"})[0], "deep")

    def test_capability_tests_guard(self):
        gate = self._gate()
        ok_none, msg_none = gate.check_capability_tests(None)
        self.assertFalse(ok_none)
        self.assertIn("INV-11", msg_none)
        self.assertTrue(gate.check_capability_tests(set())[0])
        self.assertTrue(gate.check_capability_tests({"docs/zh/index.md", "README.md"})[0])
        self.assertTrue(gate.check_capability_tests(
            {"rust/src/cli/report.rs", "rust/tests/contract_matrix.rs"})[0])
        self.assertTrue(gate.check_capability_tests(
            {"rust/src/adapters/mod.rs", "scripts/e2e_acceptance.py"})[0])
        self.assertTrue(gate.check_capability_tests(
            {"spec/protocol.json", "workbench/tests/test_invariants.py"})[0])
        for cap_only in (
            {"rust/src/cli/report.rs"},
            {"rust/src/adapters/mod.rs", "docs/zh/reference/cli.md"},
            {"spec/protocol.json"},
        ):
            ok, msg = gate.check_capability_tests(cap_only)
            self.assertFalse(ok, cap_only)
            self.assertIn("INV-11", msg)

    def test_parity_paths_and_capability_guards(self):
        gate = self._gate()
        # HIGH_RISK must include scripts/parity_check.py
        self.assertIn("scripts/parity_check.py", gate.HIGH_RISK)
        self.assertEqual(gate.classify({"scripts/parity_check.py"})[0], "deep")

        # CAPABILITY_PATHS must cover algorithm / ast_engine / spec / langs / dataset parity files
        for expected in (
            "rust/src/algo/",
            "rust/src/ast_engine.rs",
            "rust/src/langs.rs",
            "rust/src/dataset.rs",
            "workbench/src/divergence/algorithms/",
            "workbench/src/divergence/langs.py",
            "spec/ast_ir.json",
            "spec/languages.json",
        ):
            self.assertIn(expected, gate.CAPABILITY_PATHS)

        # Negative: changing ast_engine, algorithms, langs, or dataset without tests must fail INV-11
        for cap_only in (
            {"rust/src/ast_engine.rs"},
            {"rust/src/algo/overlap.rs"},
            {"rust/src/langs.rs"},
            {"rust/src/dataset.rs"},
            {"workbench/src/divergence/algorithms/ast_engine.py"},
            {"workbench/src/divergence/langs.py"},
            {"spec/ast_ir.json"},
            {"spec/languages.json"},
        ):
            ok, msg = gate.check_capability_tests(cap_only)
            self.assertFalse(ok, cap_only)
            self.assertIn("INV-11", msg)

        # Positive: paired with parity_check.py or rust/tests/ or workbench/tests/ passes
        self.assertTrue(gate.check_capability_tests(
            {"rust/src/ast_engine.rs", "scripts/parity_check.py"})[0])
        self.assertTrue(gate.check_capability_tests(
            {"workbench/src/divergence/algorithms/ast_engine.py", "workbench/tests/test_ast_engine.py"})[0])

    def test_ast_missing_behavior_fast_and_deep(self):
        import io
        from contextlib import redirect_stderr
        from unittest import mock

        gate = self._gate()
        no_ts_backends = {"py": "stdlib-ast"}

        # 1) DV_NO_VENV_AUTO=1 prevents falling back to workbench/.venv
        env_no_venv = {
            k: v for k, v in os.environ.items()
            if k not in ("DV_REQUIRE_AST", "PYTHON")
        }
        env_no_venv["DV_NO_VENV_AUTO"] = "1"
        with mock.patch.dict(os.environ, env_no_venv, clear=True), \
             mock.patch.object(gate, "_probe_ast_backends", return_value=(no_ts_backends, "")):
            resolved_py, backends = gate.resolve_python()
            self.assertEqual(resolved_py, sys.executable)
            self.assertEqual(backends, no_ts_backends)

        # 2) fast + missing tree-sitter + DV_REQUIRE_AST unset -> warns unverified, does not fail
        stderr_warn = io.StringIO()
        with mock.patch.dict(os.environ, env_no_venv, clear=True), \
             mock.patch.object(gate, "_run", return_value=None), \
             redirect_stderr(stderr_warn):
            gate.run_fast(sys.executable, backends=no_ts_backends)
        self.assertIn("unverified (missing tree-sitter)", stderr_warn.getvalue())

        # 3) fast + missing tree-sitter + DV_REQUIRE_AST=1 -> fails non-zero
        env_req = dict(env_no_venv, DV_REQUIRE_AST="1")
        stderr_fail = io.StringIO()
        with mock.patch.dict(os.environ, env_req, clear=True), \
             mock.patch.object(gate, "_run", return_value=None), \
             redirect_stderr(stderr_fail):
            with self.assertRaises(SystemExit) as ctx:
                gate.run_fast(sys.executable, backends=no_ts_backends)
        self.assertNotEqual(ctx.exception.code, 0)
        self.assertIn("tree-sitter", stderr_fail.getvalue())

        # 4) deep + missing tree-sitter (even with DV_REQUIRE_AST unset) -> fails non-zero
        stderr_deep = io.StringIO()
        with mock.patch.dict(os.environ, env_no_venv, clear=True), \
             mock.patch.object(gate, "_probe_ast_backends", return_value=(no_ts_backends, "")), \
             mock.patch.object(gate, "_run", return_value=None), \
             redirect_stderr(stderr_deep):
            rc = gate.main(["--force", "deep"])
        self.assertNotEqual(rc, 0)
        self.assertIn("tree-sitter", stderr_deep.getvalue())

        # 5) deep + real subprocess with DV_NO_VENV_AUTO=1 + DV_SKIP_CARGO=1 + python without tree-sitter
        py_no_ts = shutil.which("python3")
        if py_no_ts:
            probe = subprocess.run(
                [py_no_ts, "-c", "import tree_sitter"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            if probe.returncode != 0:
                sub_env = {
                    k: v for k, v in os.environ.items()
                    if k not in ("DV_REQUIRE_AST", "PYTHON")
                }
                sub_env["DV_NO_VENV_AUTO"] = "1"
                sub_env["DV_SKIP_CARGO"] = "1"
                proc = subprocess.run(
                    [py_no_ts, os.path.join(ROOT, "scripts", "gate.py"), "--force", "deep"],
                    cwd=ROOT, env=sub_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    universal_newlines=True,
                )
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn("tree-sitter", proc.stderr)

    def test_parity_check_round4_guards(self):
        import importlib.util
        from pathlib import Path
        from unittest import mock

        path = os.path.join(ROOT, "scripts", "parity_check.py")
        spec = importlib.util.spec_from_file_location("dv_parity_under_test", path)
        assert spec is not None and spec.loader is not None
        parity = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(parity)  # pyright: ignore[reportAttributeAccessIssue]

        # 1) DV_NO_VENV_AUTO=1 under bare system python3 exits 2 (no silent venv fallback)
        py_no_ts = shutil.which("python3")
        if py_no_ts:
            probe = subprocess.run(
                [py_no_ts, "-c", "import tree_sitter"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            if probe.returncode != 0:
                sub_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
                sub_env["DV_NO_VENV_AUTO"] = "1"
                proc = subprocess.run(
                    [py_no_ts, path],
                    cwd=ROOT, env=sub_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    universal_newlines=True,
                )
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertIn("tree-sitter", proc.stderr)

        # 2) _resolve_rust_bin(None) always builds fresh debug dv instead of reusing release binary
        fake_root = Path(tempfile.mkdtemp(prefix="dv_parity_bin_"))
        try:
            rel_bin = fake_root / "rust" / "target" / "release" / "dv"
            dbg_bin = fake_root / "rust" / "target" / "debug" / "dv"
            rel_bin.parent.mkdir(parents=True, exist_ok=True)
            dbg_bin.parent.mkdir(parents=True, exist_ok=True)
            rel_bin.write_text("stale", encoding="utf-8")
            dbg_bin.write_text("fresh", encoding="utf-8")
            captured = []

            def fake_run(cmd, **_kwargs):
                captured.append(cmd)
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

            env_no_target = {k: v for k, v in os.environ.items() if k != "CARGO_TARGET_DIR"}
            with mock.patch.dict(os.environ, env_no_target, clear=True), \
                 mock.patch.object(parity, "PARITY_ROOT", fake_root), \
                 mock.patch.object(parity.subprocess, "run", side_effect=fake_run):
                chosen = parity._resolve_rust_bin(None)
            self.assertEqual(len(captured), 1)
            self.assertEqual(captured[0][:3], ["cargo", "build", "--manifest-path"])
            self.assertEqual(chosen, dbg_bin.resolve())
        finally:
            shutil.rmtree(fake_root, ignore_errors=True)

        # 3) _run_cell treats returncode == 1 as failure (strict rc == 0 per INV-6)
        with tempfile.TemporaryDirectory(prefix="dv_parity_rc_") as tmp_dir:
            def fail_rc1(cmd, **_kwargs):
                return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="rc1 boom")

            with mock.patch.object(parity.subprocess, "run", side_effect=fail_rc1):
                cell = parity._run_cell(
                    Path("/bin/false"), Path(sys.executable),
                    "fixtures/tiny", "samename,fieldset", Path(tmp_dir),
                )
            self.assertFalse(cell["ok"])
            self.assertTrue(any("rc=1" in d for d in cell["diffs"]), cell["diffs"])

        # 4) _rust_debug_bin honors CARGO_TARGET_DIR
        exe = "dv.exe" if os.name == "nt" else "dv"
        with mock.patch.dict(os.environ, env_no_target, clear=True):
            self.assertEqual(parity._rust_debug_bin(), parity.PARITY_ROOT / "rust" / "target" / "debug" / exe)
        with mock.patch.dict(os.environ, dict(env_no_target, CARGO_TARGET_DIR="/custom/target"), clear=True):
            self.assertEqual(parity._rust_debug_bin(), Path("/custom/target") / "debug" / exe)

        # 5) _resolve_python(None) honors PYTHON; non-ts + DV_NO_VENV_AUTO=1 raises; explicit --python never falls back
        with tempfile.TemporaryDirectory(prefix="dv_parity_py_env_") as tmp_dir:
            fake_py = Path(tmp_dir) / "custom-python"
            fake_py.write_text("#!/bin/sh\n", encoding="utf-8")
            full_ts = {lang: "tree-sitter" for lang in parity.REQUIRED_BACKENDS}
            no_ts = {"py": "stdlib-ast"}
            base_env = {
                k: v for k, v in os.environ.items()
                if k not in ("PYTHON", "DV_NO_VENV_AUTO")
            }

            probed_ok: list[Path] = []

            def probe_ok(exe_path: Path):
                probed_ok.append(exe_path)
                if exe_path == fake_py:
                    return full_ts, ""
                return no_ts, ""

            with mock.patch.dict(os.environ, dict(base_env, PYTHON=str(fake_py)), clear=True), \
                 mock.patch.object(parity, "_probe_python_backends", side_effect=probe_ok):
                chosen_py, backends = parity._resolve_python(None)
            self.assertEqual(chosen_py, fake_py)
            self.assertEqual(backends, full_ts)
            self.assertEqual(probed_ok, [fake_py])

            probed_fail: list[Path] = []

            def probe_fail(exe_path: Path):
                probed_fail.append(exe_path)
                return no_ts, "no tree-sitter"

            with mock.patch.dict(os.environ, dict(base_env, PYTHON=str(fake_py), DV_NO_VENV_AUTO="1"), clear=True), \
                 mock.patch.object(parity, "_probe_python_backends", side_effect=probe_fail):
                with self.assertRaises(RuntimeError) as ctx:
                    parity._resolve_python(None)
            self.assertIn(str(fake_py), str(ctx.exception))
            self.assertEqual(probed_fail, [fake_py])

            probed_explicit: list[Path] = []

            def probe_explicit(exe_path: Path):
                probed_explicit.append(exe_path)
                return no_ts, "no tree-sitter"

            with mock.patch.dict(os.environ, base_env, clear=True), \
                 mock.patch.object(parity, "_probe_python_backends", side_effect=probe_explicit):
                with self.assertRaises(RuntimeError) as ctx:
                    parity._resolve_python(str(fake_py))
            self.assertIn(str(fake_py), str(ctx.exception))
            self.assertEqual(probed_explicit, [fake_py])


if __name__ == "__main__":
    unittest.main()
