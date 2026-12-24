"""协议的唯一常量来源：数值定义在 `spec/protocol.json`，供 Python / Rust 等实现共享。

其它模块一律从这里 import，不许再各自写字面量（`tests/test_architecture.py` 会检查）。
改动规则：
- 某类数据（候选/材料包/判断/快照）**结构**变了 → 升 `spec/protocol.json` 里 `versions` 对应项；
- 判断字段取值/状态/退出码语义变了 → 改 `spec/protocol.json` + 同步 docs/protocol/*.md；
- 算法**行为**变了 → 升算法自己的 `VERSION`（见 algorithms/），不要动这里。
"""
import json
import os


def _load_spec():
    path = os.path.normpath(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "spec", "protocol.json"))
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


_SPEC = _load_spec()
_STANDARDS = _SPEC["standards"]
_STATUSES = _SPEC["statuses"]
_EXIT_CODES = _SPEC["exit_codes"]

# 命名协议版本：每类数据的结构版本，互不牵动
VERSIONS = dict(_SPEC["versions"])

# 协议标准（冻结，不可配置；代码只 import，不许再写字面量）
GROUP_MIN_MEMBERS = int(_STANDARDS["group_min_members"])
MIN_EVIDENCE = int(_STANDARDS["min_evidence"])
MAX_TITLE = int(_STANDARDS["max_title"])
MAX_EXTRA_READS = int(_STANDARDS["max_extra_reads"])

# 判断（judge）字段取值
VERDICTS = tuple(_SPEC["verdicts"])
CONSISTENTS = tuple(_SPEC["consistents"])
SEVERITIES = tuple(_SPEC["severities"])

# 五态（报告/快照/对比都用这一套字符串）
STATUS_ACTION = str(_STATUSES["action"])
STATUS_PENDING = str(_STATUSES["pending"])
STATUS_CONSISTENT = str(_STATUSES["consistent"])
STATUS_NOT_FORK = str(_STATUSES["not_fork"])
STATUS_UNJUDGED = str(_STATUSES["unjudged"])
STATUSES = tuple(_STATUSES[k] for k in _SPEC["status_order"])

# 退出码
EXIT_OK = int(_EXIT_CODES["ok"])
EXIT_FINDINGS = int(_EXIT_CODES["findings"])
EXIT_USAGE = int(_EXIT_CODES["usage"])
EXIT_MISSING = int(_EXIT_CODES["missing"])
EXIT_JUDGE_FAIL = int(_EXIT_CODES["judge_fail"])


def count_states(forks):
    """按五态计数（缺省归「未判断」）；只保留出现过的状态，顺序固定。"""
    raw = {}
    for f in forks or ():
        state = f.get("state") or STATUS_UNJUDGED
        raw[state] = raw.get(state, 0) + 1
    return {k: raw.get(k, 0) for k in STATUSES if raw.get(k, 0)}
