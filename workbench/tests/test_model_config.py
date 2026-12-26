import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from divergence import algorithms, model, params, settings
from divergence import config as config_mod
from divergence.config import Config
from divergence.params import ParamError, Spec
from divergence.profiles import ProfileError

from tests.helpers import SRC  # noqa: F401


class ModelTest(unittest.TestCase):
    def test_parse_member_variants(self):
        self.assertEqual(model.parse_member("src/a.ts:3-7:f"), ("src/a.ts", 3, 7, "f"))
        self.assertEqual(model.parse_member("src/a.ts:9:f"), ("src/a.ts", 9, 9, "f"))
        self.assertEqual(model.parse_member("src/a.ts:x-y:f"), ("src/a.ts", 1, 1, "f"))
        self.assertEqual(model.parse_member("src/a.ts:3-:f"), ("src/a.ts", 3, 3, "f"))
        self.assertEqual(model.parse_member("noseparator"), ("", 1, 1, "noseparator"))

    def test_format_member_roundtrip(self):
        m = model.format_member("src/a.ts", 3, 7, "f")
        self.assertEqual(m, "src/a.ts:3-7:f")
        self.assertEqual(model.parse_member(m), ("src/a.ts", 3, 7, "f"))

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


class ParamsTest(unittest.TestCase):
    def test_spec_checks(self):
        self.assertEqual(Spec(int, 2, min=1).check(3, "k"), 3)
        with self.assertRaises(ParamError):
            Spec(int, 2, min=1).check(0, "k")
        with self.assertRaises(ParamError):
            Spec(int, 2).check(True, "k")
        with self.assertRaises(ParamError):
            Spec(int, 2).check("3", "k")
        with self.assertRaises(ParamError):
            Spec(float, 0.5, max=1.0).check(1.5, "k")
        self.assertEqual(Spec(float, 0.5).check(1, "k"), 1.0)
        with self.assertRaises(ParamError):
            Spec(bool, True).check(1, "k")
        with self.assertRaises(ParamError):
            Spec(str, "a", choices=("a", "b")).check("c", "k")

    def test_resolve(self):
        specs = {"a": Spec(int, 1), "b": Spec(float, 2.5)}
        self.assertEqual(params.resolve(specs, None, "t"), {"a": 1, "b": 2.5})
        self.assertEqual(params.resolve(specs, {"b": 3}, "t"), {"a": 1, "b": 3.0})
        with self.assertRaises(ParamError) as ctx:
            params.resolve(specs, {"nope": 1}, "t")
        self.assertIn("未知参数", str(ctx.exception))
        self.assertIn("a", str(ctx.exception))
        with self.assertRaises(ParamError):
            params.resolve(specs, ["a"], "t")

    def test_canonical_stable(self):
        self.assertEqual(params.canonical({"b": 1, "a": 2}), params.canonical({"a": 2, "b": 1}))
        self.assertEqual(params.canonical({}), "{}")

    def test_describe(self):
        d = params.describe({"x": Spec(int, 3, min=1, max=9, doc="说明")})
        self.assertEqual(d["x"]["default"], 3)
        self.assertEqual(d["x"]["type"], "int")
        self.assertEqual(d["x"]["min"], 1)
        self.assertEqual(d["x"]["doc"], "说明")


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dv_cfg_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_defaults_have_no_algorithm_params(self):
        cfg = Config()
        self.assertEqual(cfg.get("layers"), [{"name": "samename"}, {"name": "fieldset"}])
        self.assertEqual(cfg.get("merge"), {"name": "overlap"})
        self.assertEqual(cfg.get("bundle"), {})       # bundle 默认在 bundle.PARAMS
        self.assertEqual(cfg.get("judge.retries"), 1)
        self.assertEqual(cfg.get("adapter.node_heap_mb"), 8192)
        self.assertIsNone(cfg.get("fieldset"))        # 不存在全局算法参数节
        self.assertEqual(cfg.get("index.profile"), "auto")
        self.assertIsNone(cfg.get("no.such.key", None))

    def test_kept_rules(self):
        cfg = Config()
        self.assertEqual(cfg.get("index.include"), [])
        self.assertTrue(cfg.kept("src/a.ts"))
        self.assertTrue(cfg.kept("packages/x/src/a.ts"))
        self.assertTrue(cfg.kept("scripts/gen.ts"))
        self.assertTrue(cfg.kept("app/x.ts"))
        for bad in ("src/a.test.ts", "src/a.spec.ts", "src/__tests__/a.ts", "src/a.d.ts",
                    "node_modules/a/src/x.ts", "src/dist/x.ts", "build/out.js",
                    "vendor/a.rs", "pkg/test_auth.py", "pkg/auth_test.go", "pkg/__pycache__/a.py"):
            self.assertFalse(cfg.kept(bad), bad)
        scoped = Config({"index": {"include": ["src/"]}})
        self.assertTrue(scoped.kept("src/a.ts"))
        self.assertFalse(scoped.kept("other/x.ts"))

    def test_load_explicit_and_errors(self):
        path = os.path.join(self.tmp, "cfg.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"layers": [{"name": "samename"}]}, fh)
        cfg = config_mod.load(self.tmp, path)
        self.assertEqual(cfg.get("layers"), [{"name": "samename"}])
        self.assertEqual(cfg.path, os.path.abspath(path))
        with self.assertRaises(config_mod.ConfigError):
            config_mod.load(self.tmp, os.path.join(self.tmp, "nope.json"))
        bad = os.path.join(self.tmp, "bad.json")
        with open(bad, "w", encoding="utf-8") as fh:
            fh.write("{not json")
        with self.assertRaises(config_mod.ConfigError):
            config_mod.load(self.tmp, bad)

    def test_repo_config_autoload_and_env(self):
        repo = os.path.join(self.tmp, "repo")
        os.makedirs(repo)
        with open(os.path.join(repo, "divergence.json"), "w", encoding="utf-8") as fh:
            json.dump({"bundle": {"types": False}}, fh)
        cfg = config_mod.load(repo)
        self.assertIs(cfg.get("bundle.types"), False)
        other = os.path.join(self.tmp, "other.json")
        with open(other, "w", encoding="utf-8") as fh:
            json.dump({"bundle": {"context": 3}}, fh)
        with mock.patch.dict(os.environ, {"DIVERGENCE_CONFIG": other}):
            cfg2 = config_mod.load(repo)
            self.assertEqual(cfg2.get("bundle.context"), 3)

    def test_bad_regex_is_config_error(self):
        with self.assertRaises(config_mod.ConfigError):
            Config({"index": {"exclude": ["("]}})

    def test_index_types_are_validated(self):
        for bad in ({"include": "src/"}, {"include": [1]}, {"exclude": "x"},
                    {"exclude": [1]}, {"profile": 1}):
            with self.assertRaises(config_mod.ConfigError, msg=str(bad)):
                Config({"index": bad})

    def test_with_overrides_does_not_mutate(self):
        cfg = Config()
        cfg2 = cfg.with_overrides({"index": {"exclude": ["forbidden"]},
                                   "layers": [{"name": "fieldset"}]})
        self.assertTrue(cfg.kept("packages/src/forbidden.ts"))
        self.assertFalse(cfg2.kept("packages/src/forbidden.ts"))
        self.assertEqual(cfg.get("layers"),
                         [{"name": "samename"}, {"name": "fieldset"}])
        self.assertEqual(cfg2.get("layers"), [{"name": "fieldset"}])
        self.assertEqual(cfg2.get("index.include"), cfg.get("index.include"))

    def test_toolchain_from_config_and_env(self):
        cfg = Config({"adapter": {"toolchain": "~/tc"}})
        self.assertTrue(cfg.toolchain.endswith(os.path.join("tc")))
        parts = cfg.env()["PATH"].split(os.pathsep)
        self.assertIn(os.path.join(cfg.toolchain, "bin"), parts)
        self.assertIn(os.path.join(cfg.toolchain, "node", "node_modules", ".bin"), parts)
        with mock.patch.dict(os.environ, {"DIVERGENCE_TOOLCHAIN": "/tmp/dv-tc-env"}):
            self.assertEqual(Config().toolchain, "/tmp/dv-tc-env")
        with mock.patch.dict(os.environ, {"DIVERGENCE_TOOLCHAIN": "", "DV_TOOLCHAIN": "/tmp/dv-tc2"}):
            self.assertEqual(Config().toolchain, "/tmp/dv-tc2")

    def test_judge_key_reads_env(self):
        cfg = Config()
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}, clear=False):
            self.assertEqual(cfg.judge_key(), "sk-test")
        cfg2 = Config({"judge": {"api_key_env": "MY_KEY"}})
        with mock.patch.dict(os.environ, {"MY_KEY": "sk-2"}, clear=False):
            self.assertEqual(cfg2.judge_key(), "sk-2")


