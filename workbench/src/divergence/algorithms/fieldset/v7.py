"""同字段 + 字面量 + 候选级 AST 门控 + SCIP 继承软信号层（v7）。

v7 改动：
- `literal_tokens` 区分 Rust 词法模式（生命周期 `'a`、原始串 `r#"..."#`、嵌套块注释、
  `#[...]` 属性跳过、区间 `1..10` 与数值类型后缀 `0.13_f64` / `100u32`）；
- `_COMMON_IMPL_BASES` 补充 Rust 标准库与 serde 常见 trait，避免无关类型误标同基类多态。
"""
from ...params import Spec
from .. import register_layer
from . import core

_BASE = {
    "min_shared": Spec(int, 2, min=1, doc="两个单元至少共享几个稀有特征才配成对"),
    "max_df": Spec(float, 0.0002, min=0.0, doc="常见特征阈值（df 上限比例）"),
    "max_df_abs": Spec(int, 500, min=1, doc="df 绝对上限"),
    "df_floor": Spec(int, 8, min=1, doc="df 阈值下限（小仓库用）"),
    "top": Spec(int, 2000, min=1, doc="参与分组的最高分对数"),
    "max_group": Spec(int, 30, min=2, doc="合并后组大小上限，超过不再合并"),
    "ast_gate": Spec(bool, True, doc="对已聚类的候选按需跑 AST 规则门控，过滤无分支/无计算的纯搬运与 CLI 样板"),
}


@register_layer
class FieldsetV7(object):
    NAME = "fieldset"
    VERSION = 7
    TITLE = "共享稀有字段/字面量 + AST 规则门控 + SCIP 继承信号"
    PARAMS = _BASE
    SOURCES = ("core.py", "../ast_engine.py")

    def run(self, data, params):
        return core.run(data.documents, data.kept, params, lines=data.lines)
