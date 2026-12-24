"""模型调用：OpenAI 兼容的 /chat/completions（任意兼容服务都行）。

只负责发请求和取回文本；格式校验、状态、落盘由 judge 与 CLI 管。
"""
import hashlib
import json
import os
import urllib.error
import urllib.parse
import urllib.request

PROMPT_PATH = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", "spec", "judge-prompt.md"))
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
_MAX_ERROR_BYTES = 4096


class ProviderError(Exception):
    """调用失败。"""


def system_prompt():
    with open(PROMPT_PATH, encoding="utf-8") as fh:
        return fh.read()


def prompt_sha():
    """冻结 prompt 的审计指纹（sha1 40 hex）：prompt 改了 → 旧 AI 判断 stale。"""
    return hashlib.sha1(system_prompt().encode("utf-8")).hexdigest()


def _url(endpoint):
    base = (endpoint or "").rstrip("/")
    if not base:
        raise ProviderError("没有配置 judge.endpoint")
    parsed = urllib.parse.urlparse(base)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ProviderError("非法 judge.endpoint（仅允许 http/https）：%s" % endpoint)
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


class _NoAuthRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new_parsed = urllib.parse.urlparse(newurl)
        if new_parsed.scheme not in ("http", "https") or not new_parsed.netloc:
            raise urllib.error.URLError("拒绝重定向到非 http/https 地址：%s" % newurl)
        new_req = urllib.request.HTTPRedirectHandler.redirect_request(
            self, req, fp, code, msg, headers, newurl)
        if new_req is None:
            return None
        old_parsed = urllib.parse.urlparse(req.full_url)
        if (old_parsed.scheme, old_parsed.netloc) != (new_parsed.scheme, new_parsed.netloc):
            for hdr in list(new_req.headers):
                if hdr.lower() == "authorization":
                    new_req.headers.pop(hdr, None)
            for hdr in list(new_req.unredirected_hdrs):
                if hdr.lower() == "authorization":
                    new_req.unredirected_hdrs.pop(hdr, None)
        return new_req


def _open(req, timeout):
    opener = urllib.request.build_opener(_NoAuthRedirectHandler)
    return opener.open(req, timeout=timeout)


def complete_meta(endpoint, api_key, model, system, user, timeout=120):
    """发一次请求，返回 (回复正文, usage)；usage 缺省为空 dict。"""
    if not model:
        raise ProviderError("没有配置 judge.model（或 --model）")
    payload = {
        "model": model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = "Bearer %s" % api_key
    req = urllib.request.Request(
        _url(endpoint),
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with _open(req, timeout=timeout) as resp:
            data = resp.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read(_MAX_ERROR_BYTES).decode("utf-8", "replace")[:500]
        finally:
            if getattr(exc, "fp", None) is not None:
                try:
                    exc.close()
                except (OSError, AttributeError, KeyError):
                    pass
        raise ProviderError("HTTP %d：%s" % (exc.code, body))
    except urllib.error.URLError as exc:
        raise ProviderError("连不上 %s：%s" % (endpoint, exc))
    if len(data) > MAX_RESPONSE_BYTES:
        raise ProviderError("模型响应超过 %d 字节上限" % MAX_RESPONSE_BYTES)
    raw = data.decode("utf-8", "replace")
    try:
        doc = json.loads(raw)
        content = doc["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise ProviderError("回复不是 chat/completions 格式：%s" % raw[:300])
    usage = doc.get("usage")
    if not isinstance(usage, dict):
        usage = {}
    return content, usage


def complete(endpoint, api_key, model, system, user, timeout=120):
    """发一次请求，返回回复正文（兼容旧调用）。"""
    return complete_meta(endpoint, api_key, model, system, user, timeout=timeout)[0]
