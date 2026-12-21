"""Compile and run CardDemo batch programs under GnuCOBOL; capture golden outputs.

Owner: Ronald. TODOs mark the work.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import typer

from legacylift.hooks import GOLDEN_DIR, REPO_ROOT

app = typer.Typer()

APP_DIR = REPO_ROOT / "third_party" / "carddemo" / "app"
BUILD_DIR = REPO_ROOT / "build"
STUBS_DIR = Path(__file__).parent / "stubs"


def find_source(program: str) -> Path:
    hits = list(APP_DIR.rglob(f"{program.upper()}.cbl")) + list(APP_DIR.rglob(f"{program.upper()}.CBL"))
    if not hits:
        raise FileNotFoundError(f"{program} not found under {APP_DIR}")
    return hits[0]


def copybook_dirs() -> list[Path]:
    return sorted({p.parent for p in APP_DIR.rglob("*.cpy")} | {p.parent for p in APP_DIR.rglob("*.CPY")})


@app.command()
def compile(program: str) -> None:
    """cobc -x the program with copybook include paths and any stubs."""
    BUILD_DIR.mkdir(exist_ok=True)
    src = find_source(program)
    cmd = ["cobc", "-x", "-std=ibm", "-o", str(BUILD_DIR / program.upper()), str(src)]
    for d in copybook_dirs():
        cmd += ["-I", str(d)]
    cmd += [str(p) for p in STUBS_DIR.glob("*.cbl")]  # TODO: only the stubs this program needs
    print(" ".join(cmd))
    subprocess.run(cmd, check=True)


@app.command()
def capture(program: str, case: str = "case_001") -> None:
    """Run the compiled program on case inputs and copy outputs to expected/."""
    case_dir = GOLDEN_DIR / program.upper() / case
    inputs, expected = case_dir / "inputs", case_dir / "expected"
    expected.mkdir(parents=True, exist_ok=True)
    work = BUILD_DIR / "run" / program.upper() / case
    if work.exists():
        shutil.rmtree(work)
    shutil.copytree(inputs, work)

    # GnuCOBOL maps ASSIGN names to files via env vars (DD_<name> or the name itself).
    env = os.environ.copy()
    for f in work.iterdir():
        env[f"DD_{f.stem}"] = str(f)
    # TODO: add DD_ entries for output files from graph.json (files with mode OUTPUT / I-O)

    params = json.loads((case_dir / "params.json").read_text()) if (case_dir / "params.json").exists() else {}
    proc = subprocess.run(
        [str(BUILD_DIR / program.upper()), *params.get("argv", [])],
        cwd=work, env=env, capture_output=True, text=True,
    )
    # TODO: copy only output DDs; for now copy everything that changed
    for f in work.iterdir():
        if not (inputs / f.name).exists() or f.read_bytes() != (inputs / f.name).read_bytes():
            shutil.copy2(f, expected / f.name)

    (case_dir / "meta.json").write_text(json.dumps({
        "program": program.upper(),
        "returncode": proc.returncode,
        "stdout": proc.stdout[-4000:],
        "stderr": proc.stderr[-4000:],
        "captured_at": datetime.now(timezone.utc).isoformat(),
    }, indent=2))
    print(f"{program} {case}: rc={proc.returncode}, outputs → {expected}")


if __name__ == "__main__":
    app()
