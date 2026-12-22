"""同字段 + 字面量层：共享稀有字段 / 符号 / 字面量的定义单元聚类。

v4 改动：把「符号相似」与「字面量差异」分开：symbol_sim 只算符号特征的 weighted
Jaccard（不因字面量变化而下降）；literal_diff_signal 对「共享符号高但字面量缺失/不同」
单独加分；另保留共享字面量项与共享符号数项。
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
}


@register_layer
class FieldsetV4(object):
    NAME = "fieldset"
    VERSION = 4
    TITLE = "多个函数读写同一批稀有字段/字面量"
    PARAMS = _BASE
    SOURCES = ("core.py",)

    def run(self, data, params):
        return core.run(data.documents, data.kept, params, lines=data.lines)
