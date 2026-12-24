"""流式二进制 `.scip` Protobuf 读写与安全路径解析测试。"""
import json
import os
import tempfile
import unittest

from divergence import indexfile
from divergence.indexfile import (
    MAX_DOCUMENT_BYTES,
    IndexError_,
    _enc_ld,
    _enc_varint,
    encode_scip_index,
    iter_documents,
    merge_scip_files,
    resolve_scip_paths,
)


class IndexfileBinaryScipTest(unittest.TestCase):
    def test_roundtrip_and_unknown_fields_skip(self):
        docs = [
            {
                "relative_path": "src/a.rs",
                "language": "rust",
                "position_encoding": 1,
                "occurrences": [
                    {
                        "range": [0, 0, 2, 1],
                        "symbol": "rust-analyzer cargo x 0.1.0 a/calc().",
                        "symbol_roles": 1,
                        "enclosing_range": [0, 0, 5, 1],
                    }
                ],
                "symbols": [
                    {
                        "symbol": "rust-analyzer cargo x 0.1.0 a/Row#",
                        "relationships": [
                            {
                                "symbol": "rust-analyzer cargo x 0.1.0 a/Calc#",
                                "is_implementation": True,
                            }
                        ],
                    }
                ],
            }
        ]
        wire = bytearray()
        wire.extend(_enc_ld(1, b"fake-metadata"))
        wire.extend(encode_scip_index(docs))
        wire.extend(_enc_varint(10 << 3) + _enc_varint(999))  # unknown varint
        wire.extend(_enc_varint((11 << 3) | 5) + b"\x01\x02\x03\x04")  # unknown fixed32
        wire.extend(_enc_varint((12 << 3) | 1) + b"\x01" * 8)  # unknown fixed64
        wire.extend(_enc_ld(3, b"fake-external-sym"))

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "index.scip")
            with open(path, "wb") as fh:
                fh.write(wire)
            got = list(iter_documents(path))
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["relative_path"], "src/a.rs")
        self.assertEqual(got[0]["language"], "rust")
        self.assertEqual(got[0]["position_encoding"], 1)
        self.assertEqual(got[0]["occurrences"][0]["enclosing_range"], [0, 0, 5, 1])
        self.assertTrue(got[0]["symbols"][0]["relationships"][0]["is_implementation"])

    def test_unpacked_int32_range_supported(self):
        # Occurrence: field 1 unpacked varint (wire type 0) repeated
        occ = (
            _enc_varint(1 << 3) + _enc_varint(2)
            + _enc_varint(1 << 3) + _enc_varint(4)
            + _enc_varint(1 << 3) + _enc_varint(5)
            + _enc_varint(1 << 3) + _enc_varint(8)
        )
        doc = _enc_ld(1, b"src/u.py") + _enc_ld(2, occ)
        raw = _enc_ld(2, doc)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "index.scip")
            with open(path, "wb") as fh:
                fh.write(raw)
            got = list(iter_documents(path))
        self.assertEqual(got[0]["occurrences"][0]["range"], [2, 4, 5, 8])

    def test_oversized_document_rejected(self):
        huge = _enc_varint((2 << 3) | 2) + _enc_varint(MAX_DOCUMENT_BYTES + 1)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "bad.scip")
            with open(path, "wb") as fh:
                fh.write(huge)
            with self.assertRaises(IndexError_):
                list(iter_documents(path))

    def test_merge_scip_files_rewrites_relative_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            p1 = os.path.join(tmp, "a.scip")
            p2 = os.path.join(tmp, "b.scip")
            out = os.path.join(tmp, "merged.scip")
            with open(p1, "wb") as fh:
                fh.write(encode_scip_index([{"relative_path": "src/lib.rs", "language": "rust"}]))
            with open(p2, "wb") as fh:
                fh.write(encode_scip_index([{"relative_path": "src/main.rs", "language": "rust"}]))
            merge_scip_files([(p1, "crates/a"), (p2, "crates/b")], out)
            got = list(iter_documents(out))
            self.assertEqual(
                [d["relative_path"] for d in got],
                ["crates/a/src/lib.rs", "crates/b/src/main.rs"],
            )

    def test_resolve_scip_paths_and_invalid_meta(self):
        with tempfile.TemporaryDirectory() as tmp:
            single = os.path.join(tmp, "index.scip")
            with open(single, "wb") as fh:
                fh.write(encode_scip_index([]))
            self.assertEqual(resolve_scip_paths(tmp), [single])

            with open(os.path.join(tmp, "meta.json"), "w", encoding="utf-8") as fh:
                json.dump({"scip_files": ["../escape.scip"]}, fh)
            self.assertEqual(resolve_scip_paths(tmp), [])

            with open(os.path.join(tmp, "meta.json"), "w", encoding="utf-8") as fh:
                fh.write("{broken")
            with self.assertRaises(IndexError_):
                resolve_scip_paths(tmp)

    def test_multibyte_varint_in_buf_decoder(self):
        long_sym = "scip-python python pkg 0.1.0 " + ("m" * 200) + "()."
        docs = [
            {
                "relative_path": "src/big.py",
                "language": "python",
                "occurrences": [
                    {
                        "range": [300, 12, 305, 180],
                        "symbol": long_sym,
                        "symbol_roles": 1,
                        "enclosing_range": [290, 0, 1500, 4],
                    }
                ],
            }
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "big.scip")
            with open(path, "wb") as fh:
                fh.write(encode_scip_index(docs))
            got = list(iter_documents(path))
        occ = got[0]["occurrences"][0]
        self.assertEqual(occ["symbol"], long_sym)
        self.assertEqual(occ["range"], [300, 12, 305, 180])
        self.assertEqual(occ["enclosing_range"], [290, 0, 1500, 4])

    def test_missing_file_raises(self):
        with self.assertRaises(indexfile.IndexError_):
            list(iter_documents("/nonexistent/path/index.scip"))


if __name__ == "__main__":
    unittest.main()
