"""同字段 + 字面量层：共享稀有字段 / 符号 / 字面量的定义单元聚类。

v5 改动：
- `literal_tokens` 跳过 Python 三引号 docstring，支持 `.5` / `-.5` 浮点，准确解码常用转义；
- `_norm_number` / `bump_number` 对超大/超小指数 Decimal 不展开定点数，防止 DoS；
- `extract` 防护缺失/空的 `range`；
- `literal_diff` 要求双边均有字面量且不同（消除单边空集噪声放大）；
- 修复 `sym_union == 0` 时 `literal_sim` 0.80 双倍计权；
- 删除未使用的 `unit_rare_idf_sum`。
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
class FieldsetV5(object):
    NAME = "fieldset"
    VERSION = 5
    TITLE = "多个函数读写同一批稀有字段/字面量"
    PARAMS = _BASE
    SOURCES = ("core.py",)

    def run(self, data, params):
        return core.run(data.documents, data.kept, params, lines=data.lines)
