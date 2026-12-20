import unittest

from tests.helpers import SRC  # noqa: F401

from divergence import scipdesc as sd

BASE = "scip-typescript npm demo 0.1.0 src/`src/a.ts`/"


class ScipDescTest(unittest.TestCase):
    def test_desc_of_and_split(self):
        self.assertEqual(sd.desc_of(BASE + "rowHeightPx()."), "rowHeightPx().")
        self.assertEqual(sd.split_sym(BASE + "rowHeightPx()."), "rowHeightPx().")
        self.assertIsNone(sd.split_sym("local 1"))
        self.assertIsNone(sd.split_sym("just-a-word"))
        self.assertEqual(sd.desc_of(""), "")
        self.assertEqual(sd.desc_of("local 1"), "")
        self.assertEqual(sd.desc_of("a b c d e"), "e")

    def test_top_name(self):
        self.assertEqual(sd.top_name(BASE + "rowHeightPx()."), "rowHeightPx")
        self.assertEqual(sd.top_name(BASE + "Row#"), "Row")
        self.assertIsNone(sd.top_name(BASE + "Row#member."))
        self.assertIsNone(sd.top_name(BASE + "Row#method()."))
        self.assertIsNone(sd.top_name(BASE + "module/"))
        self.assertIsNone(sd.top_name(BASE + "anon:"))
        self.assertIsNone(sd.top_name("local 1"))
        self.assertIsNone(sd.top_name(""))

    def test_type_name(self):
        self.assertEqual(sd.type_name(BASE + "Row#"), "Row")
        self.assertIsNone(sd.type_name(BASE + "Row#field."))
        self.assertIsNone(sd.type_name(BASE + "Row#Inner#"))
        self.assertIsNone(sd.type_name(BASE + "rowHeightPx()."))
        self.assertIsNone(sd.type_name("local 1"))

    def test_units_and_features(self):
        self.assertTrue(sd.is_unit_desc("f()."))
        self.assertTrue(sd.is_unit_desc("Class#m()."))
        self.assertTrue(sd.is_unit_desc("constName."))
        self.assertFalse(sd.is_unit_desc("Row#heightTwips."))   # 类型字段不是单元
        self.assertFalse(sd.is_unit_desc("Row#"))
        self.assertTrue(sd.is_feature_desc("Row#heightTwips."))
        self.assertTrue(sd.is_feature_desc("constName."))
        self.assertFalse(sd.is_feature_desc("f()."))
        self.assertFalse(sd.is_feature_desc("Row#m()."))
        self.assertFalse(sd.is_feature_desc("anon:member."))

    def test_short_name(self):
        self.assertEqual(sd.short_name("rowHeightPx()."), "rowHeightPx")
        self.assertEqual(sd.short_name("Row#heightTwips."), "heightTwips")
        self.assertEqual(sd.short_name("constName."), "constName")

    def test_field_owners(self):
        sym = BASE + "Row#Inner#field."
        owners = sd.field_owners(sym)
        self.assertEqual(owners, [BASE + "Row#Inner#", BASE + "Row#"])
        self.assertEqual(sd.field_owners("local 1"), [])
        self.assertEqual(sd.field_owners(BASE + "Row#"), [])
        self.assertEqual(sd.field_owners(BASE + "Row#m()."), [])

    def test_range_lines(self):
        self.assertEqual(sd.range_lines([1, 0, 3, 4]), (1, 3))
        self.assertEqual(sd.range_lines([5, 0]), (5, 5))
        self.assertEqual(sd.range_lines(None), (0, 0))


if __name__ == "__main__":
    unittest.main()
