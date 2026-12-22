"""模型调用：OpenAI 兼容的 /chat/completions（任意兼容服务都行）。

只负责发请求和取回文本；格式校验、状态、落盘由 judge 与 CLI 管。
"""
import hashlib
import json
import os
import urllib.error
import urllib.request

PROMPT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompt.md")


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
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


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
    req = urllib.request.Request(
        _url(endpoint),
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer %s" % (api_key or ""),
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:500]
        raise ProviderError("HTTP %d：%s" % (exc.code, body))
    except urllib.error.URLError as exc:
        raise ProviderError("连不上 %s：%s" % (endpoint, exc))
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
