import unittest

from tests.helpers import SRC  # noqa: F401  (把 src 加进 sys.path)

from divergence.merge import merge
from divergence.model import group_key, overlap_ratio, member_key, parse_member


def _group(members, score=0.5, evidence=""):
    return {"members": members, "score": score, "evidence": evidence}


class MergeTest(unittest.TestCase):
    def test_cross_layer_overlap_merges(self):
        a = _group(["src/a.ts:1-3:f", "src/b.ts:1-3:f"], 0.9, "name:f")
        b = _group(["src/a.ts:1-3:f"], 0.5, "fields:x")  # 单成员层会被 run_layer 过滤，这里直接测 merge
        out = merge([("samename", a), ("fieldset", b)], ["samename", "fieldset"])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["layers"], ["samename", "fieldset"])
        self.assertEqual(out[0]["members"], ["src/a.ts:1-3:f", "src/b.ts:1-3:f"])
        self.assertEqual(out[0]["score"], 0.9)
        self.assertEqual(out[0]["cid"], "c001")

    def test_disjoint_groups_stay_separate_and_sorted(self):
        g1 = _group(["src/a.ts:1-3:f", "src/b.ts:1-3:f"], 0.5)
        g2 = _group(["src/c.ts:1-3:g", "src/d.ts:1-3:g"], 0.9)
        out = merge([("samename", g1), ("samename", g2)], ["samename"])
        self.assertEqual([c["cid"] for c in out], ["c001", "c002"])
        self.assertEqual(out[0]["members"], ["src/c.ts:1-3:g", "src/d.ts:1-3:g"])  # 分数高的在前

    def test_member_cap_and_evidence(self):
        members = ["src/f%d.ts:1-2:f" % i for i in range(40)]
        out = merge([("samename", _group(members, 0.2, "name:f"))], ["samename"])
        self.assertEqual(len(out[0]["members"]), 30)
        self.assertIn("成员并集截断:40->30", out[0]["evidence"])

    def test_model_helpers(self):
        self.assertEqual(parse_member("src/a.ts:3-7:f"), ("src/a.ts", 3, 7, "f"))
        self.assertEqual(member_key("src/a.ts:3-7:f"), ("src/a.ts", "f"))
        k1 = group_key(["src/a.ts:1-2:f", "src/b.ts:1-2:f"])
        k2 = group_key(["src/b.ts:9-12:f", "src/a.ts:4-5:f"])
        self.assertEqual(k1, k2)          # 行号、顺序不影响稳定身份
        self.assertEqual(overlap_ratio({1, 2}, {2, 3}), 0.5)


if __name__ == "__main__":
    unittest.main()
