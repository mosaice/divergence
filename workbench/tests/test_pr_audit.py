"""PR 变更锚定、可配置 feedback 路径、基线对照与 pr-md 渲染测试。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from divergence import diff as diff_mod
from divergence import layout as layout_mod
from divergence import render, store
from divergence.protocol import STATUS_ACTION, STATUS_CONSISTENT, STATUS_NOT_FORK, STATUS_UNJUDGED

from tests.helpers import ROOT, SRC


def write_file(repo, rel, text):
    path = os.path.join(repo, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def _dv(repo, *args, env=None):
    merged = dict(os.environ)
    merged["PYTHONPATH"] = SRC + (os.pathsep + merged["PYTHONPATH"]
                                  if merged.get("PYTHONPATH") else "")
    if env:
        merged.update(env)
    return subprocess.run(
        [sys.executable, "-m", "divergence"] + list(args[:1]) + ["--repo", repo] + list(args[1:]),
        cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        universal_newlines=True, env=merged,
    )


def _git(repo, *args):
    return subprocess.run(
        ["git"] + list(args), cwd=repo, check=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
    )


class DiffScopingUnitTest(unittest.TestCase):
    def test_parse_unified_diff_variants(self):
        patch = "\n".join([
            "diff --git a/src/a.ts b/src/a.ts",
            "--- a/src/a.ts",
            "+++ b/src/a.ts",
            "@@ -10,0 +11,3 @@",
            "+x",
            "@@ -30,2 +33,0 @@",
            "-old",
            "@@ -50 +50 @@",
            "-a",
            "+b",
            "diff --git a/src/deleted.ts b/src/deleted.ts",
            "--- a/src/deleted.ts",
            "+++ /dev/null",
            "@@ -1,5 +0,0 @@",
            "-gone",
            'diff --git "a/src/sp ace.ts" "b/src/sp ace.ts"',
            '--- "a/src/sp ace.ts"',
            '+++ "b/src/sp ace.ts"',
            "@@ -1 +1,2 @@",
        ])
        ranges = diff_mod.parse_unified_diff(patch)
        self.assertEqual(ranges["src/a.ts"], [(11, 13), (33, 33), (50, 50)])
        self.assertNotIn("src/deleted.ts", ranges)
        self.assertEqual(ranges["src/sp ace.ts"], [(1, 2)])

    def test_filter_by_changes_line_range_vs_files(self):
        cands = [
            {"key": "k1", "members": ["src/a.ts:10-20:foo", "src/b.ts:1-5:bar"]},
            {"key": "k2", "members": ["src/a.ts:100-120:other", "src/c.ts:1-5:baz"]},
        ]
        # 只改了 src/a.ts 的 15 行 → 仅命中 k1，不误命中同文件 100-120 的 k2
        matched, skipped = diff_mod.filter_by_changes(
            cands, changed_ranges={"src/a.ts": [(15, 15)]})
        self.assertEqual([c["key"] for c in matched], ["k1"])
        self.assertEqual(skipped, 1)
        self.assertEqual(
            diff_mod.touched_members(matched[0], changed_ranges={"src/a.ts": [(15, 15)]}),
            ["src/a.ts:10-20:foo"],
        )
        # 空区间表示整文件新增（如未跟踪文件）
        matched_new, _ = diff_mod.filter_by_changes(
            cands, changed_ranges={"src/c.ts": []})
        self.assertEqual([c["key"] for c in matched_new], ["k2"])
        # --files 按文件级兜底
        matched_files, skipped_files = diff_mod.filter_by_changes(
            cands, changed_files={"src/a.ts"})
        self.assertEqual([c["key"] for c in matched_files], ["k1", "k2"])
        self.assertEqual(skipped_files, 0)

    def test_annotate_baseline_kinds_and_overlap(self):
        base = [
            {"key": "same_act", "state": STATUS_CONSISTENT,
             "members": ["src/a.ts:1-5:f1", "src/b.ts:1-5:f2"]},
            {"key": "same_ok", "state": STATUS_CONSISTENT,
             "members": ["src/c.ts:1-5:g1", "src/d.ts:1-5:g2"]},
            {"key": "old_key", "state": STATUS_ACTION,
             "members": ["src/x.ts:1-5:h1", "src/y.ts:1-5:h2"]},
        ]
        cur = [
            {"key": "same_act", "state": STATUS_ACTION,
             "members": ["src/a.ts:1-5:f1", "src/b.ts:1-5:f2"]},
            {"key": "same_ok", "state": STATUS_CONSISTENT,
             "members": ["src/c.ts:1-5:g1", "src/d.ts:1-5:g2"]},
            {"key": "new_key", "state": STATUS_ACTION,
             "members": ["src/x.ts:1-5:h1", "src/y.ts:1-5:h2", "src/z.ts:1-5:h3"]},
            {"key": "brand_new", "state": STATUS_UNJUDGED,
             "members": ["src/m.ts:1-5:m1", "src/n.ts:1-5:m2"]},
        ]
        info = diff_mod.annotate_baseline(cur, base)
        self.assertEqual(info["same_act"]["kind"], "regressed")
        self.assertEqual(info["same_act"]["prev_state"], STATUS_CONSISTENT)
        self.assertEqual(info["same_ok"]["kind"], "unchanged")
        self.assertEqual(info["new_key"]["kind"], "unchanged")
        self.assertEqual(info["new_key"]["prev_key"], "old_key")
        self.assertEqual(info["brand_new"]["kind"], "new")

    def test_pr_md_mutes_not_fork_and_escapes_html(self):
        # 已判断模式：高优先卡片 + 混入未判断折叠表 + 静音统计 + 转义 + 文末统一排雷块
        forks = [
            {"key": "a" * 16, "state": STATUS_ACTION, "layers": ["fieldset"], "score": 0.9,
             "members": ["src/a.ts:1-5:f", "src/b.ts:1-5:g"],
             "ai": {"title": "<b>税率不一致</b>", "impact": "金额 <script> 差异",
                    "diff_points": [{"when": "x=1", "a": {"ref": "src/a.ts:2", "result": "8"},
                                     "b": {"ref": "src/b.ts:2", "result": "13"}}]}},
            {"key": "b" * 16, "state": STATUS_NOT_FORK, "members": ["src/c.ts:1-2:h", "src/d.ts:1-2:i"],
             "human": {"verdict": "unrelated"}},
            {"key": "c" * 16, "state": STATUS_UNJUDGED, "score": 0.4,
             "members": ["src/e.ts:1-3:p", "src/f.ts:1-3:q"],
             "evidence": "共享字段 base/rate"},
        ]
        md = render.pr_md(
            {"commit_short": "abc1234567", "fingerprint": "fp001"},
            forks,
            baseline_info={"name": "base", "comparable": True,
                           "by_key": {"a" * 16: {"kind": "regressed", "prev_state": STATUS_CONSISTENT}}},
            touched_by_key={"a" * 16: ["src/a.ts:1-5:f"]},
            total_candidates=10,
            scope_label="changed:origin/main",
        )
        self.assertTrue(md.startswith(render.PR_AUDIT_MARKER))
        self.assertIn("模式：已判断", md)
        self.assertIn("命中 **3** / 10 组候选", md)
        self.assertIn("已静音非分叉 1（人工 1 / AI 0）", md)
        self.assertIn("一致 → 要处理", md)
        self.assertIn("← 本次改动", md)
        self.assertIn("未判断候选（1 组）", md)
        self.assertEqual(md.count("<details>"), 2)  # 未判断折叠表 + 统一排雷块
        self.assertNotIn("<script>", md)
        self.assertIn("&lt;script&gt;", md)

    def test_pr_md_scan_only_strong_signals_and_plain_reasons(self):
        # 无模型模式：单字段/标点噪音折叠，多信号低 Jaccard 排前，带 literal_diff/samename 优先，人话说明
        forks = [
            {"key": "weak_single_fld1", "state": STATUS_UNJUDGED, "layers": ["fieldset"], "score": 0.90,
             "members": ["src/layout.py:1-3:a", "src/layout.py:5-7:b"],
             "evidence": "fieldset:fields:judge_dir"},
            {"key": "weak_punct_lits1", "state": STATUS_UNJUDGED, "layers": ["fieldset"], "score": 0.85,
             "members": ["src/diff.py:1-5:norm", "src/config.py:1-5:kept"],
             "evidence": "fieldset:literals:str:\\,str:[,str:],str:'\""},
            {"key": "strong_many_lits", "state": STATUS_UNJUDGED, "layers": ["fieldset"], "score": 0.22,
             "members": ["src/render.py:10-20:pr_md", "src/render.py:1-9:_entry_lines"],
             "evidence": "fieldset:literals:str:diff_points,str:fact,str:impact,str:ref,str:result,str:when"},
            {"key": "strong_lit_diff1", "state": STATUS_UNJUDGED, "layers": ["fieldset"], "score": 0.30,
             "members": ["src/tax_a.ts:1-5:calcA", "src/tax_b.ts:1-5:calcB"],
             "evidence": "fieldset:fields:base,rate;literals:num:0.08,num:0.13",
             "extra": {"numeric_diff": True, "diff_numbers": ["0.08", "0.13"]}},
            {"key": "strong_samename1", "state": STATUS_UNJUDGED, "layers": ["samename"], "score": 0.40,
             "members": ["src/a.ts:1-5:calcTax", "src/b.ts:1-5:calcTax"],
             "evidence": "samename:name:calcTax;files:2"},
        ]
        touched = {
            "weak_single_fld1": ["src/layout.py:1-3:a"],
            "weak_punct_lits1": ["src/diff.py:1-5:norm"],
            "strong_many_lits": ["src/render.py:10-20:pr_md"],
            "strong_lit_diff1": ["src/tax_a.ts:1-5:calcA"],
            "strong_samename1": ["src/a.ts:1-5:calcTax"],
        }
        md = render.pr_md(
            {"commit_short": "abc1234567", "fingerprint": "fp001"},
            forks,
            touched_by_key=touched,
            total_candidates=20,
            scope_label="changed:origin/main",
        )
        self.assertIn("模式：仅扫描线索（未启用 judge 模型）", md)
        self.assertIn("建议核对的跨文件怀疑（3 组，按有效信号排序）", md)
        self.assertIn("其余 2 组低信号 / 备选候选（已折叠）", md)
        # 排序：literal_diff > 多信号（6 项）> 纯 samename（0 共享字段/常量）
        self.assertLess(md.index("strong_lit_diff1"), md.index("strong_many_lits"))
        self.assertLess(md.index("strong_many_lits"), md.index("strong_samename1"))
        # 弱信号只能出现在折叠区
        fold_pos = md.index("其余 2 组低信号")
        self.assertGreater(md.index("weak_single_fld1"), fold_pos)
        self.assertGreater(md.index("weak_punct_lits1"), fold_pos)
        # 人话输出：去掉 str: 前缀
        self.assertIn("发现数值常量分歧", md)
        self.assertIn("共享 6 个关键常量/字面量", md)
        self.assertNotIn("str:diff_points", md)
        self.assertIn("pr-audit-bundles/", md)

    def test_pr_md_protocol_marker_kept_but_punct_filtered(self):
        clue = render._parse_clue({
            "layers": ["fieldset"],
            "evidence": "fieldset:literals:str:+++ ,str:\\,str:[,str:b/",
        })
        self.assertIn("+++", clue["meaningful_literals"])
        self.assertIn("b/", clue["meaningful_literals"])
        self.assertNotIn("\\", clue["meaningful_literals"])
        self.assertNotIn("[", clue["meaningful_literals"])

    def test_pr_md_scan_only_all_weak(self):
        forks = [{
            "key": "0" * 16, "state": STATUS_UNJUDGED, "layers": ["fieldset"], "score": 0.6,
            "members": ["src/a.py:1-2:f", "src/b.py:1-2:g"],
            "evidence": "fieldset:fields:judge_dir",
        }]
        md = render.pr_md({}, forks, total_candidates=5, scope_label="changed:origin/main")
        self.assertIn("本次改动未命中强信号跨文件怀疑（1 组低信号候选已折叠）", md)
        self.assertIn("其余 1 组低信号 / 备选候选（已折叠）", md)

    def test_pr_md_demotes_producer_consumer_even_with_numeric_diff(self):
        forks = [
            {"key": "pc_pair_00000001", "state": STATUS_UNJUDGED, "layers": ["fieldset"], "score": 0.90,
             "members": ["src/w.py:1-5:make", "src/r.py:1-5:read"],
             "evidence": "fieldset:literals:str:alpha,str:beta,str:gamma,str:delta",
             "extra": {"numeric_diff": True, "diff_numbers": ["2", "6"], "producer_consumer": True}},
            {"key": "real_rule_000002", "state": STATUS_UNJUDGED, "layers": ["fieldset"], "score": 0.40,
             "members": ["src/a.py:1-5:calcA", "src/b.py:1-5:calcB"],
             "evidence": "fieldset:fields:rate,base;literals:num:0.08,num:0.13",
             "extra": {"numeric_diff": True, "diff_numbers": ["0.08", "0.13"], "producer_consumer": False}},
        ]
        md = render.pr_md({}, forks, total_candidates=10, scope_label="changed:origin/main")
        self.assertIn("建议核对的跨文件怀疑（1 组，按有效信号排序）", md)
        fold_pos = md.index("其余 1 组低信号 / 备选候选（已折叠）")
        self.assertLess(md.index("real_rule_000002"), fold_pos)
        self.assertGreater(md.index("pc_pair_00000001"), fold_pos)
        self.assertIn("写→读", md[fold_pos:])


class FeedbackPathAndCLITest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dv-pr-audit-")
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        _git(self.repo, "init")
        _git(self.repo, "checkout", "-B", "main")
        _git(self.repo, "config", "user.email", "test@example.com")
        _git(self.repo, "config", "user.name", "tester")

        # 两个互不相干的跨文件组，用来验证行区间锚定
        write_file(self.repo, "src/tax_a.ts",
                   "export function calcTax(base: number, region: string) {\n"
                   "  const rate = region === 'CN' ? 0.13 : 0.08;\n"
                   "  return base * rate;\n"
                   "}\n")
        write_file(self.repo, "src/tax_b.ts",
                   "export function calcTax(base: number, region: string) {\n"
                   "  const rate = region === 'CN' ? 0.13 : 0.13;\n"
                   "  return base * rate;\n"
                   "}\n")
        write_file(self.repo, "src/fee_a.ts",
                   "export function calcFee(amount: number, tier: string) {\n"
                   "  const extra = tier === 'vip' ? 0 : 10;\n"
                   "  return amount + extra;\n"
                   "}\n")
        write_file(self.repo, "src/fee_b.ts",
                   "export function calcFee(amount: number, tier: string) {\n"
                   "  const extra = tier === 'vip' ? 0 : 10;\n"
                   "  return amount + extra;\n"
                   "}\n")
        write_file(self.repo, "divergence.json", json.dumps({
            "adapter": {"name": "prebuilt"},
            "index": {"include": ["src/"], "profile": "ts"},
            "ledger": {"feedback_path": "dv-feedback.jsonl"},
        }))
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-m", "init")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_resolve_feedback_path_guards_escape(self):
        with self.assertRaises(ValueError):
            layout_mod.resolve_feedback_path(self.repo, cfg_path="../escape.jsonl")
        with self.assertRaises(ValueError):
            layout_mod.resolve_feedback_path(self.repo, cfg_path="/tmp/abs.jsonl")
        ok = layout_mod.resolve_feedback_path(self.repo, cfg_path="dv-feedback.jsonl")
        self.assertEqual(ok, os.path.join(os.path.abspath(self.repo), "dv-feedback.jsonl"))

    def _seed_work(self):
        """写入最小工作目录候选与材料包，避免依赖外部 SCIP CLI。"""
        lay = layout_mod.Layout(self.repo, feedback_path=os.path.join(self.repo, "dv-feedback.jsonl"))
        lay.ensure()
        cands = [
            {"cid": "c001", "key": "1111111111111111", "layers": ["samename"], "score": 1.0,
             "evidence": "同名 calcTax",
             "members": ["src/tax_a.ts:1-4:calcTax", "src/tax_b.ts:1-4:calcTax"]},
            {"cid": "c002", "key": "2222222222222222", "layers": ["samename"], "score": 0.9,
             "evidence": "同名 calcFee",
             "members": ["src/fee_a.ts:1-4:calcFee", "src/fee_b.ts:1-4:calcFee"]},
        ]
        with open(lay.candidates_jsonl, "w", encoding="utf-8") as fh:
            for c in cands:
                fh.write(json.dumps(c) + "\n")
        bundles = {}
        for c in cands:
            p = lay.bundle_path(c["key"])
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("# bundle " + c["key"])
            bundles[c["key"]] = "sha-" + c["key"]
        with open(lay.bundles_json, "w", encoding="utf-8") as fh:
            json.dump(bundles, fh)
        store.write_work_meta(lay, {"commit": "abc", "commit_short": "abc", "fingerprint": "fp1",
                                    "versions": {"candidates": 2, "snapshot": 3},
                                    "adapter": "prebuilt", "algorithms": {}})
        return lay

    def test_verdict_by_key_without_scan_creates_no_workdir(self):
        key = "abcdef0123456789"
        p = _dv(self.repo, "verdict", key, "--verdict", "unrelated", "--note", "并行", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        doc = json.loads(p.stdout)
        self.assertEqual(doc["key"], key)
        self.assertEqual(doc["state"], STATUS_NOT_FORK)
        self.assertTrue(os.path.isfile(os.path.join(self.repo, "dv-feedback.jsonl")))
        self.assertFalse(os.path.exists(os.path.join(self.repo, layout_mod.WORKDIR_NAME)))

    def test_judge_and_report_changed_scope_and_baseline(self):
        lay = self._seed_work()
        # 在新分支修改 src/tax_a.ts，不动 fee_*
        _git(self.repo, "checkout", "-b", "feat/tax")
        write_file(self.repo, "src/tax_a.ts",
                   "export function calcTax(base: number, region: string) {\n"
                   "  const rate = region === 'CN' ? 0.13 : 0.09;\n"
                   "  return base * rate;\n"
                   "}\n")
        _git(self.repo, "add", "src/tax_a.ts")
        _git(self.repo, "commit", "-m", "tweak tax rate")

        # dv judge --changed --dry-run 只看到 tax 组
        p = _dv(self.repo, "judge", "--changed", "main", "--dry-run")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("待判断 1 组", p.stdout)
        self.assertIn("1111111111111111", p.stdout)
        self.assertNotIn("2222222222222222", p.stdout)

        # 未命中变更范围 → 0 命中直接退出 0，无需 endpoint
        p_miss = _dv(self.repo, "judge", "--files", "src/none.ts", "--json")
        self.assertEqual(p_miss.returncode, 0, p_miss.stderr)
        self.assertEqual(json.loads(p_miss.stdout)["skipped"], 2)

        # 人工标非分叉后，dv judge --changed 自动跳过（--force 可重新纳入）
        p_v = _dv(self.repo, "verdict", "1111111111111111", "--verdict", "unrelated", "--note", "ok")
        self.assertEqual(p_v.returncode, 0, p_v.stderr)
        p_skip = _dv(self.repo, "judge", "--changed", "main", "--dry-run")
        self.assertEqual(p_skip.returncode, 0, p_skip.stderr)
        self.assertIn("待判断 0 组", p_skip.stdout)
        p_force = _dv(self.repo, "judge", "--changed", "main", "--dry-run", "--force")
        self.assertEqual(p_force.returncode, 0, p_force.stderr)
        self.assertIn("待判断 1 组", p_force.stdout)

        # 撤销人工结论，验证 pr-md + --baseline JSON 文件
        _dv(self.repo, "verdict", "1111111111111111", "--clear")
        base_file = os.path.join(self.tmp, "base.json")
        with open(base_file, "w", encoding="utf-8") as fh:
            json.dump({
                "snapshot": {"name": "main-base", "fingerprint": "fp1",
                             "versions": {"candidates": 2, "snapshot": 3},
                             "adapter": "prebuilt", "algorithms": {}},
                "forks": [{"key": "1111111111111111", "state": STATUS_CONSISTENT,
                           "members": ["src/tax_a.ts:1-4:calcTax", "src/tax_b.ts:1-4:calcTax"]}],
            }, fh)
        p_rep = _dv(self.repo, "report", "--changed", "main", "--baseline", base_file, "--format", "pr-md")
        self.assertEqual(p_rep.returncode, 0, p_rep.stderr)
        self.assertIn("<!-- divergence-pr-audit -->", p_rep.stdout)
        self.assertIn("命中 **1** / 2 组候选", p_rep.stdout)
        self.assertIn("1111111111111111", p_rep.stdout)
        self.assertIn("口径可比", p_rep.stdout)

        # --format json 含 scope 与 baseline；work 模式也可不传 --changed
        p_json = _dv(self.repo, "report", "--work", "--files", "src/tax_a.ts",
                     "--baseline", base_file, "--format", "json")
        self.assertEqual(p_json.returncode, 0, p_json.stderr)
        jdoc = json.loads(p_json.stdout)
        self.assertEqual(jdoc["scope"]["matched"], 1)
        self.assertEqual(jdoc["scope"]["total_candidates"], 2)
        self.assertTrue(jdoc["baseline"]["comparable"])

        # 非法 git ref 返回退出码 2
        p_bad = _dv(self.repo, "report", "--changed", "--exec=bad")
        self.assertEqual(p_bad.returncode, 2)
        self.assertTrue(os.path.isfile(lay.feedback_jsonl))

    def test_report_work_readonly_creates_no_workdir(self):
        p = _dv(self.repo, "report", "--work", "--format", "pr-md")
        self.assertEqual(p.returncode, 2)
        self.assertFalse(os.path.exists(os.path.join(self.repo, layout_mod.WORKDIR_NAME)))


if __name__ == "__main__":
    unittest.main()