class SettingsTest(unittest.TestCase):
    def test_resolve_defaults(self):
        st = settings.resolve(Config())
        self.assertEqual([r.label for r in st.layers], ["samename@1", "fieldset@8"])
        self.assertEqual(st.merge.label, "overlap@8")
        self.assertEqual(st.bundle_params["context"], 15)
        self.assertEqual(st.profile_name, "auto")
        self.assertEqual(len(st.fingerprint), 12)
        meta = st.algorithms_meta()
        self.assertEqual(len(meta["layers"]), 2)
        self.assertEqual(meta["layers"][0]["name"], "samename")
        self.assertEqual(len(meta["layers"][0]["impl_sha"]), 12)
        self.assertEqual(meta["merge"]["name"], "overlap")

    def test_fingerprint_tracks_identity_only(self):
        base = settings.resolve(Config()).fingerprint
        # 参数变了 -> 变
        self.assertNotEqual(base, settings.resolve(Config({"layers": [
            {"name": "fieldset", "params": {"top": 10}}]})).fingerprint)
        # 版本/算法变了 -> 变
        self.assertNotEqual(base, settings.resolve(Config({"layers": [
            {"name": "samename"}]})).fingerprint)
        self.assertNotEqual(base, settings.resolve(Config({"merge": {
            "name": "overlap", "params": {"max_members": 5}}})).fingerprint)
        self.assertNotEqual(base, settings.resolve(Config({"bundle": {
            "context": 3}})).fingerprint)
        # 运营旋钮不算口径：limit / judge 并发
        same1 = settings.resolve(Config({"bundle": {"limit": 2}})).fingerprint
        self.assertEqual(base, same1)
        same2 = settings.resolve(Config({"judge": {"parallel": 9}})).fingerprint
        self.assertEqual(base, same2)

    def test_unknown_profile_optional_when_types_off(self):
        cfg = Config({"index": {"profile": "python"}, "bundle": {"types": False}})
        st = settings.resolve(cfg)
        self.assertIsNone(st.profile)                 # 关掉类型节就不需要档案
        self.assertEqual(st.public(cfg)["index"]["profile"], "python")
        with self.assertRaises(ProfileError):
            settings.resolve(Config({"index": {"profile": "python"}}))

    def test_operational_knobs_are_validated(self):
        bad = [
            {"judge": {"parallel": 0}},
            {"judge": {"parallel": "4"}},
            {"judge": {"timeout_sec": 0}},
            {"judge": {"timeout_sec": "x"}},
            {"judge": {"retries": -1}},
            {"judge": {"endpoint": 5}},
            {"adapter": {"node_heap_mb": 0}},
            {"adapter": {"node_heap_mb": True}},
            {"adapter": {"name": 1}},
        ]
        for over in bad:
            with self.assertRaises(ParamError, msg=str(over)):
                settings.resolve(Config(over))

    def test_public_adapter_shows_effective_prebuilt(self):
        cfg = Config({"adapter": {"path": "index.scip"}})
        pub = settings.resolve(cfg).public(cfg)
        self.assertEqual(pub["adapter"]["name"], "prebuilt")
        self.assertEqual(pub["adapter"]["configured_name"], "auto")

    def test_settings_errors(self):
        with self.assertRaises(settings.SettingsError):
            settings.resolve(Config({"layers": []}))
        with self.assertRaises(settings.SettingsError):
            settings.resolve(Config({"layers": [{"name": "samename"}], "merge": "overlap"}))
        with self.assertRaises(ParamError):
            settings.resolve(Config({"bundle": {"nope": 1}}))
        with self.assertRaises(ProfileError):
            settings.resolve(Config({"index": {"profile": "cobol"}}))
        with self.assertRaises(algorithms.AlgorithmError):
            settings.resolve(Config({"layers": [{"name": "nope"}]}))

    def test_public_reports_value_sources(self):
        cfg = Config({"layers": [{"name": "fieldset", "params": {"top": 50}}],
                      "bundle": {"context": 7}})
        pub = settings.resolve(cfg).public(cfg)
        layer = pub["layers"][0]
        self.assertEqual(layer["params"]["top"], 50)
        self.assertEqual(layer["param_sources"]["top"], "config")
        self.assertEqual(layer["param_sources"]["min_shared"], "default")
        self.assertEqual(pub["bundle"]["params"]["context"], 7)
        self.assertEqual(pub["bundle"]["param_sources"]["context"], "config")
        self.assertEqual(pub["merge"]["param_sources"]["max_members"], "default")
        self.assertEqual(pub["versions"]["candidates"], 2)
        self.assertIn("fingerprint", pub)


if __name__ == "__main__":
    unittest.main()
