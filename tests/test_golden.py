"""Golden-master comparison: migrated Python vs. captured COBOL behaviour.

Contract for migrated/<program>.py:

    def main(dd_paths: dict[str, Path], params: dict) -> int

* dd_paths has an entry for every DD the program SELECTs (inputs and outputs), each pointing
  at <work>/<DD>.dat; inputs are already there, outputs must be written there.
* params is the case's params.json plus "parm" (JCL PARM text) and "run_datetime"
  ("YYYY/MM/DD HH:MM:SS": the clock the COBOL saw; hundredths of a second are 00, timezone UTC).
* The return value must equal the COBOL return code; stdout must equal the COBOL DISPLAY output.

The test runs main() with the working directory set to <work>.
"""

from __future__ import annotations

import importlib
import json
import shutil
import sys
from pathlib import Path

import pytest

from legacylift.cobol_runner import SYSOUT_NAME
from legacylift.hooks import GOLDEN_DIR

CASES = sorted(GOLDEN_DIR.glob("*/case_*")) if GOLDEN_DIR.exists() else []


def _case_id(p: Path) -> str:
    return f"{p.parent.name}-{p.name}"


def _first_diff(a: bytes, b: bytes) -> str:
    """Where two outputs first differ. TODO (record-level diff): name the record and field."""
    n = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return (f"first difference at byte {n} (got {len(a)} bytes, expected {len(b)}): "
            f"got {a[max(0, n - 10):n + 20]!r}, expected {b[max(0, n - 10):n + 20]!r}")


def _import_migrated(program: str):
    name = f"migrated.{program.lower()}"
    sys.modules.pop(name, None)
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as e:
        if e.name in (name, "migrated"):
            pytest.skip(f"{program} not migrated yet")
        raise  # the module exists but imports something missing: that's a failure, not a skip


@pytest.mark.parametrize("case_dir", CASES, ids=[_case_id(c) for c in CASES])
def test_matches_cobol(case_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                       capfdbinary: pytest.CaptureFixture[bytes]) -> None:
    program = case_dir.parent.name
    mod = _import_migrated(program)

    meta = json.loads((case_dir / "meta.json").read_text())
    params = json.loads((case_dir / "params.json").read_text()) if (case_dir / "params.json").exists() else {}
    params = {**params, "parm": meta.get("parm", ""), "run_datetime": meta.get("run_datetime")}

    inputs, expected = case_dir / "inputs", case_dir / "expected"
    work = tmp_path / "work"
    shutil.copytree(inputs, work)
    dd_paths = {dd: work / f"{dd}.dat" for dd in meta["dds"]}

    monkeypatch.chdir(work)
    capfdbinary.readouterr()
    rc = mod.main(dd_paths, params)
    sys.stdout.flush()
    stdout = capfdbinary.readouterr().out

    problems = []
    if rc != meta["returncode"]:
        problems.append(f"return code {rc!r} != COBOL {meta['returncode']}")

    want_stdout = (expected / SYSOUT_NAME).read_bytes() if (expected / SYSOUT_NAME).exists() else b""
    if stdout != want_stdout:
        problems.append(f"stdout differs: {_first_diff(stdout, want_stdout)}")

    for exp in sorted(expected.glob("*.dat")):
        got = work / exp.name
        if not got.exists():
            problems.append(f"missing output {exp.name}")
        elif got.read_bytes() != exp.read_bytes():
            problems.append(f"{exp.name}: {_first_diff(got.read_bytes(), exp.read_bytes())}")

    # Inputs the COBOL didn't write must come out untouched.
    for inp in sorted(inputs.iterdir()):
        if not (expected / inp.name).exists() and (work / inp.name).read_bytes() != inp.read_bytes():
            problems.append(f"input {inp.name} was modified, but the COBOL leaves it unchanged")

    assert not problems, "\n".join(problems)
