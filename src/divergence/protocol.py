"""协议的**唯一常量来源**：版本、判断枚举、状态、退出码。

其它模块一律从这里 import，不许再各自写字面量（`tests/test_architecture.py` 会检查）。
改动这里的值 = 改协议：同步 docs/protocol/*.md，并考虑 bump SCHEMA_VERSION。
"""

SCHEMA_VERSION = 1

# 判断（judge）字段取值
VERDICTS = ("fork", "shared-shape", "unrelated", "unsure")
CONSISTENTS = ("yes", "no", "unknown")
SEVERITIES = ("high", "medium", "low")

# 五态（报告/快照/对比都用这一套字符串）
STATUS_ACTION = "要处理"
STATUS_PENDING = "待复核"
STATUS_CONSISTENT = "一致"
STATUS_NOT_FORK = "非分叉"
STATUS_UNJUDGED = "未判断"
STATUSES = (STATUS_ACTION, STATUS_PENDING, STATUS_CONSISTENT,
            STATUS_NOT_FORK, STATUS_UNJUDGED)

# 退出码
EXIT_OK = 0
EXIT_FINDINGS = 1
EXIT_USAGE = 2
EXIT_MISSING = 3
EXIT_JUDGE_FAIL = 4
