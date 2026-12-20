import json
import unittest

from tests.helpers import SRC  # noqa: F401

from divergence import diff as diff_mod
from divergence import render

SNAP = {
    "name": "20260101-abcdef1234",
    "commit_short": "abcdef1234",
    "commit_subject": "调整行高换算",
    "adapter": "prebuilt",
    "adapter_version": "prebuilt",
    "fingerprint": "fp123",
}

FORKS = [
    {
        "key": "k1", "cid": "c001", "state": "要处理",
        "layers": ["samename", "fieldset"], "score": 1.0,
        "members": ["src/a.ts:1-2:f", "src/b.ts:1-2:f", "src/c.ts:1-2:f",
                    "src/d.ts:1-2:f", "src/e.ts:1-2:f", "src/f.ts:1-2:f", "src/g.ts:1-2:f"],
        "ai": {
            "verdict": "fork", "consistent": "no", "severity": "high",
            "title": "行高取整|不一致", "impact": "列表和面板差 1px", "fact": "行高换算",
            "diff_points": [{"when": "301 twips",
                             "a": {"ref": "src/a.ts:2", "result": "401"},
                             "b": {"ref": "src/b.ts:2", "result": "400"}}],
            "divergence": "src/a.ts:2 round vs src/b.ts:2 floor",
        },
        "human": {"note": "人工确认过", "severity": "high"},
    },
    {
        "key": "k2", "cid": "c002", "state": "待复核",
        "layers": ["fieldset"], "score": 0.4, "members": ["src/c.ts:1-1:g"],
        "ai": {"verdict": "fork", "consistent": "unknown", "fact": "也许分叉"},
        "human": {},
    },
    {
        "key": "k3", "cid": "c003", "state": "非分叉",
        "layers": ["samename"], "score": 0.3, "members": ["src/d.ts:1-1:h"],
        "ai": {"verdict": "unrelated", "fact": "不是同一个规则"},
        "human": {},
    },
    {
        "key": "k4", "cid": "c004", "state": "一致",
        "layers": ["samename"], "score": 0.2, "members": ["src/e.ts:1-1:i"],
        "ai": {"verdict": "fork", "consistent": "yes", "fact": "一致"},
        "human": {},
    },
    {
        "key": "k5", "cid": "c005", "state": "未判断",
        "layers": ["samename"], "score": 0.1, "members": ["src/f.ts:1-1:j"],
        "ai": {}, "human": {},
    },
]


class SnapshotTextTest(unittest.TestCase):
    def test_text_contains_sections_and_details(self):
        out = render.snapshot_text(SNAP, FORKS)
        self.assertIn("快照 20260101-abcdef1234", out)
        self.assertIn("提交 abcdef1234  调整行高换算", out)
        self.assertIn("适配器 prebuilt", out)
        for head in ("## 要处理（1）", "## 待复核（1）", "## 一致（1）",
                     "## 非分叉（1）", "## 未判断（1）"):
            self.assertIn(head, out)
        self.assertIn("行高取整|不一致", out)
        self.assertIn("impact: 列表和面板差 1px", out)
        self.assertIn("人工备注: 人工确认过", out)
        self.assertIn("差异: 301 twips → src/a.ts:2=401 / src/b.ts:2=400", out)
        self.assertIn("… 共 7 个成员", out)
        # 没有 title 的用 fact，没 fact 的用 (无标题)
        self.assertIn("也许分叉", out)
        self.assertIn("(无标题)", out)
        # 待处理排在最前
        self.assertLess(out.index("## 要处理"), out.index("## 待复核"))

    def test_text_empty_snapshot(self):
        out = render.snapshot_text({}, [])
        self.assertIn("?(未存档)", out)
        self.assertIn("候选 0", out)


class SnapshotMdTest(unittest.TestCase):
    def test_md_structure_and_escape(self):
        out = render.snapshot_md(SNAP, FORKS)
        self.assertTrue(out.startswith("# 分叉扫描报告 20260101-abcdef1234"))
        self.assertIn("- 提交：`abcdef1234` 调整行高换算", out)
        self.assertIn("- 适配器：`prebuilt` prebuilt", out)
        self.assertIn("- 口径指纹：`fp123`", out)
        self.assertIn("### 行高取整\\|不一致 · high", out)        # 管道符转义
        self.assertIn("- fact: 行高换算", out)
        self.assertIn("- impact: 列表和面板差 1px", out)
        self.assertIn("- 人工备注: 人工确认过", out)
        self.assertIn("- 差异：301 twips → `src/a.ts:2`=401 / `src/b.ts:2`=400", out)
        self.assertIn("- key: `k1` · layers: samename,fieldset · score: 1.0", out)
        self.assertIn("- `src/a.ts:1-2:f`", out)
        self.assertIn("## 非分叉（1）", out)
        self.assertIn("## 未判断（1）", out)

    def test_md_empty(self):
        out = render.snapshot_md({}, [])
        self.assertIn("# 分叉扫描报告", out)


class SnapshotJsonTest(unittest.TestCase):
    def test_json_roundtrip(self):
        doc = json.loads(render.snapshot_json(SNAP, FORKS))
        self.assertEqual(doc["snapshot"]["name"], "20260101-abcdef1234")
        self.assertEqual([f["key"] for f in doc["forks"]], ["k1", "k2", "k3", "k4", "k5"])


class DiffTextTest(unittest.TestCase):
    def test_render_text_all_sections(self):
        result = {
            "counts_a": {"要处理": 1, "未判断": 1},
            "counts_b": {"要处理": 2, "一致": 1},
            "unchanged": [],
            "transitioned": [{"state": "要处理", "from_state": "待复核", "title": "从待复核升上来",
                              "key": "kt", "members": ["src/a.ts:1-1:f"]}],
            "changed": [{"state": "一致", "from_state": "一致", "overlap": 0.6667,
                         "title": "", "key": "kc",
                         "members": ["src/m%d.ts:1-1:f" % i for i in range(7)]}],
            "new": [{"state": "要处理", "title": "新发现", "key": "kn",
                     "members": ["src/n.ts:1-1:f"]}],
            "vanished": [{"state": "一致", "title": "已消失", "key": "kv",
                          "members": ["src/v.ts:1-1:f"]}],
            "transitions": {"待复核→要处理": 1},
        }
        out = diff_mod.render_text("A", "B", result, ["口径提示 A", "adapter 版本不同"])
        self.assertIn("对比 A → B", out)
        self.assertIn("口径提示：", out)
        self.assertIn("- 口径提示 A", out)
        self.assertIn("- adapter 版本不同", out)
        self.assertIn("要处理  1 → 2", out)
        self.assertIn("新增 1 · 消失 1 · 成员变化 1 · 状态变化 1", out)
        self.assertIn("## 新增", out)
        self.assertIn("## 消失", out)
        self.assertIn("## 成员变化", out)
        self.assertIn("## 状态变化", out)
        self.assertIn("(待复核 → 要处理)", out)
        self.assertIn("(重叠 67%, 原状态 一致)", out)
        self.assertIn("… 共 7 个成员", out)
        self.assertIn("(无标题)", out)

    def test_render_text_no_warnings_and_empty(self):
        result = {"counts_a": {}, "counts_b": {}, "unchanged": [], "transitioned": [],
                  "changed": [], "new": [], "vanished": [], "transitions": {}}
        out = diff_mod.render_text("A", "B", result, [])
        self.assertNotIn("口径提示", out)
        self.assertIn("新增 0 · 消失 0 · 成员变化 0 · 状态变化 0", out)


if __name__ == "__main__":
    unittest.main()
