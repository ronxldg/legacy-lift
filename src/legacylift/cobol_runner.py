"""Compile and run CardDemo batch programs under GnuCOBOL; capture golden outputs.

    python -m legacylift.cobol_runner compile CBACT04C
    python -m legacylift.cobol_runner capture CBACT04C --case case_001

Golden case layout (ARCHITECTURE.md §4):

    tests/golden/<PROGRAM>/<case>/
      inputs/<DD>.dat        input files, named by DD (ASSIGN) name
      params.json            {"parm": "2022071800", "run_datetime": "2022/07/18 01:02:03"}
      expected/<DD>.dat      every OUTPUT / I-O / EXTEND file the COBOL wrote
      expected/_SYSOUT.txt   the program's DISPLAY output (stdout), byte for byte
      meta.json              return code, stderr, DDs and their modes, build info
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import typer

from legacylift.hooks import GOLDEN_DIR, REPO_ROOT

app = typer.Typer()

APP_DIR = REPO_ROOT / "third_party" / "carddemo" / "app"
BUILD_DIR = REPO_ROOT / "build"
STUBS_DIR = Path(__file__).parent / "stubs"

SYSOUT_NAME = "_SYSOUT.txt"
MAX_PARM = 100  # z/OS limit for EXEC PGM=...,PARM='...'
# Default clock for captures. The fractional part matters: with it, GnuCOBOL also pins the
# hundredths of a second (FUNCTION CURRENT-DATE positions 15-16), which it otherwise takes
# from the real clock. TZ=UTC pins the offset (positions 17-21).
DEFAULT_RUN_DATETIME = "2022/07/18 01:02:03"
COBC_FLAGS = ["-x", "-std=ibm", "-fstatic-call"]


# ---------------------------------------------------------------------------- source scanning


def find_source(program: str) -> Path:
    """The program's source file, with its real on-disk spelling (.cbl or .CBL)."""
    want = program.upper()
    hits = sorted(
        p for p in APP_DIR.rglob("*") if p.suffix.lower() == ".cbl" and p.stem.upper() == want
    )
    if not hits:
        raise FileNotFoundError(f"{program} not found under {APP_DIR}")
    return hits[0]


def code_text(src_text: str) -> str:
    """Program text of a fixed-format source: columns 8-72 of non-comment lines.

    Skips comment (*), page-eject (/) and debugging (D) lines, drops the sequence area
    (1-6) and identification area (73-80), and strips *> floating comments.
    """
    out = []
    for line in src_text.splitlines():
        if len(line) < 7:
            continue
        if line[6] in "*/dD":
            continue
        area = line[7:72]
        out.append(area.split("*>", 1)[0])
    return "\n".join(out)


_CALL_RE = re.compile(r"\bCALL\s+(?:'([A-Z0-9#@$-]+)'|\"([A-Z0-9#@$-]+)\")", re.IGNORECASE)
_USING_RE = re.compile(r"\bPROCEDURE\s+DIVISION\s+USING\b", re.IGNORECASE)
_SELECT_RE = re.compile(r"\bSELECT\s+(?:OPTIONAL\s+)?([A-Z0-9-]+)\s+ASSIGN\s+(?:TO\s+)?([A-Z0-9-]+)(.*?)\.",
                        re.IGNORECASE | re.DOTALL)
_ORG_RE = re.compile(r"\bORGANIZATION\s+(?:IS\s+)?(LINE\s+SEQUENTIAL|SEQUENTIAL|INDEXED|RELATIVE)",
                     re.IGNORECASE)
_OPEN_MODES = {"INPUT", "OUTPUT", "I-O", "EXTEND"}


def called_programs(src_text: str) -> set[str]:
    """Static CALL 'NAME' / CALL "NAME" targets in program text."""
    return {(a or b).upper() for a, b in _CALL_RE.findall(code_text(src_text))}


def needs_parm_driver(src_text: str) -> bool:
    return bool(_USING_RE.search(code_text(src_text)))


def file_dds(src_text: str) -> dict[str, dict]:
    """{DD name: {"select": file name, "org": ..., "modes": [OPEN modes used]}} for every SELECT."""
    code = code_text(src_text)
    dds: dict[str, dict] = {}
    by_select: dict[str, str] = {}
    for sel, dd, rest in _SELECT_RE.findall(code):
        org = _ORG_RE.search(rest)
        dds[dd.upper()] = {
            "select": sel.upper(),
            "org": " ".join(org.group(1).upper().split()) if org else "SEQUENTIAL",
            "modes": [],
        }
        by_select[sel.upper()] = dd.upper()
    # OPEN INPUT A B OUTPUT C ...: walk tokens after each OPEN until one isn't a mode or a file.
    tokens = re.findall(r"[A-Z0-9-]+", code.upper())
    for i, tok in enumerate(tokens):
        if tok != "OPEN":
            continue
        mode = None
        for t in tokens[i + 1:]:
            if t in _OPEN_MODES:
                mode = t
            elif t in by_select and mode:
                modes = dds[by_select[t]]["modes"]
                if mode not in modes:
                    modes.append(mode)
            else:
                break
    return dds


