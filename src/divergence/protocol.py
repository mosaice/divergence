"""协议的唯一常量来源：命名版本号、协议标准、判断枚举、状态、退出码。

其它模块一律从这里 import，不许再各自写字面量（`tests/test_architecture.py` 会检查）。
改动规则：
- 某类数据（候选/材料包/判断/快照）**结构**变了 → 升 `VERSIONS[...]` 对应那一项；
- 判断字段取值/状态/退出码语义变了 → 直接改这里 + 同步 docs/protocol/*.md；
- 算法**行为**变了 → 升算法自己的 `VERSION`（见 algorithms/），不要动这里。
"""

# 命名协议版本：每类数据的结构版本，互不牵动
VERSIONS = {
    "candidates": 2,   # candidates.jsonl（含 sources）
    "bundle": 3,       # 材料包 Markdown（v3：头部按需展示 AST/SCIP 结构信号）
    "judge": 2,        # 判断 JSON 字段集（v2: +prompt_sha）
    "snapshot": 3,     # 快照 meta / forks 条目（v3: +judge 审计 / AI model+prompt_sha）
}

# 协议标准（冻结，不可配置；代码只 import，不许再写字面量）
GROUP_MIN_MEMBERS = 2
MIN_EVIDENCE = 2
MAX_TITLE = 25
MAX_EXTRA_READS = 0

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


def count_states(forks):
    """按五态计数（缺省归「未判断」）；只保留出现过的状态，顺序固定。"""
    raw = {}
    for f in forks or ():
        state = f.get("state") or STATUS_UNJUDGED
        raw[state] = raw.get(state, 0) + 1
    return {k: raw.get(k, 0) for k in STATUSES if raw.get(k, 0)}
