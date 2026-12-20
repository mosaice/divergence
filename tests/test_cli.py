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

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n).decode("utf-8"))
        _StubHandler.requests.append({"path": self.path, "body": body})
        content = "```json\n%s\n```" % json.dumps(GOOD_REPLY, ensure_ascii=False)
        out = json.dumps({"choices": [{"message": {"content": content}}]}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args):
        pass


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


if __name__ == "__main__":
    unittest.main()