def output_dds(dds: dict[str, dict]) -> list[str]:
    return sorted(dd for dd, d in dds.items() if set(d["modes"]) & {"OUTPUT", "I-O", "EXTEND"})


# ---------------------------------------------------------------------------- compile


def copybook_dirs() -> list[Path]:
    """Include path: tab-normalised copybooks first, then core app/cpy and app/cpy-bms.

    The optional sub-apps (app-authorization-ims-db2-mq, ...) ship their own cpy/ folders;
    putting those on the path could let a same-named copybook shadow a core layout, so
    they're left out.
    """
    core = [d for d in (APP_DIR / "cpy", APP_DIR / "cpy-bms") if d.is_dir()]
    return [normalised_copybooks(core), *core]


def normalised_copybooks(dirs: list[Path]) -> Path:
    """Copies of copybooks that indent with TABs, each TAB replaced by one space.

    GnuCOBOL expands a TAB to the next multiple of 8 columns, which pushes some CardDemo
    PIC clauses (CUSTREC.cpy, CSLKPCDY.cpy) past column 72 in fixed format. The source
    stays read-only; the fixed copies live in build/cpy-normalised/ and win on the -I path.
    (-fformat=variable is not an option: CardDemo has text in columns 73-80.)
    """
    out = BUILD_DIR / "cpy-normalised"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for d in dirs:
        for cpy in d.iterdir():
            if cpy.suffix.lower() != ".cpy":
                continue
            raw = cpy.read_bytes()
            if b"\t" in raw:
                (out / cpy.name).write_bytes(raw.replace(b"\t", b" "))
    return out


# z/OS passes EXEC PGM=...,PARM='...' to the main program as a halfword length + the text.
# GnuCOBOL can't make an executable from a program with PROCEDURE DIVISION USING, so we
# compile the program as a subprogram and link this driver as the main entry point.
# The driver passes the command line as the PARM (capture enforces the 100-byte z/OS limit).
_DRIVER_TEMPLATE = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. LLMAIN.
      * Generated by legacylift.cobol_runner: JCL PARM driver for {program}.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  WS-CMDLINE              PIC X(100) VALUE SPACES.
       01  JCL-PARM.
           05  JCL-PARM-LENGTH     PIC S9(04) COMP.
           05  JCL-PARM-TEXT       PIC X(100).
       PROCEDURE DIVISION.
           ACCEPT WS-CMDLINE FROM COMMAND-LINE
           MOVE WS-CMDLINE TO JCL-PARM-TEXT
           IF WS-CMDLINE = SPACES
               MOVE 0 TO JCL-PARM-LENGTH
           ELSE
               COMPUTE JCL-PARM-LENGTH =
                   FUNCTION LENGTH(FUNCTION TRIM(WS-CMDLINE TRAILING))
           END-IF
           CALL '{program}' USING JCL-PARM
           STOP RUN.
