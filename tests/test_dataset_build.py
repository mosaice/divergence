import gzip
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.helpers import ROOT

SCRIPT = os.path.join(ROOT, "scripts", "dataset_build.py")


def _run(cmd, cwd, env=None):
    return subprocess.run(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, universal_newlines=True)


def _git(repo, *args, env=None):
    p = _run(["git"] + list(args), repo, env=env)
    if p.returncode != 0:
        raise AssertionError("git %s failed: %s" % (" ".join(args), p.stderr))
    return p.stdout.strip()


def _commit(repo, msg, date):
    env = dict(os.environ)
    env.update({"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date})
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", msg, env=env)
    return _git(repo, "rev-parse", "HEAD")


class DatasetBuildTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dv_dataset_")
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, "src"))
        _git(self.repo, "init", "-q")
        _git(self.repo, "config", "user.email", "t@example.com")
        _git(self.repo, "config", "user.name", "tester")
        with open(os.path.join(self.repo, "AGENTS.md"), "w") as fh:
            fh.write("rules\n")
        with open(os.path.join(self.repo, "src", "a.py"), "w") as fh:
            fh.write("def f():\n    return 0.13\n")
        with open(os.path.join(self.repo, "src", "b.py"), "w") as fh:
            fh.write("def g():\n    return 0.15\n")
        self.human_sha = _commit(self.repo, "init human", "2024-01-10T10:00:00+00:00")
        with open(os.path.join(self.repo, "src", "a.py"), "a") as fh:
            fh.write("def f2():\n    return 0.2\n")
        self.ai_sha = _commit(
            self.repo, "add f2\n\nCo-authored-by: Copilot <175728472+Copilot@users.noreply.github.com>",
            "2024-03-15T10:00:00+00:00")
        with open(os.path.join(self.repo, "src", "c.py"), "w") as fh:
            fh.write("def h():\n    return 1\n")
        _commit(self.repo, "add h\n\nGenerated with [Claude Code](https://claude.com/claude-code)",
                "2024-08-20T10:00:00+00:00")
        _git(self.repo, "branch", "copilot/test-branch")
        snap = os.path.join(self.repo, ".divergence", "snapshots", "20240820-abc123")
        os.makedirs(snap)
        with open(os.path.join(self.repo, ".divergence", "index.json"), "w") as fh:
            json.dump({"snapshots": [{"name": "20240820-abc123", "commit": "abc123"}]}, fh)
        with open(os.path.join(snap, "meta.json"), "w") as fh:
            json.dump({"name": "20240820-abc123"}, fh)
        forks = [
            {"key": "k1", "cid": "c001", "layers": ["fieldset"], "score": 0.9,
             "members": ["src/a.py:1-2:f"]},
            {"key": "k2", "cid": "c002", "layers": ["samename"], "score": 0.5,
             "members": ["src/b.py:1-2:g"]},
        ]
        with gzip.open(os.path.join(snap, "forks.json.gz"), "wt", encoding="utf-8") as fh:
            json.dump(forks, fh)
        self.out = os.path.join(self.tmp, "out")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_commit_distribution_and_labels_skeleton(self):
        p = _run([sys.executable, SCRIPT, "--repo", self.repo, "--out", self.out],
                 ROOT, env=dict(os.environ))
        self.assertEqual(p.returncode, 0, p.stderr)
        with open(os.path.join(self.out, "commits.json"), encoding="utf-8") as fh:
            doc = json.load(fh)
        self.assertEqual(doc["total_commits"], 3)
        self.assertEqual(doc["ai_commits"], 2)
        self.assertEqual(doc["signals"]["copilot"], 1)
        self.assertEqual(doc["signals"]["claude_code"], 1)
        self.assertEqual(doc["by_year"]["2024"], {"total": 3, "ai": 2})
        self.assertEqual(doc["by_month"]["2024-01"], {"total": 1, "ai": 0})
        self.assertEqual(doc["by_month"]["2024-03"], {"total": 1, "ai": 1})
        self.assertEqual(doc["by_month"]["2024-08"], {"total": 1, "ai": 1})
        self.assertEqual(doc["ai_active_months"], ["2024-03", "2024-08"])
        self.assertFalse(doc["can_split_human_ai"])
        self.assertTrue(doc["repo_signals"]["files"]["AGENTS.md"])
        self.assertIn("copilot/test-branch", doc["repo_signals"]["branch_prefixes"])
        self.assertEqual(doc["snapshot"], "20240820-abc123")
        self.assertEqual(doc["candidates"], 2)
        rows = []
        with open(os.path.join(self.out, "labels.jsonl"), encoding="utf-8") as fh:
            for line in fh:
                rows.append(json.loads(line))
        by_key = {r["key"]: r for r in rows}
        self.assertEqual(by_key["k1"]["origin"], "ai")
        self.assertEqual(by_key["k1"]["member_commits"][0]["sha"], self.ai_sha)
        self.assertEqual(by_key["k2"]["origin"], "human")
        self.assertEqual(by_key["k2"]["member_commits"][0]["sha"], self.human_sha)
        for row in rows:
            self.assertIsNone(row["label"])
            self.assertEqual(row["note"], "")

    def test_since_and_no_attribution(self):
        p = _run([sys.executable, SCRIPT, "--repo", self.repo, "--out", self.out,
                  "--since", "2024-06-01", "--no-attribution"], ROOT)
        self.assertEqual(p.returncode, 0, p.stderr)
        with open(os.path.join(self.out, "commits.json"), encoding="utf-8") as fh:
            doc = json.load(fh)
        self.assertEqual(doc["total_commits"], 1)
        self.assertEqual(doc["ai_commits"], 1)
        rows = [json.loads(x) for x in open(os.path.join(self.out, "labels.jsonl"),
                                            encoding="utf-8") if x.strip()]
        self.assertTrue(all(r["origin"] == "unknown" for r in rows))
        self.assertTrue(all(r["member_commits"] == [] for r in rows))

    def test_not_a_git_repo_fails(self):
        notgit = os.path.join(self.tmp, "plain")
        os.makedirs(notgit)
        p = _run([sys.executable, SCRIPT, "--repo", notgit, "--out", self.out], ROOT)
        self.assertEqual(p.returncode, 2)
        self.assertIn("不是 git 仓库", p.stderr)


if __name__ == "__main__":
    unittest.main()
