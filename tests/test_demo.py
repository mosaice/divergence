"""离线 demo 与 examples/shop 示例集自测（不需要 Node / SCIP / 模型端点 / 网络）。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.helpers import ROOT, SRC, dv

ENV = dict(os.environ, PYTHONPATH=SRC)


def _demo(*args):
    env = {k: v for k, v in ENV.items() if not k.startswith("AI_REVIEW_")}
    return subprocess.run([sys.executable, "-m", "divergence", "demo"] + list(args),
                          cwd=ROOT, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, universal_newlines=True)


class DemoTest(unittest.TestCase):
    def test_demo_runs_offline_and_reports_divergence(self):
        proc = _demo("--json", "--quiet")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertFalse(doc["kept"])
        self.assertIsNone(doc["dir"])
        self.assertEqual(doc["candidates"], 1)
        self.assertEqual(doc["scan"]["candidates"], 1)
        self.assertEqual(doc["scan"]["bundles"], 1)
        fork = doc["forks"][0]
        self.assertEqual(fork["state"], "要处理")
        self.assertEqual(fork["ai"]["verdict"], "fork")
        self.assertEqual(fork["ai"]["consistent"], "no")
        self.assertEqual(fork["ai"]["title"], "US 税率在三处实现里不一致")
        self.assertEqual([m.split(":")[0] for m in fork["members"]],
                         ["src/rules/cart.ts", "src/rules/checkout.ts",
                          "src/rules/invoice.ts"])
        self.assertIn("要处理", doc["report"])
        self.assertIn("差异:", doc["report"])
        caps = doc["capabilities"]
        self.assertTrue(caps["same_file_pair"])
        self.assertTrue(caps["literal_diff"])
        self.assertTrue(caps["hex_sci_literals"])
        self.assertTrue(caps["private_field_kept"])
        self.assertTrue(caps["regex_not_leaked"])
        self.assertTrue(caps["complete_link_no_chain"])
        self.assertTrue(caps["merge_truncated"])
        self.assertTrue(caps["omitted"])
        self.assertEqual(caps["name_sim_candidates"], 3)
        self.assertIn("name_sim:tokens:calc", caps["name_sim_tokens"])
        self.assertIn("name_sim:tokens:local", caps["name_sim_tokens"])
        # 示例目录保持原样（没有在 examples 里留下工作目录）
        self.assertFalse(os.path.exists(os.path.join(ROOT, "examples", "shop",
                                                     ".divergence")))

    def test_demo_keep_and_continue(self):
        tmp = tempfile.mkdtemp(prefix="dv_demo_test_")
        try:
            work = os.path.join(tmp, "demo")
            proc = _demo("--json", "--quiet", "--keep", work)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            doc = json.loads(proc.stdout)
            self.assertTrue(doc["kept"])
            self.assertEqual(doc["dir"], work)
            self.assertTrue(os.path.isdir(os.path.join(work, ".divergence")))
            self.assertTrue(os.path.isfile(os.path.join(work, "src", "rules",
                                                        "cart.ts")))
            # 保留的目录可以继续用其它命令看结果
            p = dv(work, "report", "--format", "json")
            self.assertEqual(p.returncode, 1, p.stderr)     # 有「要处理」
            rep = json.loads(p.stdout)
            self.assertEqual(rep["forks"][0]["state"], "要处理")
            p = dv(work, "config", "show", "--json")
            self.assertEqual(p.returncode, 0, p.stderr)
            # 非空目录拒绝覆盖
            proc2 = _demo("--quiet", "--keep", work)
            self.assertEqual(proc2.returncode, 2)
            self.assertIn("必须不存在或为空", proc2.stderr)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_demo_text_output(self):
        proc = _demo("--quiet")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("examples/shop", proc.stdout)
        self.assertIn("候选 1 组", proc.stdout)
        self.assertIn("状态：要处理", proc.stdout)
        self.assertIn("US 税率在三处实现里不一致", proc.stdout)
        self.assertIn("v2 能力边界", proc.stdout)
        self.assertIn("complete-link 不串链=True", proc.stdout)
        self.assertIn("临时目录已清理", proc.stdout)

    def test_shop_bench_baseline(self):
        shop = os.path.join(ROOT, "examples", "shop")
        p = dv(shop, "bench", "--repo", shop, "--index", os.path.join(shop, "scip.json"),
               "--json", "--quiet")
        self.assertEqual(p.returncode, 0, p.stderr)
        report = json.loads(p.stdout)
        self.assertEqual(report["recall"]["fieldset@4"]["by_variant"],
                         {"copy": 1.0, "rename": 1.0, "rename_fields": 1.0,
                          "const_change": 1.0, "rename_fields_const": 1.0})
        self.assertEqual(report["recall"]["samename@1"]["by_variant"],
                         {"copy": 1.0, "rename": 0.0, "rename_fields": 0.0,
                          "const_change": 0.0, "rename_fields_const": 0.0})
        self.assertEqual(report["clone_units"], 4)


if __name__ == "__main__":
    unittest.main()
