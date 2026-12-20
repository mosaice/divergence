"""同字段层 @v1：跨文件的定义单元共享同一批稀有字段 / 属性 / 常量。"""
from ...params import Spec
from .. import register_layer
from . import core


@register_layer
class FieldsetV1(object):
    NAME = "fieldset"
    VERSION = 1
    TITLE = "多个函数读写同一批稀有字段"
    SOURCES = ("core.py",)
    PARAMS = {
        "min_shared": Spec(int, 2, min=1,
                           doc="两个单元至少共享几个稀有特征才配成对"),
        "max_df": Spec(float, 0.0002, min=0.0,
                       doc="常见特征阈值：df > max_df_abs 或 max(max_df*单元数, df_floor) 丢弃"),
        "max_df_abs": Spec(int, 500, min=1, doc="df 绝对上限"),
        "df_floor": Spec(int, 8, min=1, doc="df 阈值下限（小仓库用）"),
        "top": Spec(int, 2000, min=1, doc="参与分组的最高分对数"),
        "max_group": Spec(int, 30, min=2, doc="组大小上限，超出丢弃"),
    }

    def run(self, data, params):
        return core.run(data.documents, data.kept, params)
