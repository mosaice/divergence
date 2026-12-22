"""配置 → 生效设置（唯一聚合点）：选算法、解析参数、算口径指纹。

分成两个集合，规则不同：
- **口径**（进 fingerprint）：用了哪些算法@版本、各自参数与 impl_sha、源码口径、
  bundle 参数中影响内容的那几项、candidates 协议版本；
- **运营**（不进 fingerprint）：适配器堆大小、judge endpoint/model/并发/超时/重试、bundle.limit。

`fingerprint` 变 = 两期候选不可直接对比（`diff.comparability` 会给出具体哪一项变了）。
"""
import hashlib
import math

from . import algorithms, bundle, params, profiles
from .params import ParamError
from .protocol import VERSIONS

# 进 fingerprint 的 bundle 参数：会影响材料包内容/判断输入的那些；limit 只是批量控制
BUNDLE_IDENTITY_KEYS = ("context", "member_lines", "max_members", "max_lines", "types")


class SettingsError(Exception):
    """配置解析后的设置不合法（层列表为空等）。"""


class Settings(object):
    __slots__ = ("layers", "merge", "bundle_params", "profile", "profile_name",
                 "index", "adapter", "fingerprint", "payload")

    def __init__(self, layers, merge, bundle_params, profile, profile_name,
                 index, adapter, fingerprint, payload):
        self.layers = layers
        self.merge = merge
        self.bundle_params = bundle_params
        self.profile = profile
        self.profile_name = profile_name
        self.index = index
        self.adapter = adapter
        self.fingerprint = fingerprint
        self.payload = payload

    def algorithms_meta(self):
        """写进 work/snapshot meta 的算法身份（版本+参数+实现 hash）。"""
        return {
            "layers": [r.meta() for r in self.layers],
            "merge": self.merge.meta(),
        }

    def public(self, cfg):
        """`dv config show` 的内容：生效值 + 来源（config/default）。"""
        raw_layers = cfg.get("layers") or []
        layers = []
        for i, r in enumerate(self.layers):
            src_entry = raw_layers[i] if i < len(raw_layers) and isinstance(raw_layers[i], dict) else {}
            over = src_entry.get("params") or {}
            layers.append({
                "kind": "layer", "name": r.name, "version": r.version, "title": r.title,
                "impl_sha": r.impl_sha,
                "params": dict(r.params),
                "param_sources": {k: ("config" if k in over else "default")
                                  for k in sorted(r.params)},
            })
        merge_raw = cfg.get("merge") if isinstance(cfg.get("merge"), dict) else {}
        merge_over = merge_raw.get("params") or {}
        merge = {"kind": "merge", "name": self.merge.name, "version": self.merge.version,
                 "title": self.merge.title, "impl_sha": self.merge.impl_sha,
                 "params": dict(self.merge.params),
                 "param_sources": {k: ("config" if k in merge_over else "default")
                                   for k in sorted(self.merge.params)}}
        bundle_over = cfg.get("bundle") if isinstance(cfg.get("bundle"), dict) else {}
        return {
            "fingerprint": self.fingerprint,
            "versions": dict(VERSIONS),
            "layers": layers,
            "merge": merge,
            "bundle": {"params": dict(self.bundle_params),
                       "param_sources": {k: ("config" if k in bundle_over else "default")
                                         for k in sorted(self.bundle_params)}},
            "index": {"include": cfg.get("index.include"),
                      "exclude": cfg.get("index.exclude"),
                      "profile": self.profile_name},
            "adapter": {"name": ("prebuilt" if self.adapter.get("path")
                                 else self.adapter.get("name")),
                        "configured_name": self.adapter.get("name"),
                        "path": self.adapter.get("path") or "",
                        "toolchain": self.adapter.get("toolchain") or "",
                        "node_heap_mb": self.adapter.get("node_heap_mb")},
            "judge": {k: cfg.get("judge.%s" % k) for k in
                      ("endpoint", "model", "api_key_env", "parallel", "timeout_sec", "retries")},
            "ledger": {"feedback_path": cfg.get("ledger.feedback_path") or ""},
        }


