import json
import unittest
import urllib.error
from unittest import mock

from divergence.judge import provider

from tests.helpers import SRC  # noqa: F401


class _Resp(object):
    def __init__(self, body):
        self._body = body

    def read(self, n=-1):
        return self._body if n is None or n < 0 else self._body[:n]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _HTTPError(urllib.error.HTTPError):
    def __init__(self, code, body):
        urllib.error.HTTPError.__init__(
            self, "http://x/v1/chat/completions", code, "err", {}, None)  # pyright: ignore[reportArgumentType]
        self._body = body

    def read(self, n=-1):
        return self._body if n is None or n < 0 else self._body[:n]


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
        with self.assertRaises(provider.ProviderError):
            provider._url("file:///etc/passwd")
        with self.assertRaises(provider.ProviderError):
            provider._url("ftp://example.com/v1")


class CompleteTest(unittest.TestCase):
    def test_missing_model(self):
        with self.assertRaises(provider.ProviderError) as ctx:
            provider.complete("http://x/v1", "k", "", "sys", "usr")
        self.assertIn("judge.model", str(ctx.exception))

    def test_success_builds_request(self):
        reply = {"choices": [{"message": {"content": "```json\n{\"verdict\": \"fork\"}\n```"}}]}
        with mock.patch("divergence.judge.provider._open",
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

    def test_empty_api_key_omits_authorization_header(self):
        reply = {"choices": [{"message": {"content": "{}"}}]}
        with mock.patch("divergence.judge.provider._open",
                        return_value=_Resp(json.dumps(reply).encode("utf-8"))) as m:
            provider.complete("http://x/v1", "", "m1", "SYS", "USR")
        req = m.call_args[0][0]
        self.assertNotIn("Authorization", req.headers)

    def test_cross_host_redirect_strips_authorization(self):
        import urllib.error
        import urllib.request
        handler = provider._NoAuthRedirectHandler()
        orig = urllib.request.Request(
            "https://a.example/v1/chat/completions",
            data=b"{}",
            headers={"Authorization": "Bearer secret", "Content-Type": "application/json"},
            method="POST",
        )
        new_req = handler.redirect_request(
            orig, None, 303, "See Other", {}, "https://b.example/v1/chat/completions")  # pyright: ignore[reportArgumentType]
        assert new_req is not None
        self.assertFalse(any(k.lower() == "authorization" for k in new_req.headers))
        self.assertFalse(any(k.lower() == "authorization" for k in new_req.unredirected_hdrs))
        with self.assertRaises(urllib.error.URLError):
            handler.redirect_request(
                orig, None, 302, "Found", {}, "file:///etc/passwd")  # pyright: ignore[reportArgumentType]

    def test_oversized_response_rejected(self):
        big = b"a" * (provider.MAX_RESPONSE_BYTES + 1)
        with mock.patch("divergence.judge.provider._open", return_value=_Resp(big)):
            with self.assertRaises(provider.ProviderError) as ctx:
                provider.complete("http://x/v1", "k", "m", "s", "u")
        self.assertIn("字节上限", str(ctx.exception))

    def test_http_error_is_provider_error(self):
        err = _HTTPError(500, b'{"error": "boom"}')
        with mock.patch("divergence.judge.provider._open", side_effect=err):
            with self.assertRaises(provider.ProviderError) as ctx:
                provider.complete("http://x/v1", "k", "m", "s", "u")
        self.assertIn("HTTP 500", str(ctx.exception))
        self.assertIn("boom", str(ctx.exception))

    def test_url_error_is_provider_error(self):
        with mock.patch("divergence.judge.provider._open",
                        side_effect=urllib.error.URLError("refused")):
            with self.assertRaises(provider.ProviderError) as ctx:
                provider.complete("http://x/v1", "k", "m", "s", "u")
        self.assertIn("连不上", str(ctx.exception))

    def test_unexpected_reply_shape(self):
        with mock.patch("divergence.judge.provider._open",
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
        with mock.patch("divergence.judge.provider._open",
                        return_value=_Resp(json.dumps(reply).encode("utf-8"))):
            text, usage = provider.complete_meta("http://x/v1", "k", "m", "s", "u")
        self.assertEqual(text, "{}")
        self.assertEqual(usage["total_tokens"], 12)


if __name__ == "__main__":
    unittest.main()
