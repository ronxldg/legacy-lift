"""Golden-master comparison: migrated Python vs. captured COBOL outputs."""

from __future__ import annotations

import importlib
import json
import shutil
from pathlib import Path

import pytest

from legacylift.hooks import GOLDEN_DIR, REPO_ROOT

CASES = sorted(GOLDEN_DIR.glob("*/case_*")) if GOLDEN_DIR.exists() else []


def _case_id(p: Path) -> str:
    return f"{p.parent.name}-{p.name}"


@pytest.mark.parametrize("case_dir", CASES, ids=[_case_id(c) for c in CASES])
def test_matches_cobol(case_dir: Path, tmp_path: Path) -> None:
    program = case_dir.parent.name
    try:
        mod = importlib.import_module(f"migrated.{program.lower()}")
    except ModuleNotFoundError:
        pytest.skip(f"{program} not migrated yet")

    work = tmp_path / "work"
    shutil.copytree(case_dir / "inputs", work)
    params = json.loads((case_dir / "params.json").read_text()) if (case_dir / "params.json").exists() else {}
    meta = json.loads((case_dir / "meta.json").read_text())

    dd_paths = {f.stem: f for f in work.iterdir()}
    rc = mod.main(dd_paths, params)
    assert rc == meta["returncode"], f"return code {rc} != COBOL {meta['returncode']}"

    # TODO (Ronald): compare record by record using copybook layouts; report field + record number
    for exp in (case_dir / "expected").iterdir():
        got = work / exp.name
        assert got.exists(), f"missing output {exp.name}"
        assert got.read_bytes() == exp.read_bytes(), f"{exp.name} differs"
