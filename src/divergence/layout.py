"""工作目录布局。

所有阶段只认这些路径，互相之间不传内存对象。目录结构本身就是阶段协议
（见 docs/protocol/00-pipeline.md）。

    <repo>/.divergence/
      work/
        10-index/       scip.json + meta.json          ← 适配器产出
        20-layers/<name>@<版本>/ 各算法 diagnostics.json + artifacts（merge 为 merge-<name>@<版本>）
        30-candidates/  candidates.jsonl + candidates.tsv
        40-bundles/     <key>.md … + bundles.json     ← 判断方的唯一输入（按稳定 key）
        50-judge/       <key>.json … + judged.jsonl + review.jsonl + states.json + feedback.jsonl
      snapshots/
        <YYYYMMDD>-<sha10>/  meta.json + forks.json.gz
      index.json        快照清单
"""
import os

# 工作目录名（唯一常量；其它模块一律用 Layout 或本常量，不写字面量）
WORKDIR_NAME = ".divergence"


def _safe_segment(val, kind):
    if not isinstance(val, str) or not val or val in (".", "..") \
            or "/" in val or "\\" in val or "\x00" in val:
        raise ValueError("非法的 %s 路径段：%r" % (kind, val))
    return val


class Layout(object):
    """一个被测仓库的工作目录。"""

    def __init__(self, root):
        self.root = os.path.abspath(os.path.expanduser(root))
        self.base = os.path.join(self.root, WORKDIR_NAME)
        self.work = os.path.join(self.base, "work")
        self.index_dir = os.path.join(self.work, "10-index")
        self.layers_dir = os.path.join(self.work, "20-layers")
        self.candidates_dir = os.path.join(self.work, "30-candidates")
        self.bundles_dir = os.path.join(self.work, "40-bundles")
        self.judge_dir = os.path.join(self.work, "50-judge")
        self.snapshots_dir = os.path.join(self.base, "snapshots")
        self.eval_dir = os.path.join(self.base, "eval")
        self.index_json = os.path.join(self.base, "index.json")

    # ---- 具体文件 ----
    @property
    def scip_json(self):
        return os.path.join(self.index_dir, "scip.json")

    @property
    def index_meta(self):
        return os.path.join(self.index_dir, "meta.json")

    @property
    def candidates_jsonl(self):
        return os.path.join(self.candidates_dir, "candidates.jsonl")

    @property
    def candidates_tsv(self):
        return os.path.join(self.candidates_dir, "candidates.tsv")

    @property
    def bundles_json(self):
        return os.path.join(self.bundles_dir, "bundles.json")

    @property
    def eval_labels_jsonl(self):
        return os.path.join(self.eval_dir, "labels.jsonl")

    @property
    def judged_jsonl(self):
        return os.path.join(self.judge_dir, "judged.jsonl")

    @property
    def feedback_jsonl(self):
        return os.path.join(self.judge_dir, "feedback.jsonl")

    @property
    def states_json(self):
        return os.path.join(self.judge_dir, "states.json")

    def bundle_path(self, key):
        """材料包按稳定 key 命名（不用会重排的 cid）。"""
        return os.path.join(self.bundles_dir, _safe_segment(key, "key") + ".md")

    def verdict_path(self, key):
        """判断结果按稳定 key 命名。"""
        return os.path.join(self.judge_dir, _safe_segment(key, "key") + ".json")

    def layer_dir(self, name):
        return os.path.join(self.layers_dir, _safe_segment(name, "layer"))

    def snapshot_dir(self, name):
        return os.path.join(self.snapshots_dir, _safe_segment(name, "snapshot"))

    def ensure(self):
        for d in (self.index_dir, self.layers_dir, self.candidates_dir,
                  self.bundles_dir, self.judge_dir, self.snapshots_dir):
            os.makedirs(d, exist_ok=True)
        return self

    def exists(self):
        return os.path.isdir(self.base)


def find_repo(path="."):
    """从 path 往上找最近的、含 .divergence 或 .git 的目录。"""
    cur = os.path.abspath(os.path.expanduser(path))
    if os.path.isfile(cur):
        cur = os.path.dirname(cur)
    while True:
        if os.path.isdir(os.path.join(cur, ".git")) or os.path.isdir(os.path.join(cur, WORKDIR_NAME)):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return os.path.abspath(os.path.expanduser(path))
        cur = parent
