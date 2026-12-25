"""跨语言规范 JSON（spec/*.json）与 L0 langs.py 黄金测试向量。"""
import json
import math
import os
import tempfile
import unittest
from decimal import Decimal

from divergence import adapters, config, langs, profiles, protocol
from divergence.adapters.prebuilt import Prebuilt
from divergence.algorithms import ast_engine

from tests.helpers import ROOT

LEX_FIXTURE = os.path.join(ROOT, "fixtures", "lex_cases.json")
SPEC_DIR = os.path.join(ROOT, "spec")


def _load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


class SharedSpecTest(unittest.TestCase):
    def test_lex_golden_vectors(self):
        cases = _load_json(LEX_FIXTURE)
        for row in cases["rs_raw_start"]:
            got = langs.rs_raw_start(row["line"], row["j"])
            exp = tuple(row["expected"]) if row["expected"] is not None else None
            self.assertEqual(got, exp, "rs_raw_start(%r, %r)" % (row["line"], row["j"]))
        for row in cases["rs_char_end"]:
            got = langs.rs_char_end(row["line"], row["j"])
            self.assertEqual(got, row["expected"], "rs_char_end(%r, %r)" % (row["line"], row["j"]))
        for row in cases["strip_num_suffix"]:
            got = langs.strip_num_suffix(row["raw"])
            self.assertEqual(got, row["expected"], "strip_num_suffix(%r)" % row["raw"])
        for row in cases["parse_number"]:
            got = langs.parse_number(row["tok"])
            if row["kind"] == "none":
                self.assertIsNone(got, "parse_number(%r)" % row["tok"])
            elif row["kind"] == "int":
                self.assertIsInstance(got, int)
                self.assertEqual(str(got), row["expected"])
            else:
                self.assertIsInstance(got, Decimal)
                self.assertEqual(str(got), row["expected"])
        for row in cases["parse_number_float"]:
            got = langs.parse_number_float(row["tok"])
            if row["expected"] is None:
                self.assertIsNone(got, "parse_number_float(%r)" % row["tok"])
            else:
                self.assertAlmostEqual(got, row["expected"], msg="parse_number_float(%r)" % row["tok"])

    def test_langs_seam2_edge_cases(self):
        neg_zero = langs.parse_number_float("-0.0")
        self.assertIsNotNone(neg_zero)
        assert neg_zero is not None
        self.assertEqual(neg_zero, 0.0)
        self.assertGreater(math.copysign(1.0, neg_zero), 0.0)
        self.assertEqual(langs.strip_num_suffix("0x1f32"), "0x1f32")
        self.assertEqual(langs.strip_num_suffix("0xaf64"), "0xaf64")
        self.assertEqual(langs.strip_num_suffix("-0x1f32"), "-0x1f32")
        self.assertEqual(langs.strip_num_suffix("0x10u32"), "0x10")
        self.assertIsNone(langs.rs_char_end("'\\x + 'a'", 0))
        self.assertIsNone(langs.rs_char_end("'\\n\t'", 0))

    def test_protocol_matches_spec_json(self):
        spec = _load_json(os.path.join(SPEC_DIR, "protocol.json"))
        self.assertEqual(protocol.VERSIONS, spec["versions"])
        self.assertEqual(protocol.GROUP_MIN_MEMBERS, spec["standards"]["group_min_members"])
        self.assertEqual(protocol.MIN_EVIDENCE, spec["standards"]["min_evidence"])
        self.assertEqual(protocol.MAX_TITLE, spec["standards"]["max_title"])
        self.assertEqual(protocol.MAX_EXTRA_READS, spec["standards"]["max_extra_reads"])
        self.assertEqual(protocol.VERDICTS, tuple(spec["verdicts"]))
        self.assertEqual(protocol.CONSISTENTS, tuple(spec["consistents"]))
        self.assertEqual(protocol.SEVERITIES, tuple(spec["severities"]))
        self.assertEqual(protocol.STATUSES, tuple(spec["statuses"][k] for k in spec["status_order"]))
        self.assertEqual(protocol.EXIT_OK, spec["exit_codes"]["ok"])
        self.assertEqual(protocol.EXIT_FINDINGS, spec["exit_codes"]["findings"])
        self.assertEqual(protocol.EXIT_USAGE, spec["exit_codes"]["usage"])
        self.assertEqual(protocol.EXIT_MISSING, spec["exit_codes"]["missing"])
        self.assertEqual(protocol.EXIT_JUDGE_FAIL, spec["exit_codes"]["judge_fail"])

    def test_adapters_and_profiles_share_language_extensions(self):
        spec = _load_json(os.path.join(SPEC_DIR, "languages.json"))
        pairs = (
            ("py", "scip-python", "py"),
            ("ts", "scip-typescript", "ts"),
            ("rs", "scip-rust", "rs"),
        )
        for lang_id, adapter_name, profile_name in pairs:
            expected = tuple(spec["languages"][lang_id]["extensions"])
            self.assertEqual(langs.extensions_for(lang_id), expected)
            self.assertEqual(adapters.get(adapter_name).extensions, expected)
            self.assertEqual(profiles.get(profile_name).extensions, expected)

    def test_ast_engine_raw_string_uses_shared_rs_raw_start(self):
        class _FakeNode:
            def __init__(self, raw):
                self.type = "raw_string_literal"
                self.children = ()
                self.start_byte = 0
                self.end_byte = len(raw)

        for raw, expected in (
            (b'r"hello"', "hello"),
            (b'r#"a "b" c"#', 'a "b" c'),
            (b'br##"bytes"##', "bytes"),
            (b'not_raw', None),
        ):
            self.assertEqual(ast_engine._ts_str_literal(_FakeNode(raw), raw), expected)

    def test_prebuilt_resolve_path_shared(self):
        adapter = Prebuilt()
        empty_cfg = config.Config({})
        self.assertEqual(adapter.available(empty_cfg), (True, ""))
        with tempfile.TemporaryDirectory() as tmp:
            idx = os.path.join(tmp, "index.scip")
            with open(idx, "w", encoding="utf-8") as fh:
                fh.write("{}")
            cfg = config.Config({"adapter": {"path": idx}})
            self.assertEqual(adapter.available(cfg), (True, ""))
            self.assertEqual(adapter._source(tmp, cfg), os.path.abspath(idx))
            missing = os.path.join(tmp, "missing.json")
            bad_cfg = config.Config({"adapter": {"path": missing}})
            ok, msg = adapter.available(bad_cfg)
            self.assertFalse(ok)
            self.assertIn("prebuilt 找不到索引", msg)
            with self.assertRaises(adapters.AdapterError):
                adapter._source(tmp, bad_cfg)


if __name__ == "__main__":
    unittest.main()
