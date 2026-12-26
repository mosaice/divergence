#!/usr/bin/env python3
"""Offline L2 differential parity gate: Rust `dv scan` vs Python `workbench` `dv scan`.

Runs BOTH engines on 5 fixtures × 2 layer presets (10 cells total):
- fixtures/tiny, fixtures/tiny_py, fixtures/tiny_rs, examples/shop, examples/edge
- layers: samename,fieldset AND samename,fieldset,ast_shape

Strictly requires `tree-sitter` for ALL 4 languages (py, ts, js, rs) in Python.
Never dirties repo fixtures (copies each fixture into a temp dir for Python scan).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from _repo import ROOT as _PARITY_REPO_ROOT  # noqa: E402

PARITY_ROOT = Path(_PARITY_REPO_ROOT)
REQUIRED_BACKENDS = ("py", "ts", "js", "rs")
FIXTURES = (
    "fixtures/tiny",
    "fixtures/tiny_py",
    "fixtures/tiny_rs",
    "examples/shop",
    "examples/edge",
)
LAYER_PRESETS = (
    "samename,fieldset",
    "samename,fieldset,ast_shape",
)
EXTRA_SIGNAL_KEYS = (
    "numeric_diff",
    "diff_numbers",
    "ast_skel_sim",
    "ast_dec_shared",
    "same_base_impl",
    "producer_consumer",
    "has_literals",
    "literal_diff",
    "direct_call",
    "single_lit_only",
)
BOOL_SIGNAL_KEYS = (
    "numeric_diff",
    "same_base_impl",
    "producer_consumer",
    "has_literals",
    "literal_diff",
    "direct_call",
    "single_lit_only",
)


def _git_common_dir_parent(root: Path) -> Path | None:
    proc = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--path-format=absolute", "--git-common-dir"],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return None
    common_dir = proc.stdout.strip()
    if not common_dir:
        return None
    return Path(common_dir).parent


def _probe_python_backends(python_exe: Path) -> tuple[dict[str, str] | None, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(PARITY_ROOT / "workbench" / "src")
    env["DV_REQUIRE_AST"] = "1"
    code = (
        "import json; "
        "from divergence.algorithms import ast_engine; "
        "print(json.dumps(ast_engine.active_backends()))"
    )
    try:
        proc = subprocess.run(
            [str(python_exe), "-c", code],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except OSError as exc:
        return None, str(exc)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        return None, detail or f"exit {proc.returncode}"
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    if not lines:
        return None, "empty backend output"
    try:
        data = json.loads(lines[-1])
    except json.JSONDecodeError as exc:
        return None, f"invalid backend JSON: {exc}"
    if not isinstance(data, dict):
        return None, f"unexpected backend payload: {data!r}"
    return {str(k): str(v) for k, v in data.items()}, ""


def _all_ts_ready(backends: dict[str, str] | None) -> bool:
    if not backends:
        return False
    return all(backends.get(lang) == "tree-sitter" for lang in REQUIRED_BACKENDS)


def _iter_python_candidates(primary: str | Path, root: Path | None = None) -> list[Path]:
    base = PARITY_ROOT if root is None else root
    candidates: list[Path] = [Path(primary)]
    if os.environ.get("DV_NO_VENV_AUTO") != "1":
        local_venv = base / "workbench" / ".venv" / "bin" / "python"
        if local_venv not in candidates:
            candidates.append(local_venv)
        common_parent = _git_common_dir_parent(base)
        if common_parent is not None:
            shared_venv = common_parent / "workbench" / ".venv" / "bin" / "python"
            if shared_venv not in candidates:
                candidates.append(shared_venv)
    return candidates


def _resolve_python(explicit: str | None) -> tuple[Path, dict[str, str]]:
    if explicit:
        exe = Path(explicit)
        if not exe.exists():
            raise RuntimeError(f"--python executable not found: {exe}")
        backends, err = _probe_python_backends(exe)
        if not _all_ts_ready(backends):
            raise RuntimeError(
                f"DV_REQUIRE_AST=1 failed for {exe}: backends={backends!r} err={err!r}; "
                f"need 'tree-sitter' for all of {REQUIRED_BACKENDS}"
            )
        assert backends is not None
        return exe, backends

    primary = os.environ.get("PYTHON") or sys.executable
    candidates = _iter_python_candidates(primary)

    attempts: list[str] = []
    for exe in candidates:
        if not exe.exists():
            attempts.append(f"{exe}: missing")
            continue
        backends, err = _probe_python_backends(exe)
        if _all_ts_ready(backends):
            assert backends is not None
            return exe, backends
        attempts.append(f"{exe}: backends={backends!r}" + (f" ({err})" if err else ""))

    raise RuntimeError(
        "DV_REQUIRE_AST=1 failed: no Python interpreter has 'tree-sitter' for all of "
        f"{REQUIRED_BACKENDS}. Checked:\n  - " + "\n  - ".join(attempts)
    )


def _rust_debug_bin() -> Path:
    cargo_target = os.environ.get("CARGO_TARGET_DIR")
    target_dir = Path(cargo_target) if cargo_target else PARITY_ROOT / "rust" / "target"
    return target_dir / "debug" / ("dv.exe" if os.name == "nt" else "dv")


def _resolve_rust_bin(explicit: str | None) -> Path:
    if explicit:
        path = Path(explicit)
        if not path.is_file():
            raise RuntimeError(f"--bin executable not found: {path}")
        return path.resolve()

    proc = subprocess.run(
        ["cargo", "build", "--manifest-path", str(PARITY_ROOT / "rust" / "Cargo.toml"), "--locked", "--bin", "dv"],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"cargo build failed:\n{proc.stderr or proc.stdout}")
    debug_bin = _rust_debug_bin()
    if not debug_bin.is_file():
        raise RuntimeError(f"expected built binary not found: {debug_bin}")
    return debug_bin.resolve()


def _load_candidates(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise RuntimeError(f"missing candidates file: {path}")
    out: list[dict[str, Any]] = []
    for line_no, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        text = raw.strip()
        if not text:
            continue
        try:
            obj = json.loads(text)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"invalid JSON at {path}:{line_no}: {exc}") from exc
        if not isinstance(obj, dict):
            raise RuntimeError(f"expected JSON object at {path}:{line_no}")
        out.append(obj)
    return out


def _norm_omitted(cand: dict[str, Any]) -> Any:
    extra = cand.get("extra")
    extra_omitted = extra.get("omitted") if isinstance(extra, dict) else None
    val = cand.get("omitted")
    if val:
        return val
    if extra_omitted:
        return extra_omitted
    return []


def _norm_extra_signal(cand: dict[str, Any], key: str) -> Any:
    extra = cand.get("extra")
    val = extra.get(key) if isinstance(extra, dict) else None
    if key in BOOL_SIGNAL_KEYS:
        return False if val is None else val
    if key == "diff_numbers":
        return [] if val is None else val
    return val


def _compare_candidates(rust_cands: list[dict[str, Any]], py_cands: list[dict[str, Any]]) -> list[str]:
    diffs: list[str] = []
    if len(rust_cands) != len(py_cands):
        diffs.append(f"candidate count mismatch: rust={len(rust_cands)} vs python={len(py_cands)}")

    rust_keys = [c.get("key") for c in rust_cands]
    py_keys = [c.get("key") for c in py_cands]
    if rust_keys != py_keys:
        diffs.append(f"ordered keys mismatch: rust={rust_keys} vs python={py_keys}")

    rust_by_key = {c.get("key"): c for c in rust_cands}
    py_by_key = {c.get("key"): c for c in py_cands}
    shared_keys = [k for k in rust_keys if k in py_by_key]
    for key in shared_keys:
        rc = rust_by_key[key]
        pc = py_by_key[key]
        for field in ("members", "layers", "score", "evidence"):
            rv = rc.get(field)
            pv = pc.get(field)
            if rv != pv:
                diffs.append(f"key={key} field={field}: rust={rv!r} vs python={pv!r}")
        ro = _norm_omitted(rc)
        po = _norm_omitted(pc)
        if ro != po:
            diffs.append(f"key={key} field=omitted: rust={ro!r} vs python={po!r}")
        for skey in EXTRA_SIGNAL_KEYS:
            rv = _norm_extra_signal(rc, skey)
            pv = _norm_extra_signal(pc, skey)
            if rv != pv:
                diffs.append(f"key={key} extra.{skey}: rust={rv!r} vs python={pv!r}")
    return diffs


def _run_cell(
    rust_bin: Path,
    python_exe: Path,
    fixture_rel: str,
    layers: str,
    tmp_root: Path,
    required_true_signals: tuple[str, ...] = (),
) -> dict[str, Any]:
    fixture_src = PARITY_ROOT / fixture_rel
    if not fixture_src.is_dir():
        return {
            "fixture": fixture_rel,
            "layers": layers,
            "ok": False,
            "diffs": [f"fixture directory not found: {fixture_src}"],
        }
    index_src = fixture_src / "index.scip"
    if not index_src.is_file():
        return {
            "fixture": fixture_rel,
            "layers": layers,
            "ok": False,
            "diffs": [f"prebuilt index not found: {index_src}"],
        }

    slug = f"{fixture_rel.replace('/', '__')}__{layers.replace(',', '_')}"
    rust_out = tmp_root / f"rs__{slug}"
    py_repo = tmp_root / f"py__{slug}"
    shutil.copytree(fixture_src, py_repo)

    rust_cmd = [
        str(rust_bin),
        "scan",
        "--repo",
        str(fixture_src),
        "--index",
        str(index_src),
        "--layers",
        layers,
        "--out",
        str(rust_out),
        "--quiet",
    ]
    rust_proc = subprocess.run(rust_cmd, capture_output=True, text=True)
    if rust_proc.returncode != 0:
        return {
            "fixture": fixture_rel,
            "layers": layers,
            "ok": False,
            "diffs": [
                f"rust scan failed (rc={rust_proc.returncode}): "
                f"{(rust_proc.stderr or rust_proc.stdout).strip()}"
            ],
        }

    py_env = dict(os.environ)
    py_env["PYTHONPATH"] = str(PARITY_ROOT / "workbench" / "src")
    py_env["DV_REQUIRE_AST"] = "1"
    py_cmd = [
        str(python_exe),
        "-m",
        "divergence",
        "scan",
        "--repo",
        str(py_repo),
        "--index",
        str(py_repo / "index.scip"),
        "--layers",
        layers,
        "--quiet",
    ]
    py_proc = subprocess.run(py_cmd, env=py_env, capture_output=True, text=True)
    if py_proc.returncode != 0:
        return {
            "fixture": fixture_rel,
            "layers": layers,
            "ok": False,
            "diffs": [
                f"python scan failed (rc={py_proc.returncode}): "
                f"{(py_proc.stderr or py_proc.stdout).strip()}"
            ],
        }

    try:
        rust_cands = _load_candidates(rust_out / "30-candidates" / "candidates.jsonl")
        py_cands = _load_candidates(py_repo / ".divergence" / "work" / "30-candidates" / "candidates.jsonl")
    except RuntimeError as exc:
        return {"fixture": fixture_rel, "layers": layers, "ok": False, "diffs": [str(exc)]}

    diffs = _compare_candidates(rust_cands, py_cands)
    if required_true_signals:
        for engine, cands in (("rust", rust_cands), ("python", py_cands)):
            for sig in required_true_signals:
                if not any((c.get("extra") or {}).get(sig) is True for c in cands):
                    diffs.append(f"{engine}: missing positive extra.{sig}=true candidate")
    result: dict[str, Any] = {
        "fixture": fixture_rel,
        "layers": layers,
        "ok": not diffs,
        "rust_count": len(rust_cands),
        "python_count": len(py_cands),
        "diffs": diffs,
    }
    if required_true_signals and not diffs:
        result["signals"] = ",".join(f"{s}=true" for s in required_true_signals)
    return result


def _write_scip_via_workbench(python_exe: Path, out_path: Path, docs: list[dict[str, Any]]) -> None:
    wb_src = str(PARITY_ROOT / "workbench" / "src")
    code = (
        "import json, sys; from pathlib import Path; "
        "sys.path.insert(0, sys.argv[2]); "
        "from divergence.indexfile import encode_scip_index; "
        "Path(sys.argv[1]).write_bytes(encode_scip_index(json.loads(sys.stdin.read())))"
    )
    proc = subprocess.run(
        [str(python_exe), "-c", code, str(out_path), wb_src],
        input=json.dumps(docs),
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"encode_scip_index failed: {(proc.stderr or proc.stdout).strip()}")


def _run_v8_signal_cell(
    rust_bin: Path,
    python_exe: Path,
    tmp_root: Path,
) -> dict[str, Any]:
    """Synthetic binary .scip cell verifying positive direct_call=true & single_lit_only=true parity."""
    label = "synthetic/v8-signals"
    layers = "samename,fieldset"
    ws = tmp_root / "v8_signals_src"
    ws.mkdir(parents=True, exist_ok=True)
    files = {
        "src/model.py": (
            "class Order:\n"
            "    subtotal: int = 0\n"
            "    tax_rate: float = 0.0\n"
        ),
        "src/caller.py": (
            "def run_caller(order):\n"
            "    if order.subtotal > 10:\n"
            "        return run_callee(order) + order.tax_rate\n"
            "    return order.subtotal\n"
        ),
        "src/callee.py": (
            "def run_callee(order):\n"
            "    if order.subtotal > 10:\n"
            "        return order.subtotal * order.tax_rate\n"
            "    return 0\n"
        ),
        "src/lit_a.py": (
            "def promo_a(k):\n"
            "    if k == \"voucher_campaign_v8\":\n"
            "        return 11\n"
            "    return 0\n"
        ),
        "src/lit_b.py": (
            "def promo_b(k):\n"
            "    if k == \"voucher_campaign_v8\":\n"
            "        return 22\n"
            "    return 0\n"
        ),
    }
    for rel, content in files.items():
        dest = ws / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(content.encode())

    sym_caller = "scip-python python pkg 1 src/caller/run_caller()."
    sym_callee = "scip-python python pkg 1 src/callee/run_callee()."
    sym_sub = "scip-python python pkg 1 model/Order#subtotal."
    sym_tax = "scip-python python pkg 1 model/Order#tax_rate."
    sym_la = "scip-python python pkg 1 src/lit_a/promo_a()."
    sym_lb = "scip-python python pkg 1 src/lit_b/promo_b()."
    docs = [
        {
            "relative_path": "src/model.py",
            "language": "python",
            "occurrences": [
                {"range": [1, 4, 12], "symbol": sym_sub, "symbol_roles": 1},
                {"range": [2, 4, 12], "symbol": sym_tax, "symbol_roles": 1},
            ],
        },
        {
            "relative_path": "src/caller.py",
            "language": "python",
            "occurrences": [
                {"range": [0, 4, 14], "symbol": sym_caller, "symbol_roles": 1, "enclosing_range": [0, 0, 3, 25]},
                {"range": [1, 13, 21], "symbol": sym_sub},
                {"range": [2, 15, 25], "symbol": sym_callee},
                {"range": [2, 40, 48], "symbol": sym_tax},
                {"range": [3, 17, 25], "symbol": sym_sub},
            ],
        },
        {
            "relative_path": "src/callee.py",
            "language": "python",
            "occurrences": [
                {"range": [0, 4, 14], "symbol": sym_callee, "symbol_roles": 1, "enclosing_range": [0, 0, 3, 12]},
                {"range": [1, 13, 21], "symbol": sym_sub},
                {"range": [2, 21, 29], "symbol": sym_sub},
                {"range": [2, 38, 46], "symbol": sym_tax},
            ],
        },
        {
            "relative_path": "src/lit_a.py",
            "language": "python",
            "occurrences": [
                {"range": [0, 4, 11], "symbol": sym_la, "symbol_roles": 1, "enclosing_range": [0, 0, 3, 12]},
            ],
        },
        {
            "relative_path": "src/lit_b.py",
            "language": "python",
            "occurrences": [
                {"range": [0, 4, 11], "symbol": sym_lb, "symbol_roles": 1, "enclosing_range": [0, 0, 3, 12]},
            ],
        },
    ]
    _write_scip_via_workbench(python_exe, ws / "index.scip", docs)

    cell = _run_cell(
        rust_bin,
        python_exe,
        str(ws),
        layers,
        tmp_root,
        required_true_signals=("direct_call", "single_lit_only"),
    )
    cell["fixture"] = label
    return cell


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Rust vs Python L2 differential parity gate")
    parser.add_argument("--bin", dest="rust_bin", default=None, help="Path to Rust dv binary")
    parser.add_argument("--python", dest="python_exe", default=None, help="Path to Python executable")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON summary")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        python_exe, backends = _resolve_python(args.python_exe)
        rust_bin = _resolve_rust_bin(args.rust_bin)
    except RuntimeError as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    cells: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="dv-parity-") as tmp_dir:
        tmp_root = Path(tmp_dir)
        for fixture in FIXTURES:
            for layers in LAYER_PRESETS:
                cells.append(_run_cell(rust_bin, python_exe, fixture, layers, tmp_root))
        cells.append(_run_v8_signal_cell(rust_bin, python_exe, tmp_root))

    passed = sum(1 for c in cells if c["ok"])
    failed = len(cells) - passed
    summary = {
        "ok": failed == 0,
        "rust_bin": str(rust_bin),
        "python": str(python_exe),
        "python_backends": backends,
        "total_cells": len(cells),
        "passed": passed,
        "failed": failed,
        "cells": cells,
    }

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(f"Rust binary : {rust_bin}")
        print(f"Python      : {python_exe} (backends={backends})")
        print(f"Parity cells: {passed}/{len(cells)} passed, {failed} failed")
        for cell in cells:
            status = "PASS" if cell["ok"] else "FAIL"
            counts = ""
            if "rust_count" in cell:
                counts = f" [rust={cell['rust_count']}, py={cell['python_count']}]"
            if cell.get("signals"):
                counts += f" [{cell['signals']}]"
            print(f"  [{status}] {cell['fixture']} ({cell['layers']}){counts}")
            for diff in cell["diffs"]:
                print(f"      - {diff}")

    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
