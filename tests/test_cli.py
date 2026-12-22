import contextlib
import io
import json
import os
import shutil
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from tests.helpers import SRC, copy_tiny, dv  # noqa: F401

GOOD_REPLY = {
    "verdict": "fork", "consistent": "no", "severity": "high",
    "confidence": "high", "title": "行高取整不一致",
    "impact": "同一行在列表和属性面板差 1px",
    "fact": "行高换算各写一份",
    "diff_points": [{"when": "heightTwips=301",
                     "a": {"ref": "src/rules.ts:6", "result": "401"},
                     "b": {"ref": "src/panel.ts:6", "result": "401"}}],
    "divergence": "src/rules.ts:6 用 round，src/panel.ts:6 用 floor",
    "evidence": ["src/rules.ts:4 读 heightTwips", "src/panel.ts:4 读 heightTwips"],
    "extra_reads": 0,
}


class _StubHandler(BaseHTTPRequestHandler):
    requests = []
    replies = []

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n).decode("utf-8"))
        _StubHandler.requests.append({"path": self.path, "body": body})
        if _StubHandler.replies:
            content = _StubHandler.replies.pop(0)
        else:
            content = "```json\n%s\n```" % json.dumps(GOOD_REPLY, ensure_ascii=False)
        out = json.dumps({"choices": [{"message": {"content": content}}]}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args):
        pass


def _run_stub(repo, args, replies=None):
    _StubHandler.requests.clear()
    _StubHandler.replies = list(replies or [])
    server = HTTPServer(("127.0.0.1", 0), _StubHandler)
    th = threading.Thread(target=server.serve_forever, daemon=True)
    th.start()
    try:
        endpoint = "http://127.0.0.1:%d/v1" % server.server_address[1]
        p = dv(repo, "judge", "--endpoint", endpoint, "--model", "stub", "--quiet", *args)
    finally:
        server.shutdown()
        server.server_close()
        _StubHandler.replies = []
    return p, len(_StubHandler.requests)


class CliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dv_cli_")
        self.repo = copy_tiny(os.path.join(self.tmp, "repo"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _scan(self, *args):
        p = dv(self.repo, "scan", "--index", "index.json", "--quiet", *args)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p

    def _cand(self):
        path = os.path.join(self.repo, ".divergence", "work", "30-candidates",
                            "candidates.jsonl")
        with open(path, encoding="utf-8") as fh:
            return json.loads(fh.readline())

    def _write_config(self, doc):
        with open(os.path.join(self.repo, "divergence.json"), "w", encoding="utf-8") as fh:
            json.dump(doc, fh)

    # ---------- 列表 / 配置 ----------

    def test_layers_and_adapters(self):
        p = dv(self.repo, "layers", "--json")
        self.assertEqual(p.returncode, 0)
        rows = json.loads(p.stdout)
        kinds = {(r["kind"], r["name"], r["version"]) for r in rows}
        self.assertEqual(kinds, {("layer", "samename", 1), ("layer", "fieldset", 4),
                                 ("layer", "fieldset_lab", 1), ("layer", "name_sim", 2),
                                 ("merge", "overlap", 5), ("merge", "overlap_lab", 1)})
        latest = {}
        for r in rows:
            self.assertEqual(len(r["impl_sha"]), 12)
            latest[r["name"]] = latest.get(r["name"], False) or r["latest"]
            for v in r["params"].values():
                self.assertIn("default", v)
        self.assertTrue(all(latest.values()), latest)
        p = dv(self.repo, "layers")
        self.assertIn("samename@1", p.stdout)
        self.assertIn("overlap@5", p.stdout)

        p = dv(self.repo, "adapters", "--json")
        names = [r["name"] for r in json.loads(p.stdout)]
        self.assertEqual(names, ["prebuilt", "scip-python", "scip-typescript"])
        p = dv(self.repo, "adapters")
        self.assertIn("prebuilt", p.stdout)

    def test_config_show_defaults(self):
        p = dv(self.repo, "config", "show", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        pub = json.loads(p.stdout)
        self.assertEqual(len(pub["fingerprint"]), 12)
        self.assertEqual(pub["versions"]["candidates"], 2)
        self.assertEqual([l["name"] for l in pub["layers"]], ["samename", "fieldset"])
        for layer in pub["layers"]:
            self.assertTrue(all(v == "default" for v in layer["param_sources"].values()))
        self.assertEqual(pub["bundle"]["params"]["context"], 15)
        self.assertEqual(pub["merge"]["params"]["cross_layer_overlap_min"], 0.5)
        self.assertEqual(pub["judge"]["retries"], 1)
        self.assertEqual(pub["adapter"]["node_heap_mb"], 8192)
        p = dv(self.repo, "config", "show")
        self.assertIn("fingerprint", p.stdout)
        self.assertIn("samename@1", p.stdout)

    def test_config_show_overrides_and_sources(self):
        self._write_config({
            "layers": [{"name": "fieldset", "params": {"top": 50}}],
            "merge": {"name": "overlap", "params": {"max_members": 5}},
            "bundle": {"context": 3},
        })
        pub = json.loads(dv(self.repo, "config", "show", "--json").stdout)
        layer = pub["layers"][0]
        self.assertEqual(layer["name"], "fieldset")
        self.assertEqual(layer["params"]["top"], 50)
        self.assertEqual(layer["param_sources"]["top"], "config")
        self.assertEqual(layer["param_sources"]["min_shared"], "default")
        self.assertEqual(pub["merge"]["params"]["max_members"], 5)
        self.assertEqual(pub["merge"]["param_sources"]["max_members"], "config")
        self.assertEqual(pub["bundle"]["params"]["context"], 3)
        self.assertEqual(pub["bundle"]["param_sources"]["context"], "config")
        base = json.loads(dv(self.repo, "config", "show", "--json").stdout)
        os.remove(os.path.join(self.repo, "divergence.json"))
        default_fp = json.loads(dv(self.repo, "config", "show", "--json").stdout)["fingerprint"]
        self.assertNotEqual(pub["fingerprint"], default_fp)
        self.assertEqual(base["fingerprint"], pub["fingerprint"])

    def test_config_errors(self):
        self._write_config({"bundle": {"nope": 1}})
        p = dv(self.repo, "config", "show", "--json")
        self.assertEqual(p.returncode, 2)
        self.assertIn("未知参数", p.stderr)
        self._write_config({"layers": [{"name": "fieldset", "params": {"top": 0}}]})
        p = dv(self.repo, "config", "show")
        self.assertEqual(p.returncode, 2)
        self.assertIn("小于下限", p.stderr)
        self._write_config({"index": {"profile": "cobol"}})
        p = dv(self.repo, "config", "show")
        self.assertEqual(p.returncode, 2)
        self.assertIn("语言档案", p.stderr)

    def test_doctor_missing_and_ready(self):
        # 用最小 PATH 隔离本机已安装的 scip-typescript，保证「缺工具」场景可测
        clean = {"PATH": "/usr/bin:/bin"}
        p = dv(self.repo, "doctor", "--json", env=clean)
        self.assertEqual(p.returncode, 3)
        rows = {r["check"]: r for r in json.loads(p.stdout)}
        self.assertFalse(rows["adapter"]["ok"])
        self.assertTrue(rows["python"]["ok"])
        p = dv(self.repo, "doctor", env=clean)
        self.assertEqual(p.returncode, 3)
        self.assertIn("[FAIL]", p.stdout)
        self._write_config({"adapter": {"path": "index.json"}})
        p = dv(self.repo, "doctor", "--json")
        self.assertEqual(p.returncode, 0, p.stdout)

    # ---------- scan ----------

    def test_scan_text_json_quiet(self):
        p = dv(self.repo, "scan", "--index", "index.json", "--quiet")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stderr, "")
        self.assertIn("候选 1 组，材料包 1 份", p.stdout)
        p = dv(self.repo, "scan", "--index", "index.json", "--quiet", "--json")
        info = json.loads(p.stdout)
        self.assertEqual(info["candidates"], 1)
        self.assertEqual(info["bundles"], 1)
        self.assertEqual(info["versions"]["candidates"], 2)
        self.assertEqual([l["name"] for l in info["layers"]], ["samename", "fieldset"])
        self.assertEqual(info["merge"]["name"], "overlap")
        self.assertEqual(len(info["fingerprint"]), 12)
        self.assertIn("total_sec", info["timings"])
        self.assertIn("peak_rss_mb", info)
        row = self._cand()
        self.assertEqual(row["cid"], "c001")
        self.assertEqual(len(row["key"]), 16)
        self.assertEqual(row["layers"], ["fieldset", "samename"])
        self.assertEqual({s["name"] for s in row["sources"]}, {"fieldset", "samename"})
        self.assertEqual({s["name"]: s["version"] for s in row["sources"]},
                         {"fieldset": 4, "samename": 1})
        self.assertEqual(row["size"], 3)

    def test_scan_flags(self):
        p = self._scan("--layers", "samename@1", "--json")
        info = json.loads(p.stdout)
        self.assertEqual([(l["name"], l["version"]) for l in info["layers"]],
                         [("samename", 1)])
        self.assertEqual(info["candidates"], 1)
        p = self._scan("--layers", "fieldset@4", "--merge", "overlap@5", "--json")
        info = json.loads(p.stdout)
        self.assertEqual([l["name"] for l in info["layers"]], ["fieldset"])
        # 复用索引
        p = self._scan("--skip-index", "--json")
        self.assertEqual(json.loads(p.stdout)["candidates"], 1)
        # 只写一份材料包 / 无类型
        p = dv(self.repo, "scan", "--index", "index.json", "--bundles", "0",
               "--no-types", "--quiet", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIs(json.loads(p.stdout)["bundle"]["types"], False)

    def test_scan_errors(self):
        p = dv(self.repo, "scan", "--index", "missing.json")
        self.assertEqual(p.returncode, 3)
        self.assertIn("找不到索引", p.stderr)
        p = dv(self.repo, "scan", "--index", "index.json", "--layers", "nope@1")
        self.assertEqual(p.returncode, 2)
        self.assertIn("未知算法", p.stderr)
        p = dv(self.repo, "scan", "--index", "index.json", "--layers", "fieldset@9")
        self.assertEqual(p.returncode, 2)
        self.assertIn("没有版本", p.stderr)
        p = dv(self.repo, "scan", "--index", "index.json", "--merge", "nope")
        self.assertEqual(p.returncode, 2)
        p = dv(self.repo, "scan", "--index", "index.json", "--layers", "samename@x")
        self.assertEqual(p.returncode, 2)
        self.assertIn("版本号必须是整数", p.stderr)
        self._write_config({"adapter": {"name": "nope"}})
        p = dv(self.repo, "scan")
        self.assertEqual(p.returncode, 3)
        self.assertIn("未知适配器", p.stderr)
        os.remove(os.path.join(self.repo, "divergence.json"))
        p = dv(self.repo, "scan")           # 默认 scip-typescript，但没有工具链
        self.assertEqual(p.returncode, 3)
        self.assertIn("scip-typescript", p.stderr)

    # ---------- judge ----------

    def test_judge_dry_run_and_errors(self):
        self._scan()
        p = dv(self.repo, "judge", "--dry-run")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("待判断 1 组", p.stdout)
        self.assertIn("c001", p.stdout)
        p = dv(self.repo, "judge", "--only", "c999", "--dry-run")
        self.assertEqual(p.returncode, 2)
        self.assertIn("没有这些候选", p.stderr)
        p = dv(self.repo, "judge")
        self.assertEqual(p.returncode, 2)
        self.assertIn("endpoint", p.stderr)

    def test_judge_end_to_end_and_skip(self):
        self._scan()
        cand = self._cand()
        key = cand["key"]
        p, n = _run_stub(self.repo, ["--json"])
        self.assertEqual(p.returncode, 1, p.stderr)      # 判出「要处理」
        self.assertEqual(n, 1)
        req = _StubHandler.requests[0]
        self.assertEqual(req["path"], "/v1/chat/completions")
        self.assertEqual(req["body"]["model"], "stub")
        user = req["body"]["messages"][1]["content"]
        self.assertIn("候选号：c001（key=%s）" % key, user)
        self.assertIn("# 分叉候选 %s" % key, user)
        # 判断按 key 落盘，带 key/cid/bundle_sha/versions
        vpath = os.path.join(self.repo, ".divergence", "work", "50-judge", key + ".json")
        with open(vpath, encoding="utf-8") as fh:
            doc = json.load(fh)
        self.assertEqual(doc["key"], key)
        self.assertEqual(doc["cid"], "c001")
        self.assertEqual(len(doc["bundle_sha"]), 40)
        self.assertEqual(doc["versions"], {"judge": 2})
        self.assertEqual(len(doc["prompt_sha"]), 40)
        self.assertEqual(doc["model"], "stub")
        out = json.loads(p.stdout)
        self.assertEqual(out["judged"], 1)
        self.assertEqual(out["failed"], 0)
        states = os.path.join(self.repo, ".divergence", "work", "50-judge", "states.json")
        with open(states, encoding="utf-8") as fh:
            st = json.load(fh)
        self.assertEqual(st["by_cid"]["c001"], "要处理")
        self.assertEqual(st["by_key"][key], "要处理")
        # 材料包没变 -> 跳过，不再请求
        p, n = _run_stub(self.repo, [])
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(n, 0)

    def test_judge_only_by_key(self):
        self._scan()
        key = self._cand()["key"]
        p = dv(self.repo, "judge", "--dry-run", "--only", key)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("待判断 1 组", p.stdout)

    def test_judge_retries_once_on_invalid_reply(self):
        self._scan()
        p, n = _run_stub(self.repo, ["--json"], replies=["这不是 JSON"])
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(n, 2)
        self.assertIn("上一次输出不合规",
                      _StubHandler.requests[1]["body"]["messages"][1]["content"])
        self.assertEqual(json.loads(p.stdout)["judged"], 1)

    def test_judge_fails_after_invalid_replies(self):
        self._scan()
        p, n = _run_stub(self.repo, ["--json"], replies=["nope", "still nope"])
        self.assertEqual(p.returncode, 4, p.stderr)
        self.assertEqual(n, 2)
        out = json.loads(p.stdout)
        self.assertEqual(out["failed"], 1)
        key = self._cand()["key"]
        self.assertIn("格式不合规", out["results"][key]["error"])

    # ---------- verdict ----------

    def test_verdict_validation_and_clear(self):
        self._scan()
        bad = [
            ("c001", "--verdict", "nope"),
            ("c001", "--verdict", "fork", "--consistent", "maybe"),
            ("c001", "--verdict", "fork", "--severity", "huge"),
            ("c999", "--verdict", "fork"),
            ("c001,c002", "--verdict", "fork"),
        ]
        for args in bad:
            p = dv(self.repo, "verdict", *args)
            self.assertEqual(p.returncode, 2, args)
        p = dv(self.repo, "verdict", "c001", "--verdict", "fork", "--consistent", "no",
               "--severity", "high", "--note", "n", "--author", "me", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout)
        self.assertEqual(out["state"], "要处理")
        self.assertEqual(out["cid"], "c001")
        key = self._cand()["key"]
        self.assertEqual(out["key"], key)
        # 用 key 也能定位
        p = dv(self.repo, "verdict", key, "--verdict", "fork", "--consistent", "yes",
               "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["state"], "一致")
        # 清除 -> 未判断
        p = dv(self.repo, "verdict", "c001", "--clear", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["state"], "未判断")
        p = dv(self.repo, "verdict", "c001", "--verdict", "fork", "--consistent", "no")
        self.assertIn("人工结论已记录", p.stdout)

    # ---------- snapshot / report / diff ----------

    def test_report_and_diff_formats(self):
        self._scan()
        p = dv(self.repo, "snapshot", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        snap = json.loads(p.stdout)["snapshot"]["name"]
        meta = json.loads(p.stdout)["meta"]
        self.assertEqual(meta["versions"]["candidates"], 2)
        self.assertEqual(meta["algorithms"]["merge"]["name"], "overlap")

        p = dv(self.repo, "report")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("快照 20", p.stdout)
        self.assertIn("未判断 1", p.stdout)
        p = dv(self.repo, "report", "--format", "md")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("# 分叉扫描报告", p.stdout)
        p = dv(self.repo, "report", "--format", "json")
        doc = json.loads(p.stdout)
        self.assertEqual(doc["forks"][0]["key"], self._cand()["key"])
        self.assertEqual(doc["forks"][0]["sources"][0]["version"], 4)
        p = dv(self.repo, "report", "--snapshot", "no-such-snapshot")
        self.assertEqual(p.returncode, 2)
        self.assertIn("找不到快照", p.stderr)

        p = dv(self.repo, "diff", snap, snap)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("对比", p.stdout)
        p = dv(self.repo, "diff", snap, snap, "--format", "md")
        self.assertIn("```text", p.stdout)
        p = dv(self.repo, "diff", snap, snap, "--format", "json")
        doc = json.loads(p.stdout)
        self.assertTrue(doc["comparable"])
        self.assertEqual(doc["match_overlap_min"], 0.5)
        p = dv(self.repo, "diff", snap, snap, "--match-overlap-min", "0.9")
        self.assertEqual(p.returncode, 0, p.stderr)
        p = dv(self.repo, "diff", "nosuch-a", snap)
        self.assertEqual(p.returncode, 2)
        self.assertIn("找不到快照", p.stderr)
        p = dv(self.repo, "diff", snap, snap, "--match-overlap-min", "2")
        self.assertEqual(p.returncode, 2)
        self.assertIn("大于上限", p.stderr)

    def test_verdict_makes_report_fail_and_unrelated_passes(self):
        self._scan()
        dv(self.repo, "verdict", "c001", "--verdict", "fork", "--consistent", "no")
        dv(self.repo, "snapshot", "--quiet")
        self.assertEqual(dv(self.repo, "report").returncode, 1)
        dv(self.repo, "verdict", "c001", "--verdict", "unrelated")
        dv(self.repo, "snapshot", "--quiet")
        self.assertEqual(dv(self.repo, "report").returncode, 0)

    # ---------- 只读命令 / 配置 / 边界修复 ----------

    def test_readonly_commands_create_no_workdir(self):
        work = os.path.join(self.repo, ".divergence")
        p = dv(self.repo, "report")
        self.assertEqual(p.returncode, 2)
        self.assertFalse(os.path.exists(work))
        p = dv(self.repo, "diff", "a", "b")
        self.assertEqual(p.returncode, 2)
        self.assertFalse(os.path.exists(work))
        p = dv(self.repo, "config", "show", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertFalse(os.path.exists(work))
        p = dv(self.repo, "eval")
        self.assertEqual(p.returncode, 2)
        self.assertFalse(os.path.exists(work))

    def test_config_without_subcommand(self):
        p = dv(self.repo, "config")
        self.assertEqual(p.returncode, 2)
        self.assertIn("config", p.stderr)

    def test_unknown_profile_allowed_when_types_disabled(self):
        self._write_config({"index": {"profile": "python"}, "bundle": {"types": False}})
        p = dv(self.repo, "config", "show", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["index"]["profile"], "python")
        p = dv(self.repo, "scan", "--index", "index.json", "--quiet", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIs(json.loads(p.stdout)["bundle"]["types"], False)
        bdir = os.path.join(self.repo, ".divergence", "work", "40-bundles")
        md = [n for n in os.listdir(bdir) if n.endswith(".md")][0]
        with open(os.path.join(bdir, md), encoding="utf-8") as fh:
            self.assertNotIn("## 类型定义", fh.read())
        self._write_config({"index": {"profile": "python"}})
        p = dv(self.repo, "scan", "--index", "index.json")
        self.assertEqual(p.returncode, 2)
        self.assertIn("语言档案", p.stderr)

    def test_cli_layer_override_keeps_config_params(self):
        self._write_config({
            "layers": [{"name": "fieldset", "params": {"top": 3}}],
            "merge": {"name": "overlap", "params": {"max_members": 7}},
        })
        p = dv(self.repo, "scan", "--index", "index.json", "--quiet", "--json",
               "--layers", "fieldset@4", "--merge", "overlap@5")
        self.assertEqual(p.returncode, 0, p.stderr)
        info = json.loads(p.stdout)
        self.assertEqual(info["layers"][0]["params"]["top"], 3)
        self.assertEqual(info["layers"][0]["version"], 4)
        self.assertEqual(info["merge"]["params"]["max_members"], 7)

    def test_judge_skips_candidates_without_material(self):
        self._scan()
        bundles = os.path.join(self.repo, ".divergence", "work", "40-bundles",
                               "bundles.json")
        with open(bundles, "w", encoding="utf-8") as fh:
            json.dump({}, fh)
        p = dv(self.repo, "judge", "--dry-run")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("无材料包 1 组", p.stdout)
        p = dv(self.repo, "judge")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("没有材料包", p.stderr)
        p = dv(self.repo, "judge", "--only", "c001", "--quiet")
        self.assertEqual(p.returncode, 2)
        self.assertIn("没有材料包", p.stderr)

    def test_scan_cleans_stale_layer_dirs_and_resets(self):
        self._scan()
        ldir = os.path.join(self.repo, ".divergence", "work", "20-layers")
        self.assertEqual(sorted(os.listdir(ldir)),
                         ["fieldset@4", "merge-overlap@5", "samename@1"])
        with open(os.path.join(ldir, "fieldset@4", "junk.txt"), "w") as fh:
            fh.write("x")
        p = dv(self.repo, "scan", "--index", "index.json", "--layers", "samename@1",
               "--quiet")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(sorted(os.listdir(ldir)),
                         ["merge-overlap@5", "samename@1"])
        with open(os.path.join(ldir, "samename@1", "stale.txt"), "w") as fh:
            fh.write("x")
        self._scan()
        self.assertEqual(os.listdir(os.path.join(ldir, "samename@1")),
                         ["diagnostics.json"])

    def test_algorithm_contract_and_runtime_errors_become_exit2(self):
        from divergence import algorithms, cli

        algo = algorithms.get("layer", "samename", 1)
        orig = algo.run
        buf = io.StringIO()
        try:
            algo.run = lambda data, params: {"groups": [
                {"members": ["bad"], "score": 1.0, "evidence": ""}]}
            with contextlib.redirect_stderr(buf):
                with self.assertRaises(SystemExit) as cm:
                    cli.main(["scan", "--repo", self.repo, "--index",
                              os.path.join(self.repo, "index.json"), "--quiet"])
            self.assertEqual(cm.exception.code, 2)
            self.assertIn("输出违反合同", buf.getvalue())

            def boom(data, params):
                raise RuntimeError("boom")

            algo.run = boom
            buf = io.StringIO()
            with contextlib.redirect_stderr(buf):
                with self.assertRaises(SystemExit) as cm:
                    cli.main(["scan", "--repo", self.repo, "--index",
                              os.path.join(self.repo, "index.json"), "--quiet"])
            self.assertEqual(cm.exception.code, 2)
            self.assertIn("运行失败", buf.getvalue())
            self.assertIn("boom", buf.getvalue())
        finally:
            algo.run = orig

    def test_doctor_reports_config_error(self):
        self._write_config({"judge": {"parallel": 0}})
        p = dv(self.repo, "doctor", "--json")
        self.assertEqual(p.returncode, 3)
        rows = {r["check"]: r for r in json.loads(p.stdout)}
        self.assertFalse(rows["config"]["ok"])
        self.assertIn("必须", rows["config"]["detail"])

    def test_no_subcommand_prints_help(self):
        p = dv(self.repo)
        self.assertEqual(p.returncode, 2)
        self.assertIn("usage: dv", p.stderr)


if __name__ == "__main__":
    unittest.main()
