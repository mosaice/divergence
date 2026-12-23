"""同字段 + 字面量 + 候选级 AST 门控 + SCIP 继承软信号层（v6）。

v6 改动（基于实测与对抗审查定稿）：
- 提取 SCIP `relationships.is_implementation`（经 `scipdesc.method_owners` 零碰撞归属，
  排除 `object`/`Exception` 等基础类）→ 组级软标签 `extra["same_base_impl"]`（不硬删）；
- 新增严格数值常量分歧 `extra["numeric_diff"]` 与 `extra["diff_numbers"]`
  （保留原有 `literal_diff` / `literal_diff_signal` 语义兼容）；
- 聚类后仅对候选组按需运行 `ast_engine`（规范 IR，支持 tree-sitter 与 stdlib-ast）：
  新增 `ast_gate` 参数（默认 True），当 `ast_parsed >= 2` 且 `rule_members < 2` 时
  丢弃非规则噪声组（纯 getter / CLI 接线壳），并把 `ast_skel_sim` / `ast_dec_shared` /
  `ast_num_diff` / `rule_members` 写进 `extra`；无源码或解析失败不触发门控。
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
class FieldsetV6(object):
    NAME = "fieldset"
    VERSION = 6
    TITLE = "共享稀有字段/字面量 + AST 规则门控 + SCIP 继承信号"
    PARAMS = _BASE
    SOURCES = ("core.py", "../ast_engine.py")

    def run(self, data, params):
        return core.run(data.documents, data.kept, params, lines=data.lines)
