"""divergence —— 找出「同一条业务规则被多处各写一份」的代码，并把判断结论按提交存档。

流水线：索引 → 候选层 → 合并排序 → 材料包 → 判断 → 快照 → 两期对比。
每个阶段在 .divergence/ 约定目录落盘检查点：后面的阶段只读文件，不依赖前一步的内存对象。
"""

from .protocol import SCHEMA_VERSION

__version__ = "0.1.0"
