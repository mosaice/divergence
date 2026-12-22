import json
import unittest
import urllib.error
from unittest import mock

from tests.helpers import SRC  # noqa: F401

from divergence.judge import provider


class _Resp(object):
    def __init__(self, body):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _HTTPError(urllib.error.HTTPError):
    def __init__(self, code, body):
        urllib.error.HTTPError.__init__(self, "http://x/v1/chat/completions", code, "err", {}, None)
        self._body = body

    def read(self):
        return self._body


class UrlTest(unittest.TestCase):
    def test_url_join(self):
        self.assertEqual(provider._url("http://x/v1/"), "http://x/v1/chat/completions")
        self.assertEqual(provider._url("http://x/v1"), "http://x/v1/chat/completions")
        self.assertEqual(provider._url("http://x/v1/chat/completions"),
                         "http://x/v1/chat/completions")
        with self.assertRaises(provider.ProviderError):
            provider._url("")
        with self.assertRaises(provider.ProviderError):
            provider._url(None)


class CompleteTest(unittest.TestCase):
    def test_missing_model(self):
        with self.assertRaises(provider.ProviderError) as ctx:
            provider.complete("http://x/v1", "k", "", "sys", "usr")
        self.assertIn("judge.model", str(ctx.exception))

    def test_success_builds_request(self):
        reply = {"choices": [{"message": {"content": "```json\n{\"verdict\": \"fork\"}\n```"}}]}
        with mock.patch("divergence.judge.provider.urllib.request.urlopen",
                        return_value=_Resp(json.dumps(reply).encode("utf-8"))) as m:
            out = provider.complete("http://x/v1", "sk-1", "m1", "SYS", "USR", timeout=7)
        self.assertIn("verdict", out)
        req = m.call_args[0][0]
        self.assertEqual(req.full_url, "http://x/v1/chat/completions")
        self.assertEqual(req.headers.get("Authorization"), "Bearer sk-1")
        body = json.loads(req.data.decode("utf-8"))
        self.assertEqual(body["model"], "m1")
        self.assertEqual(body["temperature"], 0)
        self.assertEqual([x["role"] for x in body["messages"]], ["system", "user"])
        self.assertEqual(body["messages"][0]["content"], "SYS")
        self.assertEqual(m.call_args[1]["timeout"], 7)

    def test_http_error_is_provider_error(self):
        err = _HTTPError(500, b'{"error": "boom"}')
        with mock.patch("divergence.judge.provider.urllib.request.urlopen", side_effect=err):
            with self.assertRaises(provider.ProviderError) as ctx:
                provider.complete("http://x/v1", "k", "m", "s", "u")
        self.assertIn("HTTP 500", str(ctx.exception))
        self.assertIn("boom", str(ctx.exception))

    def test_url_error_is_provider_error(self):
        with mock.patch("divergence.judge.provider.urllib.request.urlopen",
                        side_effect=urllib.error.URLError("refused")):
            with self.assertRaises(provider.ProviderError) as ctx:
                provider.complete("http://x/v1", "k", "m", "s", "u")
        self.assertIn("连不上", str(ctx.exception))

    def test_unexpected_reply_shape(self):
        with mock.patch("divergence.judge.provider.urllib.request.urlopen",
                        return_value=_Resp(b'{"nope": 1}')):
            with self.assertRaises(provider.ProviderError) as ctx:
                provider.complete("http://x/v1", "k", "m", "s", "u")
        self.assertIn("chat/completions", str(ctx.exception))

    def test_system_prompt_is_loaded(self):
        text = provider.system_prompt()
        self.assertIn("verdict", text)
        self.assertIn("extra_reads", text)
        self.assertIn("R-A 组边界", text)
        self.assertIn("R-B inconsistent 边界", text)
        self.assertIn("R-C 同规则 vs 并行实现", text)

    def test_prompt_sha_and_usage_meta(self):
        sha = provider.prompt_sha()
        self.assertEqual(len(sha), 40)
        self.assertEqual(sha, provider.prompt_sha())
        reply = {"choices": [{"message": {"content": "{}"}}],
                 "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}}
        with mock.patch("divergence.judge.provider.urllib.request.urlopen",
                        return_value=_Resp(json.dumps(reply).encode("utf-8"))):
            text, usage = provider.complete_meta("http://x/v1", "k", "m", "s", "u")
        self.assertEqual(text, "{}")
        self.assertEqual(usage["total_tokens"], 12)


if __name__ == "__main__":
    unittest.main()
