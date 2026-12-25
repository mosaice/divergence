"""规则编号 ↔ 执行点一致性（docs/workflow.md「规则编号与执行点」）。

AGENTS.md「必须守的不变量」里每条规则带编号 `INV-n` 与执行点标签
`[hook]`（pre-commit 跑）/`[ci]`（scripts/ci.sh 跑）/`[review]`（AI/人工评审看）/
`[human]`（流程约定）。本测试保证：
  1. AGENTS.md 里的 INV 与 REGISTRY 一一对应（不许多、不许漏、不许重复）；
  2. 标了 [hook]/[ci] 的规则必须有真实存在的测试方法；
  3. 标了 [hook] 的测试必须真的由 .githooks/pre-commit 运行（否则标签是假的）。
改规则 = 改 AGENTS.md + 这里 + 对应测试，并在提交信息里写原因。
"""
import ast
import importlib
import inspect
import os
import re
import textwrap
import unittest

from tests.helpers import ROOT

INV_LINE = re.compile(
    r"^\s*-\s+\*\*(INV-\d+)\*\*((?:\s*\[(?:hook|ci|review|human)\])+)\s*(.+)$")
TAG = re.compile(r"\[(hook|ci|review|human)\]")

# INV 编号 -> 执行它的测试 id（模块.类.方法）
REGISTRY = {
    "INV-1": ["tests.test_judge.StateTest.test_ai_only",
              "tests.test_judge.StateTest.test_human_overrides_ai"],
    "INV-2": ["tests.test_bundle.BundleTest.test_render_header_and_markers",
              "tests.test_bundle.BundleTest.test_filename_by_key_and_types"],
    "INV-3": ["tests.test_store_diff.StoreDiffTest.test_stale_ai_verdict_wrong_sha",
              "tests.test_store_diff.StoreDiffTest.test_human_feedback_only_matches_by_key",
              "tests.test_store_diff.StoreDiffTest.test_verdict_survives_cid_shuffle"],
    "INV-4": ["tests.test_store_diff.StoreDiffTest.test_snapshot_requires_scan_and_matching_head",
              "tests.test_store_diff.StoreDiffTest."
              "test_snapshot_meta_records_versions_algorithms_fingerprint",
              "tests.test_store_diff.StoreDiffTest.test_resolve_snapshot_order_and_errors"],
    "INV-5": ["tests.test_architecture.SingleSourceTest.test_protocol_constants_defined_once"],
    "INV-6": ["tests.test_cli.CliTest.test_verdict_makes_report_fail_and_unrelated_passes",
              "tests.test_cli.CliTest.test_scan_errors",
              "tests.test_cli.CliTest.test_doctor_missing_and_ready",
              "tests.test_cli.CliTest.test_judge_fails_after_invalid_replies"],
    "INV-7": ["tests.test_cli.CliTest.test_readonly_commands_create_no_workdir"],
    "INV-8": ["tests.test_cli.CliTest.test_algorithm_contract_and_runtime_errors_become_exit2"],
    "INV-11": ["tests.test_guardrails.GateTierTest.test_capability_tests_guard"],
    "INV-12": ["tests.test_ast_engine.AstEngineGoldenVectorTest.test_parse_functions_golden_ts_and_py",
               "tests.test_ast_engine.AstEngineGoldenVectorTest.test_extract_function_golden",
               "tests.test_guardrails.GateTierTest.test_parity_paths_and_capability_guards",
               "tests.test_guardrails.GateTierTest.test_ast_missing_behavior_fast_and_deep"],
}

HOOK_MODULES = ("tests.test_architecture", "tests.test_guardrails", "tests.test_invariants")


def _parse_agents_md():
    path = os.path.join(ROOT, "AGENTS.md")
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    rules = {}
    duplicates = []
    for line in lines:
        m = INV_LINE.match(line)
        if not m:
            continue
        inv, tag_blob, _text = m.group(1), m.group(2), m.group(3)
        if inv in rules:
            duplicates.append(inv)
            continue
        rules[inv] = set(TAG.findall(tag_blob))
    return rules, duplicates


