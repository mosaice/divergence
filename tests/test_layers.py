import os
import unittest

from tests.helpers import copy_tiny, FIXTURE

from divergence import config as config_mod
from divergence import layers as layers_mod
from divergence.log import QUIET


class LayerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.join(os.environ.get("TMPDIR", "/tmp"), "fw_layer_test")
        if os.path.isdir(self.tmp):
            import shutil
            shutil.rmtree(self.tmp)
        copy_tiny(self.tmp)
        self.cfg = config_mod.Config()
        self.ctx = layers_mod.LayerContext(self.tmp, os.path.join(self.tmp, "index.json"),
                                           self.cfg, os.path.join(self.tmp, ".out"), QUIET)

    def test_registry_order(self):
        self.assertEqual(layers_mod.names(), ["samename", "fieldset"])
        self.assertEqual(layers_mod.resolve("fieldset,samename"), ["samename", "fieldset"])
        self.assertEqual(layers_mod.resolve(""), ["samename", "fieldset"])
        with self.assertRaises(ValueError):
            layers_mod.resolve("nope")

    def test_samename(self):
        groups = layers_mod.run_layer("samename", self.ctx)
        self.assertEqual(len(groups), 1)
        g = groups[0]
        self.assertEqual(len(g["members"]), 3)
        self.assertTrue(g["evidence"].startswith("name:rowHeightPx"))
        self.assertEqual(g["score"], round(2.0 / 3, 4))
        self.assertIn("src/rules.ts:3-7:rowHeightPx", g["members"])

    def test_fieldset(self):
        groups = layers_mod.run_layer("fieldset", self.ctx)
        self.assertEqual(len(groups), 1)
        members = groups[0]["members"]
        self.assertIn("src/rules.ts:3-7:rowHeightPx", members)
        self.assertIn("src/panel.ts:3-7:rowHeightPx", members)
        self.assertNotIn("src/extra.ts:4-6:rowHeightPx", members)  # 只共享 1 个字段，不够 min_shared
        self.assertIn("fields:heightTwips,heightRule", groups[0]["evidence"])

    def test_kept_excludes_tests_and_outside(self):
        self.assertTrue(self.cfg.kept("packages/app/src/a.ts"))
        self.assertFalse(self.cfg.kept("packages/app/src/a.test.ts"))
        self.assertFalse(self.cfg.kept("packages/app/node_modules/x/index.ts"))
        self.assertFalse(self.cfg.kept("other/x.ts"))
        self.assertTrue(self.cfg.kept("scripts/gen.ts"))


if __name__ == "__main__":
    unittest.main()
