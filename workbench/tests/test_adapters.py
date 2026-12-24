import json
import os
import shutil
import stat
import tempfile
import unittest
from unittest import mock

from divergence import adapters
from divergence.config import Config
from divergence.log import QUIET

from tests.helpers import SRC, copy_tiny  # noqa: F401

TS_SCRIPT = """#!/bin/sh
if [ "$1" = "--version" ]; then echo "scip-typescript 0.6.2"; exit 0; fi
echo "$@" >> "%(record)s"
out=""
while [ $# -gt 0 ]; do
  if [ "$1" = "--output" ]; then out="$2"; shift; fi
  shift
done
cp "%(sample)s" "$out"
exit 0
"""


def _write_exec(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)


class RegistryTest(unittest.TestCase):
    def test_names_and_unknown(self):
        self.assertEqual(adapters.names(), ["prebuilt", "scip-python", "scip-rust", "scip-typescript"])
        a = adapters.get("prebuilt")
        self.assertIsInstance(a, adapters.Adapter)
        with self.assertRaises(adapters.AdapterError) as ctx:
            adapters.get("nope")
        self.assertIn("prebuilt", str(ctx.exception))

    def test_check_scip_rejects_bad_output(self):
        tmp = tempfile.mkdtemp(prefix="dv_ad_")
        try:
            empty = os.path.join(tmp, "empty.json")
            with open(empty, "w") as fh:
                fh.write('{"documents": []}')
            with self.assertRaises(adapters.AdapterError):
                adapters.check_scip(empty)
            with self.assertRaises(adapters.AdapterError):
                adapters.check_scip(os.path.join(tmp, "missing.json"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class PrebuiltTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dv_pre_")
        self.repo = copy_tiny(os.path.join(self.tmp, "repo"))
        self.out = os.path.join(self.tmp, "out")
        os.makedirs(self.out)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_available_and_version(self):
        a = adapters.get("prebuilt")
        self.assertEqual(a.available(Config()), (True, ""))
        self.assertEqual(a.version(Config()), "prebuilt")

    def test_build_from_explicit_path(self):
        a = adapters.get("prebuilt")
        cfg = Config({"adapter": {"path": os.path.join(self.repo, "index.scip")}})
        meta = a.build(self.repo, self.out, cfg, QUIET)
        self.assertTrue(os.path.exists(os.path.join(self.out, "index.scip")))
        self.assertEqual(meta["adapter"], "prebuilt")
        self.assertEqual(meta["source"], "index.scip")
        with open(os.path.join(self.out, "meta.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["adapter"], "prebuilt")
        self.assertEqual(adapters.read_meta(self.out)["adapter"], "prebuilt")

    def test_build_from_repo_root_index(self):
        a = adapters.get("prebuilt")
        meta = a.build(self.repo, self.out, Config(), QUIET)
        self.assertEqual(meta["source"], "index.scip")

    def test_missing_source_raises(self):
        a = adapters.get("prebuilt")
        cfg = Config({"adapter": {"path": os.path.join(self.tmp, "nope.json")}})
        with self.assertRaises(adapters.AdapterError) as ctx:
            a.build(self.repo, self.out, cfg, QUIET)
        self.assertIn("prebuilt 找不到索引", str(ctx.exception))


class ScipTypeScriptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dv_scip_")
        self.repo = copy_tiny(os.path.join(self.tmp, "repo"))
        self.tc = os.path.join(self.tmp, "tc")
        self.record = os.path.join(self.tmp, "args.txt")
        _write_exec(os.path.join(self.tc, "node/node_modules/.bin/scip-typescript"),
                    TS_SCRIPT % {"record": self.record, "sample": os.path.join(self.repo, "index.scip")})
        self.cfg = Config({"adapter": {"toolchain": self.tc, "name": "scip-typescript"}})
        self.out = os.path.join(self.tmp, "out")
        os.makedirs(self.out)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_unavailable_without_toolchain(self):
        with mock.patch.dict(os.environ, {"PATH": ""}):
            ok, reason = adapters.get("scip-typescript").available(Config())
        self.assertFalse(ok)
        self.assertIn("scip-typescript", reason)

    def test_missing_one_tool_reports_it(self):
        os.remove(os.path.join(self.tc, "node/node_modules/.bin/scip-typescript"))
        with mock.patch.dict(os.environ, {"PATH": ""}):
            ok, reason = adapters.get("scip-typescript").available(self.cfg)
        self.assertFalse(ok)
        self.assertIn("scip-typescript", reason)

    def test_available_and_version(self):
        a = adapters.get("scip-typescript")
        self.assertEqual(a.available(self.cfg), (True, ""))
        ver = a.version(self.cfg)
        self.assertIn("0.6.2", ver)

    def test_build_runs_indexer_and_export(self):
        a = adapters.get("scip-typescript")
        meta = a.build(self.repo, self.out, self.cfg, QUIET)
        self.assertEqual(meta["adapter"], "scip-typescript")
        self.assertIn("0.6.2", meta["adapter_version"])
        self.assertTrue(meta["elapsed_sec"] >= 0)
        self.assertTrue(os.path.getsize(os.path.join(self.out, "index.scip")) > 0)
        with open(self.record, encoding="utf-8") as fh:
            args = fh.read()
        self.assertIn("index", args)
        self.assertNotIn("--pnpm-workspaces", args)

    def test_build_passes_pnpm_workspaces_flag(self):
        with open(os.path.join(self.repo, "pnpm-workspace.yaml"), "w", encoding="utf-8") as fh:
            fh.write("packages:\n  - 'packages/*'\n")
        adapters.get("scip-typescript").build(self.repo, self.out, self.cfg, QUIET)
        with open(self.record, encoding="utf-8") as fh:
            self.assertIn("--pnpm-workspaces", fh.read())

    def test_indexer_failure_is_adapter_error(self):
        _write_exec(os.path.join(self.tc, "node/node_modules/.bin/scip-typescript"),
                    "#!/bin/sh\necho 'boom' >&2\nexit 3\n")
        with self.assertRaises(adapters.AdapterError) as ctx:
            adapters.get("scip-typescript").build(self.repo, self.out, self.cfg, QUIET)
        self.assertIn("退出码 3", str(ctx.exception))

    def test_missing_index_file_is_adapter_error(self):
        _write_exec(os.path.join(self.tc, "node/node_modules/.bin/scip-typescript"),
                    "#!/bin/sh\nexit 0\n")
        with self.assertRaises(adapters.AdapterError) as ctx:
            adapters.get("scip-typescript").build(self.repo, self.out, self.cfg, QUIET)
        self.assertIn("没有产出", str(ctx.exception))


PY_SCRIPT = """#!/bin/sh
if [ "$1" = "--version" ]; then echo "scip-python 0.6.8"; exit 0; fi
echo "$@" >> "%(record)s"
out=""
while [ $# -gt 0 ]; do
  if [ "$1" = "--output" ]; then out="$2"; shift; fi
  shift
done
cp "%(sample)s" "$out"
exit 0
"""


class ScipPythonTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dv_scip_py_")
        self.repo = copy_tiny(os.path.join(self.tmp, "repo"))
        self.tc = os.path.join(self.tmp, "tc")
        self.record = os.path.join(self.tmp, "args.txt")
        _write_exec(os.path.join(self.tc, "node/node_modules/.bin/scip-python"),
                    PY_SCRIPT % {"record": self.record, "sample": os.path.join(self.repo, "index.scip")})
        self.cfg = Config({"adapter": {"toolchain": self.tc, "name": "scip-python"}})
        self.out = os.path.join(self.tmp, "out")
        os.makedirs(self.out)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_unavailable_without_tools(self):
        with mock.patch.dict(os.environ, {"PATH": ""}):
            ok, reason = adapters.get("scip-python").available(Config())
        self.assertFalse(ok)
        self.assertIn("scip-python", reason)
        self.assertIn("pnpm add -g @sourcegraph/scip-python", reason)

    def test_missing_one_tool_reports_it(self):
        os.remove(os.path.join(self.tc, "node/node_modules/.bin/scip-python"))
        with mock.patch.dict(os.environ, {"PATH": ""}):
            ok, reason = adapters.get("scip-python").available(self.cfg)
        self.assertFalse(ok)
        self.assertIn("scip-python", reason)

    def test_available_and_version(self):
        a = adapters.get("scip-python")
        self.assertEqual(a.available(self.cfg), (True, ""))
        ver = a.version(self.cfg)
        self.assertIn("0.6.8", ver)

    def test_build_runs_indexer_and_export(self):
        a = adapters.get("scip-python")
        meta = a.build(self.repo, self.out, self.cfg, QUIET)
        self.assertEqual(meta["adapter"], "scip-python")
        self.assertIn("0.6.8", meta["adapter_version"])
        self.assertTrue(os.path.exists(os.path.join(self.out, "index.scip")))
        self.assertTrue(os.path.exists(os.path.join(self.out, "index.scip")))
        with open(self.record, encoding="utf-8") as fh:
            args = fh.read()
        self.assertIn("index", args)
        self.assertIn("--project-name", args)
        self.assertIn(os.path.basename(self.repo), args)
        self.assertIn("--output", args)

    def test_indexer_failure_is_adapter_error(self):
        _write_exec(os.path.join(self.tc, "node/node_modules/.bin/scip-python"),
                    "#!/bin/sh\necho 'boom' >&2\nexit 3\n")
        with self.assertRaises(adapters.AdapterError) as ctx:
            adapters.get("scip-python").build(self.repo, self.out, self.cfg, QUIET)
        self.assertIn("退出码 3", str(ctx.exception))

    def test_missing_index_file_is_adapter_error(self):
        _write_exec(os.path.join(self.tc, "node/node_modules/.bin/scip-python"),
                    "#!/bin/sh\nexit 0\n")
        with self.assertRaises(adapters.AdapterError) as ctx:
            adapters.get("scip-python").build(self.repo, self.out, self.cfg, QUIET)
        self.assertIn("没有产出", str(ctx.exception))

    def test_empty_index_is_rejected(self):
        from divergence.indexfile import encode_scip_index

        empty_scip = os.path.join(self.tmp, "empty.scip")
        with open(empty_scip, "wb") as fh:
            fh.write(encode_scip_index([{"relative_path": "a.py"}]))
        os.remove(empty_scip)
        with open(empty_scip, "wb") as fh:
            fh.write(b"")
        with self.assertRaises(adapters.AdapterError) as ctx:
            adapters.check_scip(empty_scip)
        self.assertIn("没有产出", str(ctx.exception))

    def test_prebuilt_reuses_index_inside_index_dir(self):
        in_place = os.path.join(self.out, "index.scip")
        shutil.copyfile(os.path.join(self.repo, "index.scip"), in_place)
        stale = os.path.join(self.out, "stale.txt")
        with open(stale, "w", encoding="utf-8") as fh:
            fh.write("remove me")
        cfg = Config({"adapter": {"name": "prebuilt", "path": in_place}})
        meta = adapters.build_all(self.repo, self.out, ["prebuilt"], cfg, QUIET)
        self.assertEqual(meta["adapter"], "prebuilt")
        self.assertTrue(os.path.isfile(in_place))
        self.assertFalse(os.path.exists(stale))


if __name__ == "__main__":
    unittest.main()
