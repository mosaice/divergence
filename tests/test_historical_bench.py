import os
import sys
import unittest

from tests.helpers import ROOT

SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import historical_bench as hb  # noqa: E402


class HistoricalBenchTest(unittest.TestCase):
    def test_summarize_recall_and_median(self):
        rows = [
            {"status": "ok", "rank": 3},
            {"status": "ok", "rank": 7},
            {"status": "ok", "rank": 15},
            {"status": "ok", "rank": None},
            {"status": "missing_cache", "rank": None},
        ]
        s = hb.summarize(rows)
        self.assertEqual(s["cases"], 5)
        self.assertEqual(s["evaluated"], 4)
        self.assertEqual(s["found_any"], 3)
        self.assertEqual(s["recall_at"]["10"], 0.4)
        self.assertEqual(s["recall_at"]["25"], 0.6)
        self.assertEqual(s["recall_at"]["50"], 0.6)
        self.assertEqual(s["median_rank"], 7)

    def test_member_map_parses_file_and_name(self):
        ms = hb._member_map({"members": [
            "src/a.ts:1-3:foo", "src/b.py:10-20:Bar#baz"]})
        self.assertEqual(ms, {("src/a.ts", "foo"), ("src/b.py", "Bar#baz")})


if __name__ == "__main__":
    unittest.main()
