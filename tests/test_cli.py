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
    """起本地 stub 服务跑 dv judge；返回 (proc, 请求次数)。"""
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
        self.tmp = tempfile.mkdtemp(prefix="fw_cli_")
        self.repo = copy_tiny(os.path.join(self.tmp, "repo"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_layers_and_adapters(self):
        p = dv(self.repo, "layers", "--json")
        self.assertEqual(p.returncode, 0)
        self.assertEqual([r["name"] for r in json.loads(p.stdout)], ["samename", "fieldset"])
        p = dv(self.repo, "adapters", "--json")
        names = [r["name"] for r in json.loads(p.stdout)]
        self.assertIn("scip-typescript", names)
        self.assertIn("prebuilt", names)

    def test_doctor_reports_missing_toolchain(self):
        p = dv(self.repo, "doctor", "--json")
        self.assertEqual(p.returncode, 3)          # 默认适配器没有工具链 -> 退出码 3
        rows = {r["check"]: r for r in json.loads(p.stdout)}
        self.assertFalse(rows["adapter"]["ok"])
        self.assertTrue(rows["python"]["ok"])
        # 用 conftest 配置 prebuilt 后就绪
        with open(os.path.join(self.repo, "divergence.json"), "w") as fh:
            json.dump({"adapter": {"path": "index.json"}}, fh)
        p = dv(self.repo, "doctor", "--json")
        self.assertEqual(p.returncode, 0, p.stdout)

    def test_scan_text_and_quiet(self):
        p = dv(self.repo, "scan", "--index", "index.json", "--quiet")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("候选 1 组", p.stdout)
        self.assertEqual(p.stderr, "")
        # candidates.jsonl 每行一个候选，带 key / cid / members
        path = os.path.join(self.repo, ".divergence", "work", "30-candidates", "candidates.jsonl")
        with open(path, encoding="utf-8") as fh:
            row = json.loads(fh.readline())
        self.assertEqual(row["cid"], "c001")
        self.assertEqual(len(row["key"]), 16)
        self.assertEqual(row["layers"], ["samename", "fieldset"])

    def test_judge_dry_run(self):
        dv(self.repo, "scan", "--index", "index.json", "--quiet")
        p = dv(self.repo, "judge", "--dry-run")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("待判断 1 组", p.stdout)

    def test_judge_requires_endpoint(self):
        dv(self.repo, "scan", "--index", "index.json", "--quiet")
        p = dv(self.repo, "judge")
        self.assertEqual(p.returncode, 2)
        self.assertIn("endpoint", p.stderr)

    def test_usage_error_is_exit_2(self):
        p = dv(self.repo, "scan", "--index", "missing.json")
        self.assertEqual(p.returncode, 3)          # prebuilt 找不到索引 -> 缺前置条件

    def test_judge_end_to_end_with_stub_server(self):
        dv(self.repo, "scan", "--index", "index.json", "--quiet")
        _StubHandler.requests.clear()
        server = HTTPServer(("127.0.0.1", 0), _StubHandler)
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        try:
            endpoint = "http://127.0.0.1:%d/v1" % server.server_address[1]
            p = dv(self.repo, "judge", "--endpoint", endpoint, "--model", "stub",
                   "--quiet")
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(p.returncode, 1, p.stderr)   # 判出要处理 -> 退出码 1
        req = _StubHandler.requests[0]
        self.assertEqual(req["path"], "/v1/chat/completions")
        self.assertEqual(req["body"]["model"], "stub")
        self.assertIn("候选号：c001", req["body"]["messages"][1]["content"])
        self.assertIn("# c001 分叉候选", req["body"]["messages"][1]["content"])

        vpath = os.path.join(self.repo, ".divergence", "work", "50-judge", "c001.json")
        with open(vpath, encoding="utf-8") as fh:
            doc = json.load(fh)
        self.assertEqual(doc["model"], "stub")
        self.assertEqual(len(doc["bundle_sha"]), 40)

        states = os.path.join(self.repo, ".divergence", "work", "50-judge", "states.json")
        with open(states, encoding="utf-8") as fh:
            st = json.load(fh)
        self.assertEqual(st["by_cid"]["c001"], "要处理")

        # 再跑一次：材料包没变 -> 跳过，不重复请求
        _StubHandler.requests.clear()
        server = HTTPServer(("127.0.0.1", 0), _StubHandler)
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        try:
            endpoint = "http://127.0.0.1:%d/v1" % server.server_address[1]
            p = dv(self.repo, "judge", "--endpoint", endpoint, "--model", "stub",
                   "--quiet")
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(len(_StubHandler.requests), 0)


    # ---------------- 新增：judge 重试 / 失败 / 参数校验 ----------------

    def test_judge_retries_once_on_invalid_reply(self):
        dv(self.repo, "scan", "--index", "index.json", "--quiet")
        p, n = _run_stub(self.repo, ["--json"], replies=["这不是 JSON"])
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(n, 2)                       # 第一次不合规 -> 重问一次
        out = json.loads(p.stdout)
        self.assertEqual(out["judged"], 1)
        self.assertEqual(out["failed"], 0)
        # 第二次请求里带上了“上一次输出不合规”的纠正提示
        self.assertIn("上一次输出不合规", _StubHandler.requests[1]["body"]["messages"][1]["content"])

    def test_judge_fails_after_two_invalid_replies(self):
        dv(self.repo, "scan", "--index", "index.json", "--quiet")
        p, n = _run_stub(self.repo, ["--json"], replies=["nope", "still nope"])
        self.assertEqual(p.returncode, 4, p.stderr)
        self.assertEqual(n, 2)
        out = json.loads(p.stdout)
        self.assertEqual(out["failed"], 1)
        self.assertIn("格式不合规", out["results"]["c001"]["error"])

    def test_judge_only_unknown_cid(self):
        dv(self.repo, "scan", "--index", "index.json", "--quiet")
        p = dv(self.repo, "judge", "--only", "c999", "--dry-run")
        self.assertEqual(p.returncode, 2)
        self.assertIn("没有这些候选号", p.stderr)

    def test_judge_dry_run_with_empty_verdict_dir_json(self):
        dv(self.repo, "scan", "--index", "index.json", "--quiet")
        p = dv(self.repo, "judge", "--dry-run")
        self.assertIn("c001", p.stdout)

    # ---------------- 新增：verdict 校验 / 清除 ----------------

    def test_verdict_validation_and_clear(self):
        dv(self.repo, "scan", "--index", "index.json", "--quiet")
        bad = [
            ("c001", "--verdict", "nope"),
            ("c001", "--verdict", "fork", "--consistent", "maybe"),
            ("c001", "--verdict", "fork", "--severity", "huge"),
            ("c999", "--verdict", "fork"),
        ]
        for args in bad:
            p = dv(self.repo, "verdict", *args)
            self.assertEqual(p.returncode, 2, args)
        p = dv(self.repo, "verdict", "c001", "--verdict", "fork", "--consistent", "no",
               "--severity", "high", "--note", "n", "--author", "me", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["state"], "要处理")
        # 只允许一次一个候选号
        p = dv(self.repo, "verdict", "c001", "c002")
        self.assertEqual(p.returncode, 2)
        # 清除人工结论 -> 回到未判断
        p = dv(self.repo, "verdict", "c001", "--clear", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["state"], "未判断")
        with open(os.path.join(self.repo, ".divergence", "work", "50-judge",
                               "states.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["by_cid"]["c001"], "未判断")

    def test_verdict_text_output(self):
        dv(self.repo, "scan", "--index", "index.json", "--quiet")
        p = dv(self.repo, "verdict", "c001", "--verdict", "unrelated",
               "--consistent", "unknown")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("人工结论已记录", p.stdout)

    # ---------------- 新增：scan 参数与错误 ----------------

    def test_scan_flags_and_errors(self):
        p = dv(self.repo, "scan", "--index", "index.json", "--layers", "nope")
        self.assertEqual(p.returncode, 2)
        self.assertIn("未知的层", p.stderr)

        p = dv(self.repo, "scan", "--index", "index.json", "--layers", "samename", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout)
        self.assertEqual(out["layers"], ["samename"])
        self.assertEqual(out["candidates"], 1)
        self.assertIn("total_sec", out["timings"])
        self.assertIn("index_sec", out["timings"])
        self.assertIn("peak_rss_mb", out)

        # 复用索引
        p = dv(self.repo, "scan", "--index", "index.json", "--skip-index", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["candidates"], 1)

        # 语言档案不存在：开类型定义时就报用法错；关掉就正常
        with open(os.path.join(self.repo, "divergence.json"), "w", encoding="utf-8") as fh:
            json.dump({"index": {"profile": "cobol"}}, fh)
        p = dv(self.repo, "scan", "--index", "index.json")
        self.assertEqual(p.returncode, 2)
        self.assertIn("语言档案", p.stderr)
        p = dv(self.repo, "scan", "--index", "index.json", "--no-types", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)

        # 未知适配器
        with open(os.path.join(self.repo, "divergence.json"), "w", encoding="utf-8") as fh:
            json.dump({"adapter": {"name": "nope"}}, fh)
        p = dv(self.repo, "scan")
        self.assertEqual(p.returncode, 3)
        self.assertIn("未知适配器", p.stderr)
        os.remove(os.path.join(self.repo, "divergence.json"))

    def test_scan_requires_available_adapter(self):
        p = dv(self.repo, "scan")          # 默认 scip-typescript，但没有工具链
        self.assertEqual(p.returncode, 3)
        self.assertIn("scip-typescript", p.stderr)

    def test_scan_text_output(self):
        p = dv(self.repo, "scan", "--index", "index.json")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("候选 1 组，材料包 1 份", p.stdout)

    # ---------------- 新增：report / diff / doctor 文本输出 ----------------

    def test_report_formats_and_bad_snapshot(self):
        dv(self.repo, "scan", "--index", "index.json", "--quiet")
        dv(self.repo, "snapshot", "--quiet")
        p = dv(self.repo, "report")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("快照 20", p.stdout)
        self.assertIn("未判断 1", p.stdout)
        p = dv(self.repo, "report", "--format", "md")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("# 分叉扫描报告", p.stdout)
        self.assertIn("## 未判断（1）", p.stdout)
        p = dv(self.repo, "report", "--snapshot", "no-such-snapshot")
        self.assertEqual(p.returncode, 2)
        self.assertIn("找不到快照", p.stderr)

    def test_diff_same_snapshot_text_and_md(self):
        dv(self.repo, "scan", "--index", "index.json", "--quiet")
        snap = json.loads(dv(self.repo, "snapshot", "--json").stdout)["snapshot"]["name"]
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

    def test_doctor_text_layers_adapters_text(self):
        p = dv(self.repo, "doctor")
        self.assertEqual(p.returncode, 3)
        self.assertIn("[FAIL]", p.stdout)
        self.assertIn("adapter", p.stdout)
        p = dv(self.repo, "layers")
        self.assertIn("samename", p.stdout)
        self.assertIn("fieldset", p.stdout)
        p = dv(self.repo, "adapters")
        self.assertIn("scip-typescript", p.stdout)
        self.assertIn("prebuilt", p.stdout)

    def test_no_subcommand_prints_help(self):
        p = dv(self.repo)
        self.assertEqual(p.returncode, 2)
        self.assertIn("usage: dv", p.stderr)


if __name__ == "__main__":
    unittest.main()