"""


def resolve_calls(program: str, src_text: str) -> tuple[list[Path], list[Path]]:
    """Map every CALL target, following linked programs' own CALLs, to a stub (preferred) or
    another CardDemo program. Fails on unknown targets."""
    stubs: dict[str, Path] = {}
    programs: dict[str, Path] = {}
    missing: set[str] = set()
    todo = sorted(called_programs(src_text))
    seen = {program.upper()}
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        stub = STUBS_DIR / f"{name}.cbl"
        if stub.exists():
            stubs[name] = stub
            continue
        try:
            src = find_source(name)
        except FileNotFoundError:
            missing.add(name)
            continue
        programs[name] = src
        todo += sorted(called_programs(src.read_text(errors="replace")))
    if missing:
        raise typer.BadParameter(
            f"{program} calls {', '.join(sorted(missing))}, which is neither a CardDemo program nor a "
            f"stub in {STUBS_DIR}. Add a stub (see stubs/CEE3ABD.cbl); capture records it in meta.json."
        )
    return [stubs[k] for k in sorted(stubs)], [programs[k] for k in sorted(programs)]


def compile_command(program: str) -> tuple[list[str], dict]:
    """Build the cobc command line, plus a summary of how it was built (for meta.json)."""
    program = program.upper()
    src = find_source(program)
    text = src.read_text(errors="replace")
    stubs, called = resolve_calls(program, text)
    uses_driver = needs_parm_driver(text)

    sources: list[Path] = []
    if uses_driver:
        driver = BUILD_DIR / "drivers" / f"{program}_MAIN.cbl"
        driver.parent.mkdir(parents=True, exist_ok=True)
        driver.write_text(_DRIVER_TEMPLATE.format(program=program))
        sources.append(driver)  # with -x, cobc makes the first source the main program
    sources += [src, *called, *stubs]

    cmd = ["cobc", *COBC_FLAGS, "-o", str(BUILD_DIR / program), *map(str, sources)]
    for d in copybook_dirs():
        cmd += ["-I", str(d)]
    info = {
        "source": f"app/{src.relative_to(APP_DIR).as_posix()}",  # relative to the CardDemo checkout
        "parm_driver": uses_driver,
        "stubs": [p.stem for p in stubs],
        "linked_programs": [p.stem.upper() for p in called],
        "normalised_copybooks": sorted(p.name for p in (BUILD_DIR / "cpy-normalised").iterdir()),
        "cobc_flags": COBC_FLAGS,
        "cobc_version": subprocess.run(["cobc", "--version"], capture_output=True, text=True,
                                       check=False).stdout.splitlines()[:1],
        "dds": file_dds(text),
    }
    return cmd, info


@app.command()
def compile(program: str) -> None:
    """Compile one batch program (plus PARM driver and stubs it needs) into build/<PROGRAM>."""
    BUILD_DIR.mkdir(exist_ok=True)
    cmd, info = compile_command(program)
    print(" ".join(f'"{c}"' if " " in c else c for c in cmd))
    subprocess.run(cmd, check=True)
    (BUILD_DIR / f"{program.upper()}.build.json").write_text(json.dumps(info, indent=2))
    print(f"built {BUILD_DIR / program.upper()}")


# ---------------------------------------------------------------------------- capture


def load_params(case_dir: Path) -> dict:
    p = case_dir / "params.json"
    return json.loads(p.read_text()) if p.exists() else {}


def parm_of(params: dict) -> str:
    """The JCL PARM text. "parm" is preferred; "argv" (list) is accepted for older cases."""
    parm = params["parm"] if "parm" in params else " ".join(params.get("argv", []))
    if len(parm) > MAX_PARM:
        raise typer.BadParameter(f"PARM is {len(parm)} bytes; z/OS allows at most {MAX_PARM}.")
    return parm


def cob_current_date(run_datetime: str) -> str:
    """COB_CURRENT_DATE value with a fractional second, so hundredths are pinned too."""
    return run_datetime if "." in run_datetime else f"{run_datetime}.00"


def run_env(dds: dict[str, dict], work: Path, run_datetime: str) -> dict[str, str]:
    env = os.environ.copy()
    env["TZ"] = "UTC"
    env["COB_CURRENT_DATE"] = cob_current_date(run_datetime)
    for dd in dds:  # every file the program SELECTs, inputs and outputs alike
        env[f"DD_{dd}"] = str(work / f"{dd}.dat")
    return env


@app.command()
def capture(program: str, case: str = "case_001") -> None:
    """Run the compiled program on a case's inputs; write expected/ and meta.json."""
    program = program.upper()
    binary = BUILD_DIR / program
    build_info_path = BUILD_DIR / f"{program}.build.json"
    if not binary.exists() or not build_info_path.exists():
        raise typer.BadParameter(f"{binary} not built. Run: python -m legacylift.cobol_runner compile {program}")
    build_info = json.loads(build_info_path.read_text())
    dds: dict[str, dict] = build_info["dds"]

    case_dir = GOLDEN_DIR / program / case
    inputs, expected = case_dir / "inputs", case_dir / "expected"
    if not inputs.is_dir():
        raise typer.BadParameter(f"{inputs} does not exist")
    unknown = sorted(f.name for f in inputs.iterdir() if f.stem.upper() not in dds or f.suffix != ".dat")
    if unknown:
        raise typer.BadParameter(f"inputs must be named <DD>.dat for DDs {sorted(dds)}; got {unknown}")

    params = load_params(case_dir)
    parm = parm_of(params)
    run_datetime = params.get("run_datetime", DEFAULT_RUN_DATETIME)

    work = BUILD_DIR / "run" / program / case
    if work.exists():
        shutil.rmtree(work)
    shutil.copytree(inputs, work)
    if expected.exists():
        shutil.rmtree(expected)  # a re-capture must not keep outputs the program no longer writes
    expected.mkdir(parents=True)

    proc = subprocess.run(
        [str(binary), *([parm] if parm else [])],
        cwd=work, env=run_env(dds, work, run_datetime), capture_output=True, check=False,
    )

    outputs = output_dds(dds)
    written = []
    for dd in outputs:
        f = work / f"{dd}.dat"
        if f.exists():
            shutil.copy2(f, expected / f.name)
            written.append(dd)
    (expected / SYSOUT_NAME).write_bytes(proc.stdout)

    indexed = sorted(dd for dd, d in dds.items() if d["org"] == "INDEXED")
    (case_dir / "meta.json").write_text(json.dumps({
        "program": program,
        "returncode": proc.returncode,
        "parm": parm,
        "run_datetime": run_datetime,
        "dds": dds,
        "outputs_written": written,
        "stderr": proc.stderr.decode("utf-8", errors="backslashreplace"),
        "build": {k: v for k, v in build_info.items() if k != "dds"},
        "captured_at": datetime.now(UTC).isoformat(),
    }, indent=2))
    print(f"{program} {case}: rc={proc.returncode}, outputs {written} → {expected}")
    if indexed:
        print(f"note: {indexed} are INDEXED; inputs must be loaded as GnuCOBOL indexed files and "
              f"indexed outputs unloaded to flat records before they make stable goldens.")


if __name__ == "__main__":
    app()
