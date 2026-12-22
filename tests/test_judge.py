import unittest

from tests.helpers import SRC  # noqa: F401

from divergence.judge import (Invalid, parse_json_reply, state_of, validate)

MEMBERS = ["src/rules.ts:3-7:rowHeightPx", "src/panel.ts:3-7:rowHeightPx"]


def good(fork=True, no=True):
    doc = {
        "verdict": "fork" if fork else "shared-shape",
        "consistent": "no" if no else ("yes" if fork else "unknown"),
        "confidence": "high",
        "fact": "行高换算在排版与属性面板里各写一份",
        "evidence": ["src/rules.ts:4 读了 heightTwips", "src/panel.ts:6 用了 Math.floor"],
        "extra_reads": 0,
    }
    if fork:
        doc.update({
            "title": "行高换算取整不一致",
            "impact": "同一行在列表里是 400px，在属性面板里可能少 1px",
            "severity": "high",
        })
    if fork and no:
        doc["diff_points"] = [{
            "when": "heightTwips = 301",
            "a": {"ref": "src/rules.ts:6", "result": "401"},
            "b": {"ref": "src/panel.ts:6", "result": "401"},
        }]
        doc["divergence"] = "src/rules.ts:6 用 round，src/panel.ts:6 用 floor"
    return doc


class ValidateTest(unittest.TestCase):
    def test_good_doc_passes(self):
        validate(good(), MEMBERS)

    def test_fork_needs_title_impact_severity(self):
        doc = good()
        del doc["impact"]
        with self.assertRaises(Invalid) as ctx:
            validate(doc, MEMBERS)
        self.assertIn("impact", str(ctx.exception))

    def test_consistent_no_needs_diff_points_and_divergence(self):
        doc = good()
        doc["diff_points"] = []
        with self.assertRaises(Invalid) as ctx:
            validate(doc, MEMBERS)
        self.assertIn("diff_points", str(ctx.exception))

    def test_evidence_line_must_be_in_shown_window(self):
        doc = good()
        doc["evidence"] = ["src/rules.ts:99 不在材料范围", "src/panel.ts:4 ok"]
        with self.assertRaises(Invalid) as ctx:
            validate(doc, MEMBERS)
        self.assertIn("不在材料包范围内", str(ctx.exception))

    def test_needs_two_evidence(self):
        doc = good()
        doc["evidence"] = ["src/rules.ts:4 只有一条"]
        with self.assertRaises(Invalid):
            validate(doc, MEMBERS)

    def test_extra_reads_must_be_zero(self):
        doc = good()
        doc["extra_reads"] = 2
        with self.assertRaises(Invalid):
            validate(doc, MEMBERS)

    def test_shared_shape_does_not_need_title(self):
        validate(good(fork=False, no=False), MEMBERS)

    def test_parse_json_reply_accepts_code_fence(self):
        doc = parse_json_reply('好的：\n```json\n{"verdict": "fork"}\n```\n')
        self.assertEqual(doc["verdict"], "fork")
        doc2 = parse_json_reply('```json\n{"verdict": "fork", "fact": "a```b"}\n```')
        self.assertEqual(doc2["fact"], "a```b")
        with self.assertRaises(Invalid):
            parse_json_reply("没有 JSON")

    def test_validate_hardened_checks(self):
        # bool extra_reads rejected
        doc = good()
        doc["extra_reads"] = False
        with self.assertRaises(Invalid):
            validate(doc, MEMBERS)
        # end line out of window rejected
        doc = good()
        doc["evidence"] = ["src/rules.ts:3-999 bad range", "src/panel.ts:4 ok"]
        with self.assertRaises(Invalid):
            validate(doc, MEMBERS)
        # diff_points bad ref rejected
        doc = good()
        doc["diff_points"][0]["a"]["ref"] = "src/rules.ts:999"
        with self.assertRaises(Invalid):
            validate(doc, MEMBERS)
        # diff_points empty field rejected
        doc = good()
        doc["diff_points"][0]["b"]["result"] = "   "
        with self.assertRaises(Invalid):
            validate(doc, MEMBERS)
        # canonical out of range rejected
        doc = good()
        doc["canonical"] = "src/rules.ts:999"
        with self.assertRaises(Invalid):
            validate(doc, MEMBERS)


class StateTest(unittest.TestCase):
    def test_ai_only(self):
        self.assertEqual(state_of({"verdict": "fork", "consistent": "no"}), "要处理")
        self.assertEqual(state_of({"verdict": "fork", "consistent": "yes"}), "一致")
        self.assertEqual(state_of({"verdict": "fork", "consistent": "unknown"}), "待复核")
        self.assertEqual(state_of({"verdict": "shared-shape"}), "非分叉")
        self.assertEqual(state_of({"verdict": "unrelated"}), "非分叉")
        self.assertEqual(state_of({"verdict": "unsure"}), "未判断")
        self.assertEqual(state_of(None, None), "未判断")

    def test_human_overrides_ai(self):
        ai = {"verdict": "shared-shape", "consistent": "unknown"}
        human = {"verdict": "fork", "consistent": "no"}
        self.assertEqual(state_of(ai, human), "要处理")
        self.assertEqual(state_of({"verdict": "fork", "consistent": "no"},
                                  {"verdict": "fork", "consistent": "yes"}), "一致")
        self.assertEqual(state_of({"verdict": "fork", "consistent": "no"},
                                  {"verdict": "unrelated"}), "非分叉")
        # 人只确认是 fork、没确认一致性 -> 待复核
        self.assertEqual(state_of({"verdict": "fork", "consistent": "no"},
                                  {"verdict": "fork"}), "待复核")


if __name__ == "__main__":
    unittest.main()
