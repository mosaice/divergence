"""配置：仓库根目录的 divergence.json（或 --config 指定）。

这里只放三类东西：
- **选择**：用哪个适配器、哪些算法（`layers` / `merge`）、哪个语言档案；
- **口径**：`index.include/exclude`（哪些路径算手写源码）；
- **运营旋钮**：适配器堆大小、judge 并发/超时/重试（不影响结果身份）。

**算法参数默认值不在 DEFAULTS**：它们归算法自己（`algorithms/*` 的 `PARAMS`）和
`bundle.PARAMS` / `diff.PARAMS`；配置里的 `bundle`、`layers[].params`、`merge.params`
只写覆盖项。密钥只从环境变量读（`judge.api_key_env` 是环境变量名）。
"""
import json
import os
import re

DEFAULTS = {
    "adapter": {
        "name": "auto",
        "toolchain": "",
        "path": "",               # prebuilt 适配器：现成二进制 index.scip 路径
        "node_heap_mb": 8192,     # 运营旋钮：Node 堆上限
    },
    "index": {
        # 「手写源码」口径：include 为空表示保留全部非排除文件，靠 exclude 排除测试与产物目录。
        "include": [],
        "exclude": [
            r"\.test\.", r"\.spec\.", r"/__tests__/", r"/e2e/",
            r"\.generated\.", r"\.d\.ts$", r"/node_modules/", r"/dist/", r"/target/",
            r"/build/", r"/__pycache__/", r"/\.venv/", r"/venv/", r"/vendor/", r"/site/",
            r"^/fixtures/",
            r"(^|/)test_[^/]+\.py$", r"_test\.(py|go|rs)$",
            r"\.test-support\.",
        ],
        # 语言档案（类型声明识别 + 签名扫描，见 profiles.py；auto 按文件扩展名路由）
        "profile": "auto",
    },
    # 不写 version 取该 name 的当前版本；要显式记录行为版本就写 "version": N
    "layers": [
        {"name": "samename"},
        {"name": "fieldset"},
    ],
    "merge": {"name": "overlap"},
    # 只写对 bundle.PARAMS 的覆盖（context / member_lines / max_members / max_lines / types / limit）
    "bundle": {},
    "judge": {
        "endpoint": "",           # OpenAI 兼容服务的 /v1 根
        "model": "",
        "api_key_env": "OPENAI_API_KEY",
        "parallel": 4,            # 运营旋钮
        "timeout_sec": 120,       # 运营旋钮
        "retries": 1,             # 运营旋钮：格式不合规/调用失败时重问次数
    },
    "ledger": {
        "feedback_path": "",      # 可选：仓库内相对路径，空则用工作目录内 feedback.jsonl
    },
}

_ENV_TOOLCHAIN = ("DIVERGENCE_TOOLCHAIN", "DV_TOOLCHAIN")


def _merge(base, over):
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            out[k] = _merge(base[k], v)
        elif isinstance(v, dict):
            out[k] = _merge({}, v)
        else:
            out[k] = v
    return out


_SECRET_EXACT_ENV = frozenset({
    "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "AI_REVIEW_API_KEY",
    "GITHUB_TOKEN", "GH_TOKEN",
})
_SECRET_SUFFIX_ENV = ("_API_KEY", "_TOKEN", "_SECRET", "_PASSWORD")


class ConfigError(Exception):
    """配置写错了。"""


class Config(object):
    def __init__(self, raw=None, path=None):
        if raw is not None and not isinstance(raw, dict):
            raise ConfigError("配置顶层必须是 JSON 对象，收到 %s" % type(raw).__name__)
        self.raw = _merge(DEFAULTS, raw or {})
        self.path = path
        for dotted in ("index.include", "index.exclude"):
            value = self.get(dotted)
            if not isinstance(value, list) or any(not isinstance(x, str) for x in value):
                raise ConfigError("%s 必须是字符串数组，收到 %r" % (dotted, value))
        if not isinstance(self.get("index.profile"), str):
            raise ConfigError("index.profile 必须是字符串")
        try:
            self._exclude = [re.compile(p) for p in self.get("index.exclude") or []]
        except re.error as exc:
            raise ConfigError("index.exclude 里的正则写错了：%s" % exc)
        self._include = list(self.get("index.include") or [])
        self._toolchain = None

    # ---- 取值 ----
    def get(self, dotted, default=None):
        cur = self.raw
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    # ---- 源码口径 ----
    def kept(self, path):
        """这个仓库内相对路径算不算「手写源码」（参与候选）。"""
        if not isinstance(path, str) or not path or os.path.isabs(path):
            return False
        norm = path.replace("\\", "/")
        if norm.startswith("/") or ".." in norm.split("/"):
            return False
        probe = "/" + path.lstrip("/")
        for rx in self._exclude:
            if rx.search(probe):
                return False
        if not self._include:
            return True
        for prefix in self._include:
            if path.startswith(prefix) or ("/" + prefix) in path:
                return True
        return False

    # ---- 覆盖（CLI 等）----
    def with_overrides(self, mapping):
        """返回叠加了覆盖项的新 Config；不改原对象。"""
        return Config(_merge(self.raw, mapping), self.path)

    # ---- 工具链 / 密钥 ----
    @property
    def toolchain(self):
        if self._toolchain is not None:
            return self._toolchain
        root_raw = self.get("adapter.toolchain")
        root = root_raw if isinstance(root_raw, str) else ""
        if not root:
            for env in _ENV_TOOLCHAIN:
                if os.environ.get(env):
                    root = os.environ[env]
                    break
        self._toolchain = os.path.abspath(os.path.expanduser(root)) if root else ""
        return self._toolchain

    def env(self):
        custom_key = self.get("judge.api_key_env") or "OPENAI_API_KEY"
        env = {}
        for k, v in os.environ.items():
            uk = k.upper()
            if k == custom_key or uk in _SECRET_EXACT_ENV \
                    or uk.endswith(_SECRET_SUFFIX_ENV):
                continue
            env[k] = v
        if self.toolchain:
            node_bin = os.path.join(self.toolchain, "node", "node_modules", ".bin")
            env["PATH"] = node_bin + os.pathsep + os.path.join(self.toolchain, "bin") \
                + os.pathsep + env.get("PATH", "")
        return env

    def judge_key(self):
        env_raw = self.get("judge.api_key_env")
        env_name = env_raw if isinstance(env_raw, str) and env_raw else "OPENAI_API_KEY"
        return os.environ.get(env_name, "")


def load(repo, path=None):
    """读配置：显式路径 → 环境变量 DIVERGENCE_CONFIG → <repo>/divergence.json → 默认值。"""
    target = path or os.environ.get("DIVERGENCE_CONFIG") or ""
    if not target:
        cand = os.path.join(repo, "divergence.json")
        if os.path.isfile(cand):
            target = cand
    if target:
        try:
            with open(target, encoding="utf-8") as fh:
                raw = json.load(fh)
        except OSError as exc:
            raise ConfigError("读不到配置 %s：%s" % (target, exc))
        except ValueError as exc:
            raise ConfigError("配置不是合法 JSON %s：%s" % (target, exc))
        return Config(raw, os.path.abspath(target))
    return Config()