def _resolve(test_id):
    parts = test_id.split(".")
    if len(parts) < 3:
        return None
    module = importlib.import_module(".".join(parts[:-2]))
    obj = module
    for attr in parts[-2:]:
        obj = getattr(obj, attr, None)
        if obj is None:
            return None
    return obj


def _has_assertions(fn):
    """登记的测试方法体里必须至少有一条断言（ast.Assert 或 self.assert*）。"""
    try:
        src = inspect.getsource(fn)
    except (OSError, TypeError):
        return False
    tree = ast.parse(textwrap.dedent(src))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert):
            return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr.startswith("assert"):
            return True
    return False


class InvariantTraceabilityTest(unittest.TestCase):
    def setUp(self):
        self.rules, self.duplicates = _parse_agents_md()

    def test_invariants_are_numbered_and_unique(self):
        self.assertTrue(self.rules, "AGENTS.md 里没有找到任何 INV-n 规则行")
        self.assertEqual(self.duplicates, [], "INV 编号重复：%s" % self.duplicates)
        for inv, tags in self.rules.items():
            self.assertTrue(tags, "%s 没有执行点标签" % inv)

    def test_enforced_invariants_have_registry_entries(self):
        enforced = {inv for inv, tags in self.rules.items() if tags & {"hook", "ci"}}
        self.assertEqual(sorted(set(REGISTRY) - set(self.rules)), [],
                         "REGISTRY 里有 AGENTS.md 不存在的 INV")
        self.assertEqual(sorted(enforced - set(REGISTRY)), [],
                         "标了 [hook]/[ci] 但 REGISTRY 里没有测试：%s"
                         % sorted(enforced - set(REGISTRY)))
        for inv, test_ids in REGISTRY.items():
            self.assertTrue(test_ids, "%s 的测试列表为空" % inv)
            self.assertTrue(self.rules[inv] & {"hook", "ci"},
                            "%s 登记了测试但 AGENTS.md 没标 [hook]/[ci]" % inv)

    def test_registered_tests_exist(self):
        for inv, test_ids in REGISTRY.items():
            for test_id in test_ids:
                self.assertIsNotNone(_resolve(test_id),
                                     "%s 指向的测试不存在：%s" % (inv, test_id))

    def test_registered_tests_have_assertions(self):
        for inv, test_ids in REGISTRY.items():
            for test_id in test_ids:
                fn = _resolve(test_id)
                self.assertTrue(callable(fn), "%s 指向的不是测试方法：%s" % (inv, test_id))
                self.assertTrue(_has_assertions(fn),
                                "%s 登记的测试没有任何断言：%s" % (inv, test_id))

    def test_hook_tagged_tests_really_run_in_pre_commit(self):
        with open(os.path.join(ROOT, ".githooks", "pre-commit"), encoding="utf-8") as fh:
            hook = fh.read()
        for inv, tags in self.rules.items():
            if "hook" not in tags:
                continue
            test_ids = REGISTRY.get(inv, [])
            self.assertTrue(test_ids, "%s 标了 [hook] 但没有测试" % inv)
            for test_id in test_ids:
                module = ".".join(test_id.split(".")[:-2])
                self.assertIn(module, HOOK_MODULES,
                              "%s 的测试 %s 不在 pre-commit 运行的模块里" % (inv, test_id))
                self.assertIn(module, hook,
                              "pre-commit 没有运行 %s（%s 标了 [hook]）" % (module, inv))

    def test_every_invariant_has_an_enforcement_point(self):
        allowed = {"hook", "ci", "review", "human"}
        for inv, tags in self.rules.items():
            self.assertTrue(tags <= allowed, "%s 有未知执行点：%s" % (inv, tags - allowed))


if __name__ == "__main__":
    unittest.main()
