"""算法注册表：候选算法是独立模块，按 `kind:name@version` 注册与选择。

算法只依赖 L0 内核（protocol / params / scipdesc / model）与同层的 `contract`：
- 不读配置（`run()` 只拿解析好的 `params` 与 `data`）；
- 不写文件（返回 `artifacts` 由编排层落盘）；
- 不打印、不联网。
这些约束由 `tests/test_architecture.py` 检查。

接口：

    @register_layer
    class X(object):
        NAME = "x"                 # 算法名（同类唯一）
        VERSION = 1                # 行为版本：行为变了必须 +1
        TITLE = "一句话"
        PARAMS = {"key": Spec(...)}# 默认值唯一来源
        SOURCES = ()               # 可选：algorithms/ 内要计入 impl_sha 的共享文件名（如 "core.py" / "../ast_engine.py"）
        def run(self, data, params): ...

    @register_merge
    class Y(object): ...           # 同样字段；run(groups, params) -> {"candidates": [...]}

选择格式（配置 / CLI）：`{"name": "fieldset", "version": 4, "params": {...}}`；
`version` 不写 = 该 name 的当前版本。内置算法只保留当前版本实现，不保留旧版本。
"""
import hashlib
import inspect
import os

from ..params import ParamError, describe as _describe_params
from ..params import resolve as resolve_params


class AlgorithmError(Exception):
    """算法找不到 / 元数据不完整 / 实现有问题。"""


REGISTRY = {}          # (kind, name, version) -> instance


class Resolved(object):
    """一次解析结果：选中的算法实例 + 生效参数 + 身份信息。"""

    __slots__ = ("kind", "name", "version", "title", "algo", "params", "impl_sha")

    def __init__(self, kind, name, version, title, algo, params, impl_sha):
        self.kind = kind
        self.name = name
        self.version = version
        self.title = title
        self.algo = algo
        self.params = params
        self.impl_sha = impl_sha

    @property
    def label(self):
        return "%s@%d" % (self.name, self.version)

    def meta(self):
        return {"name": self.name, "version": self.version,
                "params": dict(self.params), "impl_sha": self.impl_sha}

    def public(self):
        out = self.meta()
        out.update({"kind": self.kind, "title": self.title})
        return out


def _register(kind, cls):
    for attr in ("NAME", "VERSION", "TITLE", "PARAMS", "run"):
        if not hasattr(cls, attr):
            raise AlgorithmError("%s.%s 缺少 %s" % (kind, getattr(cls, "__name__", "?"), attr))
    if not isinstance(cls.VERSION, int) or isinstance(cls.VERSION, bool) or cls.VERSION < 1:
        raise AlgorithmError("%s.%s@%s 的 VERSION 必须是正整数" % (kind, cls.NAME, cls.VERSION))
    if not isinstance(cls.PARAMS, dict):
        raise AlgorithmError("%s.%s 的 PARAMS 必须是 dict" % (kind, cls.NAME))
    key = (kind, cls.NAME, cls.VERSION)
    if key in REGISTRY:
        raise AlgorithmError("算法重复注册：%s:%s@%s" % (kind, cls.NAME, cls.VERSION))
    REGISTRY[key] = cls()
    return cls


def register_layer(cls):
    return _register("layer", cls)


def register_merge(cls):
    return _register("merge", cls)


def _versions(kind, name):
    return sorted(v for (k, n, v) in REGISTRY if k == kind and n == name)


def names(kind):
    return sorted({n for (k, n, _v) in REGISTRY if k == kind})


def get(kind, name, version=None):
    """取算法实例；version=None 取该 name 的当前（最高）版本。"""
    versions = _versions(kind, name)
    if not versions:
        raise AlgorithmError("未知算法：%s:%s（可用：%s）"
                             % (kind, name, ", ".join(names(kind)) or "(无)"))
    if version is None:
        version = versions[-1]
    if isinstance(version, bool) or not isinstance(version, int):
        raise AlgorithmError("%s:%s 的 version 必须是整数，收到 %r" % (kind, name, version))
    key = (kind, name, version)
    if key not in REGISTRY:
        raise AlgorithmError("算法 %s:%s 没有版本 %s（可用版本：%s）"
                             % (kind, name, version, ", ".join(str(v) for v in versions)))
    return REGISTRY[key]


def impl_sha(algo):
    """算法实现指纹：模块源码 + 声明的 SOURCES（规范化且不越出 algorithms/，改动即变防忘升版本）。"""
    module = inspect.getmodule(type(algo))
    path = getattr(module, "__file__", None)
    if not path:
        raise AlgorithmError("%s 取不到模块文件，无法算 impl_sha" % type(algo).__name__)
    algo_root = os.path.realpath(os.path.dirname(os.path.abspath(__file__)))
    files = [os.path.normpath(os.path.abspath(path))]
    for extra in getattr(algo, "SOURCES", ()) or ():
        target = os.path.normpath(os.path.abspath(os.path.join(os.path.dirname(path), extra)))
        real = os.path.realpath(target)
        if os.path.commonpath([algo_root, real]) != algo_root:
            raise AlgorithmError("%s 的 SOURCES 越出 algorithms/ 目录：%r" % (type(algo).__name__, extra))
        files.append(target)
    h = hashlib.sha1()
    for f in sorted(set(files)):
        with open(f, "rb") as fh:
            h.update(fh.read())
    return h.hexdigest()[:12]


def _resolve_entry(kind, entry, where):
    if not isinstance(entry, dict):
        raise AlgorithmError("%s 必须是对象 {\"name\": ..., \"version\"?: ..., \"params\"?: ...}"
                             % where)
    unknown = sorted(set(entry) - {"name", "version", "params"})
    if unknown:
        raise AlgorithmError("%s 有未知字段：%s" % (where, ", ".join(unknown)))
    name = entry.get("name")
    if not isinstance(name, str) or not name:
        raise AlgorithmError("%s 缺 name" % where)
    algo = get(kind, name, entry.get("version"))
    params = resolve_params(algo.PARAMS, entry.get("params"),
                            where="%s(%s@%d)" % (where, name, algo.VERSION))
    return Resolved(kind, name, algo.VERSION, algo.TITLE, algo,
                    params, impl_sha(algo))


def resolve_layer(entry, where="layers"):
    return _resolve_entry("layer", entry, where)


def resolve_merge(entry, where="merge"):
    return _resolve_entry("merge", entry, where)


def describe(kind):
    """给 `dv layers` / `dv config show` 看的算法清单。"""
    out = []
    for name in names(kind):
        versions = _versions(kind, name)
        for v in versions:
            algo = REGISTRY[(kind, name, v)]
            out.append({
                "kind": kind, "name": name, "version": v,
                "title": algo.TITLE,
                "latest": v == versions[-1],
                "impl_sha": impl_sha(algo),
                "params": _describe_params(algo.PARAMS),
            })
    return out


# 内置算法（导入即注册；显式列在这里 = 算法清单的唯一定义处）
from .samename import v1 as _samename_v1            # noqa: E402,F401
from .fieldset import v6 as _fieldset_v6            # noqa: E402,F401
from .ast_shape import v1 as _ast_shape_v1          # noqa: E402,F401
from .merge import overlap_v7 as _merge_overlap_v7  # noqa: E402,F401
from .name_sim import v2 as _name_sim_v2            # noqa: E402,F401
