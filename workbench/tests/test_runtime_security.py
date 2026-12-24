"""PR 2 运行时安全与状态一致性回归测试。"""
import os
import shutil
import tempfile
import unittest
from unittest import mock

from divergence import config as config_mod
from divergence import diff as diff_mod
from divergence import files, store
from divergence import layout as layout_mod
from divergence.jsonio import write_json
from divergence.judge import provider as judge_provider
from divergence.judge import run as judge_run
from divergence.protocol import VERSIONS

from tests.helpers import SRC  # noqa: F401


class RuntimeSecurityTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dv_sec_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_files_read_lines_blocks_traversal_and_allows_normal(self):
        repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(repo, "src"))
        with open(os.path.join(repo, "src", "ok.ts"), "w", encoding="utf-8") as fh:
            fh.write("const a = 1;\n")
        with open(os.path.join(self.tmp, "secret.txt"), "w", encoding="utf-8") as fh:
            fh.write("TOP_SECRET\n")
        self.assertEqual(files.read_lines(repo, "src/ok.ts"), ["const a = 1;"])
        self.assertIsNone(files.read_lines(repo, "../secret.txt"))
        self.assertIsNone(files.read_lines(repo, os.path.join(self.tmp, "secret.txt")))

    def test_config_kept_blocks_traversal_but_allows_double_dots_in_filename(self):
        cfg = config_mod.Config()
        self.assertTrue(cfg.kept("src/foo..bar.ts"))
        self.assertFalse(cfg.kept("src/../../etc/passwd"))
        self.assertFalse(cfg.kept("/etc/passwd"))

    def test_config_env_strips_secrets(self):
        cfg = config_mod.Config({"judge": {"api_key_env": "MY_CUSTOM_LLM_KEY"}})
        with mock.patch.dict(os.environ, {
            "OPENAI_API_KEY": "sk-1",
            "MY_CUSTOM_LLM_KEY": "sk-2",
            "GITHUB_TOKEN": "ghp-1",
            "SAFE_VAR": "ok",
        }, clear=False):
            env = cfg.env()
        self.assertNotIn("OPENAI_API_KEY", env)
        self.assertNotIn("MY_CUSTOM_LLM_KEY", env)
        self.assertNotIn("GITHUB_TOKEN", env)
        self.assertEqual(env.get("SAFE_VAR"), "ok")

    def test_config_rejects_non_dict_root(self):
        with self.assertRaises(config_mod.ConfigError):
            config_mod.Config(["not", "a", "dict"])

    def test_layout_rejects_traversal_segments(self):
        lay = layout_mod.Layout(self.tmp)
        for bad in ("../evil", "a/b", "a\\b", "", "."):
            with self.assertRaises(ValueError):
                lay.bundle_path(bad)
            with self.assertRaises(ValueError):
                lay.verdict_path(bad)
            with self.assertRaises(ValueError):
                lay.layer_dir(bad)
            with self.assertRaises(ValueError):
                lay.snapshot_dir(bad)
        # layer_dir 不隐式创建目录
        self.assertFalse(os.path.exists(lay.layer_dir("fieldset@4")))

    def test_judge_plan_rejudges_on_prompt_sha_or_version_mismatch(self):
        lay = layout_mod.Layout(self.tmp)
        lay.ensure()
        cand = {"cid": "c001", "key": "k1", "members": ["src/a.ts:1-2:f"]}
        write_json(lay.bundles_json, {"k1": "sha_bundle"})
        write_json(lay.verdict_path("k1"), {
            "key": "k1", "bundle_sha": "sha_bundle",
            "prompt_sha": "old_prompt_sha",
            "versions": {"judge": VERSIONS["judge"]},
        })
        todo, skipped, _missing = judge_run.plan(lay, [cand])
        self.assertEqual(len(todo), 1)
        self.assertEqual(skipped, 0)

        write_json(lay.verdict_path("k1"), {
            "key": "k1", "bundle_sha": "sha_bundle",
            "prompt_sha": judge_provider.prompt_sha(),
            "versions": {"judge": VERSIONS["judge"] - 1},
        })
        todo, skipped, _missing = judge_run.plan(lay, [cand])
        self.assertEqual(len(todo), 1)
        self.assertEqual(skipped, 0)

        write_json(lay.verdict_path("k1"), {
            "key": "k1", "bundle_sha": "sha_bundle",
            "prompt_sha": judge_provider.prompt_sha(),
            "versions": {"judge": VERSIONS["judge"]},
        })
        todo, skipped, _missing = judge_run.plan(lay, [cand])
        self.assertEqual(len(todo), 0)
        self.assertEqual(skipped, 1)

    def test_store_commit_info_honors_ref(self):
        repo = os.path.join(self.tmp, "gitrepo")
        os.makedirs(repo)
        store.git(repo, "init", "-q")
        store.git(repo, "config", "user.email", "t@t")
        store.git(repo, "config", "user.name", "t")
        with open(os.path.join(repo, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("1\n")
        store.git(repo, "add", "a.txt")
        store.git(repo, "commit", "-qm", "first")
        first_sha = store.git(repo, "rev-parse", "HEAD")[1]
        with open(os.path.join(repo, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("2\n")
        store.git(repo, "add", "a.txt")
        store.git(repo, "commit", "-qm", "second")
        info = store.commit_info(repo, ref="HEAD~1")
        assert info is not None
        self.assertEqual(info["sha"], first_sha)
        self.assertEqual(info["subject"], "first")

    def test_diff_comparability_reports_both_impl_sha_and_params(self):
        base = {
            "versions": dict(VERSIONS),
            "adapter": "prebuilt",
            "fingerprint": "f1",
            "algorithms": {
                "layers": [{"name": "fieldset", "version": 4,
                            "params": {"top": 2000}, "impl_sha": "aaa"}],
                "merge": {"name": "overlap", "version": 5, "params": {}, "impl_sha": "m1"},
            },
        }
        other = {
            "versions": dict(VERSIONS),
            "adapter": "prebuilt",
            "fingerprint": "f2",
            "algorithms": {
                "layers": [{"name": "fieldset", "version": 4,
                            "params": {"top": 5000}, "impl_sha": "bbb"}],
                "merge": {"name": "overlap", "version": 5, "params": {}, "impl_sha": "m1"},
            },
        }
        ok, notes = diff_mod.comparability(base, other)
        self.assertFalse(ok)
        joined = "\n".join(notes)
        self.assertIn("impl_sha", joined)
        self.assertIn("参数不同", joined)


if __name__ == "__main__":
    unittest.main()
