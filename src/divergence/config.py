"""配置：仓库根目录的 divergence.json（或 --config 指定的文件）。

全部有默认值，零配置就能在 TS/JS 仓库跑；配置里只放「换掉默认行为」的项。
密钥不放这里：judge.api_key_env 写的是**环境变量名**。
"""
import json
import os
import re

DEFAULTS = {
    "adapter": {
        "name": "scip-typescript",
        "toolchain": "",          # 装了 scip-typescript + scip 的目录
        "path": "",               # prebuilt 适配器：现成 SCIP JSON 的路径
    },
    "index": {
        # 「手写源码」口径：路径以此开头（或以 /<前缀> 出现在路径中）才参与候选。
        # 语言无关：换语言改这两项，不改代码。
        "include": ["src/", "scripts/"],
        # 语言档案（类型声明识别 + 签名扫描，见 profiles.py）；没有对应档案时用 bundle.types=false
        "profile": "ts",
        "exclude": [
            r"\.test\.", r"\.spec\.", r"/__tests__/", r"/e2e/",
            r"\.generated\.", r"\.d\.ts$", r"/node_modules/", r"/dist/",
            r"\.test-support\.",
        ],
    },
    "layers": ["samename", "fieldset"],
    "fieldset": {
        "min_shared": 2, "max_df": 0.0002, "max_df_abs": 500,
        "df_floor": 8, "top": 2000, "max_group": 30,
    },
    "bundle": {
        "context": 15,            # 成员本体前后各带几行上下文
        "member_lines": 120,      # 每个成员本体最多显示几行
        "max_members": 8,         # 最多列几个成员
        "max_lines": 900,         # 整包上限（不含类型定义一节）
        "types": True,            # 末尾是否带「类型定义」一节
        "limit": 0,               # 0 = 全部候选都写材料包
    },
    "judge": {
        "endpoint": "",           # OpenAI 兼容服务的 /v1 根
        "model": "",
        "api_key_env": "OPENAI_API_KEY",
        "parallel": 4,
        "timeout_sec": 120,
    },
    "snapshot": {
        "ignore_authors": ["agent", "*bot*"],
    },
}

_ENV_TOOLCHAIN = ("DIVERGENCE_TOOLCHAIN", "DV_TOOLCHAIN")


def _merge(base, over):
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            out[k] = _merge(base[k], v)
        else:
            out[k] = v
    return out


class ConfigError(Exception):
    """配置写错了。"""


class Config(object):
    def __init__(self, raw=None, path=None):
        self.raw = _merge(DEFAULTS, raw or {})
        self.path = path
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

    # ---- 口径 ----
    def kept(self, path):
        """这个仓库内相对路径算不算「手写源码」（参与候选）。"""
        # 前面补 "/" 再匹配：让 "/node_modules/" 这类规则也能命中仓库根下的一级目录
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

    # ---- 覆盖（CLI 参数等）----
    def with_overrides(self, mapping):
        """返回叠加了覆盖项的新 Config；不改原对象。"""
        return Config(_merge(self.raw, mapping), self.path)

    # ---- 工具链 ----
    @property
    def toolchain(self):
        if self._toolchain is not None:
            return self._toolchain
        root = self.get("adapter.toolchain") or ""
        if not root:
            for env in _ENV_TOOLCHAIN:
                if os.environ.get(env):
                    root = os.environ[env]
                    break
        self._toolchain = os.path.abspath(os.path.expanduser(root)) if root else ""
        return self._toolchain

    def env(self):
        env = dict(os.environ)
        if self.toolchain:
            node_bin = os.path.join(self.toolchain, "node", "node_modules", ".bin")
            env["PATH"] = node_bin + os.pathsep + os.path.join(self.toolchain, "bin") \
                + os.pathsep + env.get("PATH", "")
        return env

    def judge_key(self):
        return os.environ.get(self.get("judge.api_key_env") or "OPENAI_API_KEY", "")


def load(repo, path=None):
    """读配置：显式路径 → <repo>/divergence.json → 默认值。"""
    target = path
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
