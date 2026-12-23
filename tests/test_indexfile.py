import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

from divergence import indexfile
from tests.helpers import SRC  # noqa: F401


class IndexFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dv_idx_")
        self.path = os.path.join(self.tmp, "scip.json")
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump({"metadata": {"version": 2},
                       "documents": [{"relative_path": "src/a.ts", "occurrences": []},
                                     {"relative_path": "src/b.ts", "occurrences": []}]},
                      fh)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_reads_documents(self):
        docs = list(indexfile.iter_documents(self.path))
        self.assertEqual([d["relative_path"] for d in docs], ["src/a.ts", "src/b.ts"])

    def test_missing_file(self):
        with self.assertRaises(indexfile.IndexError_) as ctx:
            list(indexfile.iter_documents(os.path.join(self.tmp, "nope.json")))
        self.assertIn("索引不存在", str(ctx.exception))

    def test_fallback_without_ijson(self):
        with mock.patch.dict(sys.modules, {"ijson": None}):
            docs = list(indexfile.iter_documents(self.path))
            self.assertEqual(len(docs), 2)
            # 坏 JSON -> 明确报错
            bad = os.path.join(self.tmp, "bad.json")
            with open(bad, "w", encoding="utf-8") as fh:
                fh.write("{oops")
            with self.assertRaises(indexfile.IndexError_) as ctx:
                list(indexfile.iter_documents(bad))
            self.assertIn("不是合法 JSON", str(ctx.exception))
            # 超过整份加载上限 -> 提示装 ijson
            with mock.patch.object(indexfile, "LARGE_INDEX", 1):
                with self.assertRaises(indexfile.IndexError_) as ctx:
                    list(indexfile.iter_documents(self.path))
                self.assertIn("ijson", str(ctx.exception))

    def test_uses_ijson_streaming_when_available(self):
        seen = {}

        def items(fh, prefix, use_float=True):
            seen["prefix"] = prefix
            seen["use_float"] = use_float
            for d in ({"relative_path": "s/a"}, {"relative_path": "s/b"}):
                yield d

        fake = types.ModuleType("ijson")
        fake.items = items  # pyright: ignore[reportAttributeAccessIssue]
        with mock.patch.dict(sys.modules, {"ijson": fake}):
            docs = list(indexfile.iter_documents(self.path))
        self.assertEqual([d["relative_path"] for d in docs], ["s/a", "s/b"])
        self.assertEqual(seen, {"prefix": "documents.item", "use_float": True})


if __name__ == "__main__":
    unittest.main()
