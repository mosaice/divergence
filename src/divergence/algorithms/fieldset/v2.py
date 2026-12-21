"""同字段 + 字面量层 @v2（v1 保持不变，可用 version=1 选回）。"""
from ...params import Spec
from .. import register_layer
from . import core_v2

_BASE = {
    "min_shared": Spec(int, 2, min=1, doc="两个单元至少共享几个稀有特征才配成对"),
    "max_df": Spec(float, 0.0002, min=0.0, doc="常见特征阈值（df 上限比例）"),
    "max_df_abs": Spec(int, 500, min=1, doc="df 绝对上限"),
    "df_floor": Spec(int, 8, min=1, doc="df 阈值下限（小仓库用）"),
    "top": Spec(int, 2000, min=1, doc="参与分组的最高分对数"),
    "max_group": Spec(int, 30, min=2, doc="合并后组大小上限，超过不再合并"),
    "use_literals": Spec(bool, True, doc="把源码里的数字/字符串字面量当作特征"),
    "pair_same_file": Spec(bool, False, doc="允许同一文件内的两个定义单元配对"),
}


@register_layer
class FieldsetV2(object):
    NAME = "fieldset"
    VERSION = 2
    TITLE = "多个函数读写同一批稀有字段/字面量"
    PARAMS = _BASE
    SOURCES = ("core_v2.py",)

    def run(self, data, params):
        return core_v2.run(data.documents, data.kept, params, lines=data.lines)