def _typed(value, dotted, types, minimum=None, strict_min=False):
    if isinstance(value, bool) or not isinstance(value, types):
        raise ParamError("%s 类型不对：%r" % (dotted, value))
    if isinstance(value, float) and not math.isfinite(value):
        raise ParamError("%s 必须是有限数值：%r" % (dotted, value))
    if minimum is not None:
        if strict_min and not value > minimum:
            raise ParamError("%s=%r 必须大于 %s" % (dotted, value, minimum))
        if not strict_min and value < minimum:
            raise ParamError("%s=%r 必须 ≥ %s" % (dotted, value, minimum))
    return value


def validate_ops(cfg):
    """运营旋钮 / 选择项的校验（它们不走 Spec，但同样不允许错类型静默）。"""
    for dotted in ("adapter.name", "adapter.path", "adapter.toolchain",
                   "judge.endpoint", "judge.model", "judge.api_key_env",
                   "ledger.feedback_path"):
        _typed(cfg.get(dotted), dotted, str)
    _typed(cfg.get("adapter.node_heap_mb"), "adapter.node_heap_mb", int, minimum=1)
    _typed(cfg.get("judge.parallel"), "judge.parallel", int, minimum=1)
    _typed(cfg.get("judge.timeout_sec"), "judge.timeout_sec", (int, float), minimum=0, strict_min=True)
    _typed(cfg.get("judge.retries"), "judge.retries", int, minimum=0)


_validate_ops = validate_ops


def resolve(cfg):
    """解析配置 -> Settings；任何不合法都抛 ParamError / AlgorithmError / ProfileError / SettingsError。"""
    _validate_ops(cfg)
    raw_layers = cfg.get("layers")
    if not isinstance(raw_layers, list) or not raw_layers:
        raise SettingsError("layers 必须是非空数组，每项 {\"name\": ..., \"version\"?: ..., \"params\"?: ...}")
    layers = [algorithms.resolve_layer(e, where="layers[%d]" % i)
              for i, e in enumerate(raw_layers)]
    merge_raw = cfg.get("merge")
    if not isinstance(merge_raw, dict):
        raise SettingsError("merge 必须是对象 {\"name\": ..., \"version\"?: ..., \"params\"?: ...}")
    merge = algorithms.resolve_merge(merge_raw, where="merge")

    bundle_params = params.resolve(bundle.PARAMS, cfg.get("bundle"), where="bundle")

    profile_name = cfg.get("index.profile") or "ts"
    # 关掉类型定义一节时不要求存在对应语言档案（没有档案的语言也能只跑候选层）
    profile = profiles.get(profile_name) if bundle_params["types"] else None

    adapter = {
        "name": cfg.get("adapter.name") or "scip-typescript",
        "path": cfg.get("adapter.path") or "",
        "toolchain": cfg.get("adapter.toolchain") or "",
        "node_heap_mb": cfg.get("adapter.node_heap_mb"),
    }
    index = {
        "include": list(cfg.get("index.include") or []),
        "exclude": list(cfg.get("index.exclude") or []),
    }
    payload = {
        "versions": {"candidates": VERSIONS["candidates"]},
        "layers": [{"name": r.name, "version": r.version, "params": r.params,
                    "impl_sha": r.impl_sha} for r in layers],
        "merge": {"name": merge.name, "version": merge.version,
                  "params": merge.params, "impl_sha": merge.impl_sha},
        "index": dict(index, profile=(profile_name if bundle_params["types"] else None)),
        "bundle": {k: bundle_params[k] for k in BUNDLE_IDENTITY_KEYS},
    }
    fp = hashlib.sha1(params.canonical(payload).encode("utf-8")).hexdigest()[:12]
    return Settings(layers, merge, bundle_params, profile, profile_name,
                    index, adapter, fp, payload)
