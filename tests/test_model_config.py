import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from tests.helpers import SRC  # noqa: F401

from divergence import config as config_mod
from divergence import model
from divergence.config import Config


class ModelTest(unittest.TestCase):
    def test_parse_member_variants(self):
        self.assertEqual(model.parse_member("src/a.ts:3-7:f"), ("src/a.ts", 3, 7, "f"))
        self.assertEqual(model.parse_member("src/a.ts:9:f"), ("src/a.ts", 9, 9, "f"))
        # 范围非法/缺失：不抛错，退回安全默认值
        self.assertEqual(model.parse_member("src/a.ts:x-y:f"), ("src/a.ts", 1, 1, "f"))
        self.assertEqual(model.parse_member("src/a.ts:3-:f"), ("src/a.ts", 3, 3, "f"))
        self.assertEqual(model.parse_member("noseparator"), ("", 1, 1, "noseparator"))

    def test_member_key_ignores_lines(self):
        self.assertEqual(model.member_key("src/a.ts:1-2:f"), ("src/a.ts", "f"))
        self.assertEqual(model.member_key("src/a.ts:99-100:f"),
                         model.member_key("src/a.ts:1-2:f"))

    def test_group_key_stable_and_order_free(self):
        k1 = model.group_key(["src/a.ts:1-2:f", "src/b.ts:3-4:f"])
        k2 = model.group_key(["src/b.ts:30-40:f", "src/a.ts:2-3:f"])
        self.assertEqual(k1, k2)
        self.assertEqual(len(k1), 16)
        self.assertNotEqual(k1, model.group_key(["src/a.ts:1-2:f", "src/c.ts:1-2:f"]))

    def test_overlap_ratio(self):
        self.assertEqual(model.overlap_ratio(set(), {"x"}), 0.0)
        self.assertEqual(model.overlap_ratio({"x"}, {"y"}), 0.0)
        self.assertEqual(model.overlap_ratio({"x", "y"}, {"y", "z"}), 0.5)
        self.assertEqual(model.overlap_ratio({"x"}, {"x", "y"}), 1.0)

    def test_cid_of(self):
        self.assertEqual(model.cid_of(1), "c001")
        self.assertEqual(model.cid_of(12), "c012")


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dv_cfg_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_defaults_are_complete(self):
        cfg = Config()
        self.assertEqual(cfg.get("layers"), ["samename", "fieldset"])
        self.assertEqual(cfg.get("index.profile"), "ts")
        self.assertEqual(cfg.get("judge.api_key_env"), "OPENAI_API_KEY")
        self.assertIsNone(cfg.get("no.such.key", None))
        self.assertEqual(cfg.get("no.such.key", "d"), "d")

    def test_kept_rules(self):
        cfg = Config()
        self.assertTrue(cfg.kept("src/a.ts"))
        self.assertTrue(cfg.kept("packages/x/src/a.ts"))
        self.assertTrue(cfg.kept("scripts/gen.ts"))
        for bad in ("src/a.test.ts", "src/a.spec.ts", "src/__tests__/a.ts", "src/a.d.ts",
                    "node_modules/a/src/x.ts", "src/dist/x.ts", "other/x.ts"):
            self.assertFalse(cfg.kept(bad), bad)

    def test_load_explicit_and_errors(self):
        path = os.path.join(self.tmp, "cfg.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"layers": ["samename"]}, fh)
        cfg = config_mod.load(self.tmp, path)
        self.assertEqual(cfg.get("layers"), ["samename"])
        self.assertEqual(cfg.path, os.path.abspath(path))
        with self.assertRaises(config_mod.ConfigError):
            config_mod.load(self.tmp, os.path.join(self.tmp, "nope.json"))
        bad = os.path.join(self.tmp, "bad.json")
        with open(bad, "w", encoding="utf-8") as fh:
            fh.write("{not json")
        with self.assertRaises(config_mod.ConfigError):
            config_mod.load(self.tmp, bad)

    def test_repo_config_autoload(self):
        repo = os.path.join(self.tmp, "repo")
        os.makedirs(repo)
        with open(os.path.join(repo, "divergence.json"), "w", encoding="utf-8") as fh:
            json.dump({"bundle": {"types": False}}, fh)
        cfg = config_mod.load(repo)
        self.assertIs(cfg.get("bundle.types"), False)

    def test_bad_regex_is_config_error(self):
        with self.assertRaises(config_mod.ConfigError):
            Config({"index": {"exclude": ["("]}})

    def test_with_overrides_does_not_mutate(self):
        cfg = Config()
        cfg2 = cfg.with_overrides({"index": {"exclude": ["forbidden"]}, "layers": ["samename"]})
        self.assertTrue(cfg.kept("packages/src/forbidden.ts"))
        self.assertFalse(cfg2.kept("packages/src/forbidden.ts"))
        self.assertEqual(cfg.get("layers"), ["samename", "fieldset"])
        self.assertEqual(cfg2.get("layers"), ["samename"])
        self.assertEqual(cfg2.get("index.include"), cfg.get("index.include"))

    def test_toolchain_from_config_and_env(self):
        cfg = Config({"adapter": {"toolchain": "~/tc"}})
        self.assertTrue(cfg.toolchain.endswith(os.path.join("tc")))
        env = cfg.env()
        parts = env["PATH"].split(os.pathsep)
        self.assertIn(os.path.join(cfg.toolchain, "bin"), parts)
        self.assertIn(os.path.join(cfg.toolchain, "node", "node_modules", ".bin"), parts)
        with mock.patch.dict(os.environ, {"DIVERGENCE_TOOLCHAIN": "/tmp/dv-tc-env"}):
            cfg2 = Config()
            self.assertEqual(cfg2.toolchain, "/tmp/dv-tc-env")
        with mock.patch.dict(os.environ, {"DIVERGENCE_TOOLCHAIN": "", "DV_TOOLCHAIN": "/tmp/dv-tc2"}):
            self.assertEqual(Config().toolchain, "/tmp/dv-tc2")

    def test_judge_key_reads_env(self):
        cfg = Config()
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}, clear=False):
            self.assertEqual(cfg.judge_key(), "sk-test")
        cfg2 = Config({"judge": {"api_key_env": "MY_KEY"}})
        with mock.patch.dict(os.environ, {"MY_KEY": "sk-2"}, clear=False):
            self.assertEqual(cfg2.judge_key(), "sk-2")
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(cfg.judge_key(), "")


if __name__ == "__main__":
    unittest.main()
