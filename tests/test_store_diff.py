import gzip
import json
import os
import shutil
import tempfile
import unittest

from tests.helpers import SRC, commit, copy_tiny, dv, make_index  # noqa: F401

from divergence import diff as diff_mod
from divergence.judge import provider as judge_provider
from divergence import protocol, store
from divergence.jsonio import load_jsonl, write_json, write_jsonl
from divergence.layout import Layout


def _good_verdict(key, cid, bundle_sha, prompt_sha=None):
    return {
        "verdict": "fork", "consistent": "no", "severity": "high",
        "confidence": "high", "title": "行高取整不一致",
        "impact": "同一行在列表和属性面板差 1px",
        "fact": "行高换算各写一份",
        "diff_points": [{"when": "301 twips",
                         "a": {"ref": "src/rules.ts:6", "result": "401"},
                         "b": {"ref": "src/panel.ts:6", "result": "400"}}],
        "divergence": "src/rules.ts:6 round vs src/panel.ts:6 floor",
        "evidence": ["src/rules.ts:4 读 heightTwips", "src/panel.ts:4 读 heightTwips"],
        "extra_reads": 0,
        "key": key, "cid": cid, "bundle_sha": bundle_sha,
        "model": "stub", "prompt_sha": prompt_sha or judge_provider.prompt_sha(),
        "judged_at": "2026-01-01T00:00:00Z",
    }


class StoreDiffTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dv_diff_")
        self.repo = copy_tiny(os.path.join(self.tmp, "repo"))
        self.lay = Layout(self.repo)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _scan(self):
        p = dv(self.repo, "scan", "--json", "--index", "index.json")
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def _snapshot(self):
        p = dv(self.repo, "snapshot", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def _cand(self):
        return store.read_candidates(self.lay)[0]

    # ---------- 快照 / 身份 ----------

    def test_snapshot_requires_scan_and_matching_head(self):
        p = dv(self.repo, "snapshot")
        self.assertEqual(p.returncode, 2)
        self._scan()
        with open(os.path.join(self.repo, "src", "new.ts"), "w") as fh:
            fh.write("export const x = 1;\n")
        commit(self.repo, "later commit")
        p = dv(self.repo, "snapshot")
        self.assertEqual(p.returncode, 2)
        self.assertIn("不一致", p.stderr)
        p = dv(self.repo, "snapshot", "--json", "--force")
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout)
        self.assertTrue(out["meta"]["forced"])

    def test_snapshot_meta_records_versions_algorithms_fingerprint(self):
        info = self._scan()
        out = self._snapshot()
        meta = out["meta"]
        self.assertEqual(meta["versions"], protocol.VERSIONS)
        self.assertEqual(meta["fingerprint"], info["fingerprint"])
        self.assertEqual([a["name"] for a in meta["algorithms"]["layers"]],
                         [a["name"] for a in info["layers"]])
        self.assertEqual(meta["algorithms"]["merge"]["name"], "overlap")
        self.assertEqual(meta["total"], 1)
        self.assertEqual(meta["stale"], 0)
        with gzip.open(os.path.join(self.lay.snapshots_dir, meta["name"],
                                    "forks.json.gz"), "rt", encoding="utf-8") as fh:
            forks = json.load(fh)
        self.assertEqual(forks[0]["key"], self._cand()["key"])
        self.assertIn("sources", forks[0])

    def test_snapshot_meta_records_judge_model_prompt_and_prompt_stale(self):
        self._scan()
        cand = self._cand()
        hashes = store.read_bundles_hashes(self.lay)
        write_json(self.lay.verdict_path(cand["key"]),
                   _good_verdict(cand["key"], cand["cid"], hashes[cand["key"]]))
        out = self._snapshot()
        meta = out["meta"]
        self.assertEqual(meta["versions"]["snapshot"], 3)
        self.assertEqual(meta["versions"]["judge"], 2)
        self.assertEqual(meta["judge"]["prompt_sha"], judge_provider.prompt_sha())
        self.assertEqual(meta["judge"]["models"], ["stub"])
        self.assertEqual(meta["judge"]["prompt_shas"], [judge_provider.prompt_sha()])
        self.assertEqual(meta["judge"]["judged"], 1)
        forks = store.collect(self.lay)
        self.assertEqual(forks[0]["ai"]["model"], "stub")
        self.assertEqual(forks[0]["ai"]["prompt_sha"], judge_provider.prompt_sha())
        # 旧 prompt 的判定 -> stale
        write_json(self.lay.verdict_path(cand["key"]),
                   _good_verdict(cand["key"], cand["cid"], hashes[cand["key"]],
                                 prompt_sha="0" * 40))
        forks = store.collect(self.lay)
        self.assertTrue(forks[0]["stale"])
        self.assertEqual(forks[0]["state"], "未判断")

    def test_diff_warns_on_prompt_or_model_change(self):
        # 用两个仅 judge 审计字段不同的 meta 验证 warning（候选仍可比）
        self._scan()
        meta = self._snapshot()["meta"]
        other = dict(meta)
        other["judge"] = dict(meta.get("judge") or {},
                              prompt_sha="0" * 40, models=["other"])
        ok, notes = diff_mod.comparability(meta, other)
        self.assertTrue(ok)
        self.assertTrue(any("prompt_sha" in n for n in notes))
        self.assertTrue(any("model" in n for n in notes))

    def test_resolve_snapshot_order_and_errors(self):
        self._scan()
        a = self._snapshot()["snapshot"]["name"]
        with open(os.path.join(self.repo, "src", "x.ts"), "w") as fh:
            fh.write("// x\n")
        commit(self.repo, "second")
        self._scan()
        b = self._snapshot()["snapshot"]["name"]
        self.assertNotEqual(a, b)
        self.assertEqual(store.resolve_snapshot(self.lay)["name"], b)
        self.assertEqual(store.resolve_snapshot(self.lay, "latest")["name"], b)
        self.assertEqual(store.resolve_snapshot(self.lay, a)["name"], a)
        with self.assertRaises(KeyError):
            store.resolve_snapshot(self.lay, "no-such")

    # ---------- 判断 / 人工 ----------

    def test_verdict_flow_and_report_exit_codes(self):
        self._scan()
        cand = self._cand()
        key, cid = cand["key"], cand["cid"]
        hashes = store.read_bundles_hashes(self.lay)
        write_json(self.lay.verdict_path(key), _good_verdict(key, cid, hashes[key]))
        store.collect(self.lay)
        forks = store.collect(self.lay)
        self.assertEqual(forks[0]["state"], "要处理")
        self.assertFalse(forks[0]["stale"])
        self.assertEqual(forks[0]["ai"]["title"], "行高取整不一致")
        self._snapshot()

        p = dv(self.repo, "report", "--format", "json")
        self.assertEqual(p.returncode, 1)
        doc = json.loads(p.stdout)
        self.assertEqual(doc["forks"][0]["state"], "要处理")
        self.assertEqual(doc["snapshot"]["versions"], protocol.VERSIONS)

        p = dv(self.repo, "verdict", cid, "--verdict", "unrelated",
               "--consistent", "unknown", "--note", "人工核对：不是同一条规则")
        self.assertEqual(p.returncode, 0, p.stderr)
        self._snapshot()
        p = dv(self.repo, "report", "--format", "json")
        self.assertEqual(p.returncode, 0)
        doc = json.loads(p.stdout)
        self.assertEqual(doc["forks"][0]["state"], "非分叉")
        self.assertEqual(doc["forks"][0]["human"]["verdict"], "unrelated")
        # AI 结论仍保留可追溯
        self.assertEqual(doc["forks"][0]["ai"]["verdict"], "fork")

    def test_stale_ai_verdict_wrong_sha(self):
        self._scan()
        cand = self._cand()
        write_json(self.lay.verdict_path(cand["key"]),
                   _good_verdict(cand["key"], cand["cid"], "0" * 40))
        forks = store.collect(self.lay)
        self.assertTrue(forks[0]["stale"])
        self.assertEqual(forks[0]["ai"], {})
        self.assertEqual(forks[0]["state"], "未判断")
        out = self._snapshot()
        self.assertEqual(out["meta"]["stale"], 1)
        p = dv(self.repo, "report", "--format", "json")
        self.assertEqual(p.returncode, 0)

    def test_stale_after_bundle_changes(self):
        self._scan()
        cand = self._cand()
        key = cand["key"]
        hashes = store.read_bundles_hashes(self.lay)
        write_json(self.lay.verdict_path(key), _good_verdict(key, cand["cid"], hashes[key]))
        self.assertEqual(store.collect(self.lay)[0]["state"], "要处理")
        # 改源码 -> 材料包内容变 -> bundle_sha 变
        with open(os.path.join(self.repo, "src", "rules.ts"), "a", encoding="utf-8") as fh:
            fh.write("\n// changed\n")
        self._scan()
        new_hashes = store.read_bundles_hashes(self.lay)
        self.assertNotEqual(new_hashes[key], hashes[key])
        forks = store.collect(self.lay)
        self.assertTrue(forks[0]["stale"])
        self.assertEqual(forks[0]["state"], "未判断")

    def test_human_feedback_only_matches_by_key(self):
        self._scan()
        cand = self._cand()
        key = cand["key"]
        store.append_feedback(self.lay, {
            "cid": "c001", "key": key, "verdict": "fork", "consistent": "no",
            "severity": "high", "note": "人工确认", "at": "2026-01-01T00:00:00Z"})
        self.assertEqual(store.collect(self.lay)[0]["state"], "要处理")
        # 同样的 cid，但 key 换了 -> 人工结论不能命中
        row = dict(cand)
        row["key"] = "brandnewkey0000"
        write_jsonl(self.lay.candidates_jsonl, [row])
        forks = store.collect(self.lay)
        self.assertEqual(forks[0]["state"], "未判断")
        self.assertEqual(forks[0]["human"], {})

    def test_verdict_survives_cid_shuffle(self):
        """判断按 key 存：cid 位置号变了，旧判断仍按 key 命中同一候选。"""
        self._scan()
        cand = self._cand()
        key = cand["key"]
        hashes = store.read_bundles_hashes(self.lay)
        write_json(self.lay.verdict_path(key), _good_verdict(key, "c001", hashes[key]))
        row = dict(cand)
        row["cid"] = "c009"
        write_jsonl(self.lay.candidates_jsonl, [row])
        forks = store.collect(self.lay)
        self.assertEqual(forks[0]["state"], "要处理")
        self.assertFalse(forks[0]["stale"])

    def test_cleared_human_feedback_is_empty(self):
        self._scan()
        dv(self.repo, "verdict", "c001", "--verdict", "fork", "--consistent", "no",
           "--quiet")
        dv(self.repo, "verdict", "c001", "--clear", "--quiet")
        self._snapshot()
        doc = json.loads(dv(self.repo, "report", "--format", "json").stdout)
        fork = doc["forks"][0]
        self.assertEqual(fork["state"], "未判断")
        self.assertEqual(fork["human"], {})       # 不是 {"verdict": "", ...}

    def test_collect_writes_states_and_lists(self):
        self._scan()
        cand = self._cand()
        hashes = store.read_bundles_hashes(self.lay)
        write_json(self.lay.verdict_path(cand["key"]),
                   _good_verdict(cand["key"], cand["cid"], hashes[cand["key"]]))
        store.collect(self.lay)
        with open(self.lay.states_json, encoding="utf-8") as fh:
            st = json.load(fh)
        self.assertEqual(st["by_cid"]["c001"], "要处理")
        self.assertEqual(st["by_key"][cand["key"]], "要处理")
        review = load_jsonl(os.path.join(self.lay.judge_dir, "review.jsonl"))
        self.assertEqual(len(review), 1)
        judged = load_jsonl(self.lay.judged_jsonl)
        self.assertEqual(judged[0]["verdict"], "fork")

    # ---------- 对比 ----------

    def test_diff_new_and_vanished(self):
        self._scan()
        a = self._snapshot()["snapshot"]["name"]

        files = {}
        for dirpath, _dirs, names in os.walk(os.path.join(self.repo, "src")):
            for n in names:
                full = os.path.join(dirpath, n)
                rel = os.path.relpath(full, self.repo).replace(os.sep, "/")
                with open(full, encoding="utf-8") as fh:
                    files[rel] = fh.read()
        files["src/w1.ts"] = "export function clampWidth(v: number) {\n  return v > 0 ? v : 0;\n}\n"
        files["src/w2.ts"] = "export function clampWidth(v: number) {\n  return v < 0 ? 0 : v;\n}\n"
        for rel, text in files.items():
            full = os.path.join(self.repo, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as fh:
                fh.write(text)
        with open(os.path.join(self.repo, "index.json"), "w", encoding="utf-8") as fh:
            json.dump(make_index(files), fh, ensure_ascii=False)
        commit(self.repo, "add clampWidth in two files")

        self._scan()
        b = self._snapshot()["snapshot"]["name"]

        p = dv(self.repo, "diff", a, b, "--format", "json")
        self.assertEqual(p.returncode, 0, p.stderr)
        doc = json.loads(p.stdout)
        self.assertTrue(doc["comparable"])
        self.assertEqual(doc["match_overlap_min"], 0.5)
        d = doc["diff"]
        self.assertEqual(len(d["new"]), 1)
        self.assertEqual(d["new"][0]["members"],
                         ["src/w1.ts:1-3:clampWidth", "src/w2.ts:1-3:clampWidth"])
        self.assertEqual(d["match_overlap_min"], 0.5)
        self.assertEqual(len(d["changed"]), 0)
        self.assertEqual(len(d["unchanged"]), 1)

    def test_diff_text_md_and_bad_args(self):
        self._scan()
        snap = self._snapshot()["snapshot"]["name"]
        p = dv(self.repo, "diff", snap, snap)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("对比", p.stdout)
        self.assertIn("新增 0", p.stdout)
        p = dv(self.repo, "diff", snap, snap, "--format", "md")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("```text", p.stdout)
        p = dv(self.repo, "diff", "nosuch-a", snap)
        self.assertEqual(p.returncode, 2)
        self.assertIn("找不到快照", p.stderr)
        p = dv(self.repo, "diff", snap, snap, "--match-overlap-min", "2")
        self.assertEqual(p.returncode, 2)
        self.assertIn("大于上限", p.stderr)

    def test_comparability_rules(self):
        base = {
            "versions": {"candidates": 2, "snapshot": 2},
            "adapter": "a", "adapter_version": "v1", "fingerprint": "f1",
            "algorithms": {
                "layers": [{"name": "fieldset", "version": 1,
                            "params": {"top": 2000}, "impl_sha": "aaa"}],
                "merge": {"name": "overlap", "version": 1,
                          "params": {"max_members": 30}, "impl_sha": "mmm"},
            },
        }
        ok, notes = diff_mod.comparability(base, dict(base))
        self.assertTrue(ok)
        self.assertEqual(notes, [])
        # 缺 versions 的快照（不兼容格式）一律不可比
        ok, notes = diff_mod.comparability({}, {})
        self.assertFalse(ok)
        self.assertTrue(any("缺少 versions" in n for n in notes))

        import copy
        m = copy.deepcopy(base)
        m["algorithms"]["layers"][0]["version"] = 2
        ok, notes = diff_mod.comparability(base, m)
        self.assertFalse(ok)
        self.assertTrue(any("版本不同" in n for n in notes))

        m = copy.deepcopy(base)
        m["algorithms"]["layers"][0]["impl_sha"] = "bbb"
        ok, notes = diff_mod.comparability(base, m)
        self.assertFalse(ok)
        self.assertTrue(any("同版本实现已变" in n for n in notes))

        m = copy.deepcopy(base)
        m["algorithms"]["layers"][0]["params"] = {"top": 10}
        ok, notes = diff_mod.comparability(base, m)
        self.assertFalse(ok)
        self.assertTrue(any("参数不同" in n and "top" in n for n in notes))

        m = copy.deepcopy(base)
        m["fingerprint"] = "f2"
        ok, notes = diff_mod.comparability(base, m)
        self.assertFalse(ok)
        self.assertTrue(any("口径指纹不同" in n for n in notes))

        m = copy.deepcopy(base)
        m["versions"]["candidates"] = 3
        ok, notes = diff_mod.comparability(base, m)
        self.assertFalse(ok)
        self.assertTrue(any("versions.candidates" in n for n in notes))

        m = copy.deepcopy(base)
        m["adapter_version"] = "v2"
        ok, notes = diff_mod.comparability(base, m)
        self.assertTrue(ok)
        self.assertTrue(any("adapter 版本不同" in n for n in notes))

        m = copy.deepcopy(base)
        m["algorithms"]["merge"]["name"] = "other"
        ok, notes = diff_mod.comparability(base, m)
        self.assertFalse(ok)
        self.assertTrue(any("只在其中一期出现" in n for n in notes))

    def test_diff_matching_threshold_and_transitions(self):
        fa = [{"key": "k1", "cid": "c001", "state": "待复核",
               "members": ["src/a.ts:1-3:f", "src/b.ts:1-3:f"],
               "layers": ["samename"], "ai": {"title": "same rule"}, "human": {}}]
        fb = [
            {"key": "k2", "cid": "c001", "state": "要处理",
             "members": ["src/a.ts:1-3:f", "src/b.ts:1-3:f", "src/c.ts:1-3:f"],
             "layers": ["samename"], "ai": {"title": "same rule"}, "human": {}},
            {"key": "k9", "cid": "c002", "state": "一致",
             "members": ["src/x.ts:1-2:g", "src/y.ts:1-2:g"],
             "layers": ["samename"], "ai": {}, "human": {}},
        ]
        # 重叠 2/2 = 1.0 ≥ 阈值 -> 成员变化（不是新增）
        r = diff_mod.diff_forks(fa, fb, match_overlap_min=0.5)
        self.assertEqual(len(r["changed"]), 1)
        self.assertEqual(len(r["new"]), 1)
        self.assertEqual(r["match_overlap_min"], 0.5)
        self.assertEqual(r["changed"][0]["state"], "要处理")
        self.assertTrue(diff_mod.has_action(r))       # changed 里要处理
        # 阈值提高到 1.0 仍配（1.0 ≥ 1.0）；用 0.5 的换一个重叠小一点的例子验证阈值生效
        fa2 = [{"key": "a", "cid": "c001", "state": "未判断",
                "members": ["src/p.ts:1-2:f", "src/q.ts:1-2:f"], "layers": [], "ai": {}, "human": {}}]
        fb2 = [{"key": "b", "cid": "c001", "state": "未判断",
                "members": ["src/p.ts:1-2:f", "src/q.ts:1-2:f", "src/r.ts:1-2:f",
                            "src/s.ts:1-2:f"],
                "layers": [], "ai": {}, "human": {}}]
        # 2/2 = 1.0 (min side) 仍配；构造更低的：改 b 的成员让交集只有 1
        fb3 = [{"key": "c", "cid": "c001", "state": "未判断",
                "members": ["src/p.ts:1-2:f", "src/z.ts:1-2:f"], "layers": [], "ai": {}, "human": {}}]
        low = diff_mod.diff_forks(fa2, fb3, match_overlap_min=0.5)
        self.assertEqual(len(low["changed"]), 1)       # 1/2 = 0.5 ≥ 0.5
        high = diff_mod.diff_forks(fa2, fb3, match_overlap_min=0.6)
        self.assertEqual(len(high["changed"]), 0)      # 0.5 < 0.6 -> 新增+消失
        self.assertEqual(len(high["new"]), 1)
        self.assertEqual(len(high["vanished"]), 1)

    def test_has_action_counts_vanished_false_and_transitions(self):
        r = {"new": [], "changed": [], "transitioned": [{"state": "要处理"}],
             "vanished": [{"state": "要处理"}]}
        self.assertTrue(diff_mod.has_action(r))
        self.assertFalse(diff_mod.has_action({"new": [], "changed": [],
                                              "transitioned": [{"state": "待复核"}],
                                              "vanished": []}))


if __name__ == "__main__":
    unittest.main()
