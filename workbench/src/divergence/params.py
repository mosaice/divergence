"""参数声明、校验与规范化（内核）。

- 每个参数属于**拥有它的模块**（算法的 `PARAMS`、`bundle.PARAMS`…），默认值只写在
  `Spec(type, default, ...)` 里一处；
- 用户覆盖来自配置/CLI；`resolve(specs, overrides)` 合并默认与覆盖，遇到未知键、
  类型错、越界、非法取值直接报 `ParamError`；
- `canonical(values)` 给出口径指纹用（稳定序列化）。
"""
import json

_TYPE_NAMES = {int: "int", float: "float", bool: "bool", str: "str"}


class ParamError(Exception):
    """参数错误（未知键 / 类型错 / 越界 / 非法取值）。"""


class Spec(object):
    """一个参数的声明：默认值 + 类型 + 约束 + 说明。"""

    __slots__ = ("default", "type", "min", "max", "choices", "doc")

    def __init__(self, type, default, min=None, max=None, choices=None, doc=""):
        self.type = type
        self.default = default
        self.min = min
        self.max = max
        self.choices = tuple(choices) if choices is not None else None
        self.doc = doc

    def check(self, value, key):
        if self.type is bool:
            if not isinstance(value, bool):
                raise ParamError("%s 必须是 bool，收到 %r" % (key, value))
        elif self.type is int:
            if isinstance(value, bool) or not isinstance(value, int):
                raise ParamError("%s 必须是 int，收到 %r" % (key, value))
        elif self.type is float:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ParamError("%s 必须是 number，收到 %r" % (key, value))
            value = float(value)
        elif self.type is str:
            if not isinstance(value, str):
                raise ParamError("%s 必须是 str，收到 %r" % (key, value))
        if self.min is not None and value < self.min:
            raise ParamError("%s=%r 小于下限 %r" % (key, value, self.min))
        if self.max is not None and value > self.max:
            raise ParamError("%s=%r 大于上限 %r" % (key, value, self.max))
        if self.choices is not None and value not in self.choices:
            raise ParamError("%s=%r 不在可选值 %r 中" % (key, value, self.choices))
        return value

    def describe(self):
        return {
            "default": self.default,
            "type": _TYPE_NAMES.get(self.type, str(self.type)),
            "min": self.min, "max": self.max,
            "choices": list(self.choices) if self.choices is not None else None,
            "doc": self.doc,
        }


def resolve(specs, overrides, where="params"):
    """specs: {key: Spec}；overrides: dict 或 None。返回填满默认值的完整 dict。"""
    if not isinstance(specs, dict):
        raise ParamError("%s 的 specs 必须是 dict" % where)
    overrides = {} if overrides in (None, {}) else overrides
    if not isinstance(overrides, dict):
        raise ParamError("%s 必须是对象" % where)
    unknown = sorted(set(overrides) - set(specs))
    if unknown:
        raise ParamError("%s 未知参数：%s（可用：%s）"
                         % (where, ", ".join(unknown),
                            ", ".join(sorted(specs)) if specs else "(无)"))
    out = {}
    for key in sorted(specs):
        spec = specs[key]
        raw = overrides.get(key, spec.default)
        out[key] = spec.check(raw, "%s.%s" % (where, key))
    return out


def canonical(values):
    """稳定序列化（用于指纹/比较）。"""
    return json.dumps(values, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"))


def describe(specs):
    return {k: s.describe() for k, s in sorted(specs.items())}
