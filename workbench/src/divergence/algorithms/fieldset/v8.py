"""同字段 + 字面量 + 候选级 AST 门控 + SCIP 继承/直接调用软信号层（v8）。

v8 改动（`combo_no_h3a`）：
- `extract` 新增第二趟轻量调用边提取 `call_edges` 与 `has_direct_call`（严格单向调用占半数及以上配对），
  标记 `extra["direct_call"] = True`（不满足时省略键）；
- 证据构建标记 `single_lit_only`（无共享符号且仅 1 个共享字面量）写入 `extra["single_lit_only"] = True`
  （不满足时省略键）；
- `ast_engine` 新增 Rust `struct_pattern` / TS `object_pattern` 解构字段读取（`h1b`）与
  决策作用域 Rust 字节串 / `match_arm` 模式字面量与守卫提取（`h1c_guard`）。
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
class FieldsetV8(object):
    NAME = "fieldset"
    VERSION = 8
    TITLE = "共享稀有字段/字面量 + AST 规则门控 + SCIP 继承/调用信号"
    PARAMS = _BASE
    SOURCES = ("core.py", "../ast_engine.py")

    def run(self, data, params):
        return core.run(data.documents, data.kept, params, lines=data.lines)
