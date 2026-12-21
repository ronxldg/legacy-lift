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

from legacylift.cobol_source import code_text
from legacylift.copybook import records_length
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
# -fsign=EBCDIC: CardDemo's data uses IBM overpunch signs ('{' 'A'-'I' positive, '}' 'J'-'R'
# negative). Without it GnuCOBOL silently misreads them (e.g. 1234A as 123.40, not 123.41).
COBC_FLAGS = ["-x", "-std=ibm", "-fsign=EBCDIC", "-fstatic-call"]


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


_FD_END_RE = re.compile(r"\b(?:FD|SD)\s+[A-Z0-9-]+|\b(?:WORKING-STORAGE|LOCAL-STORAGE|LINKAGE)\s+SECTION\b",
                        re.IGNORECASE)


def fd_block(code: str, select: str) -> str:
    """The FD entry for ``select`` (program text from code_text): 'FD name ...' up to the next FD."""
    m = re.search(rf"\bFD\s+{re.escape(select)}\b", code, re.IGNORECASE)
    if not m:
        raise ValueError(f"no FD for {select}")
    end = _FD_END_RE.search(code, m.end())
    return code[m.start():end.start() if end else len(code)]


def _fd_records(fd: str) -> tuple[str, int]:
    """(first 01-level record name, longest record length) of an FD entry."""
    body = fd.split(".", 1)[1] if "." in fd else ""
    name = re.search(r"\b01\s+([A-Z0-9-]+)", body, re.IGNORECASE)
    return (name.group(1).upper() if name else ""), records_length(body, fixed_format=False)


def file_dds(src_text: str) -> dict[str, dict]:
    """{DD: {"select", "org", "modes" (OPEN modes used), "record", "record_length"}} for every SELECT."""
    code = code_text(src_text)
    dds: dict[str, dict] = {}
    by_select: dict[str, str] = {}
    for sel, dd, rest in _SELECT_RE.findall(code):
        org = _ORG_RE.search(rest)
        record, length = _fd_records(fd_block(code, sel))
        dds[dd.upper()] = {
            "select": sel.upper(),
            "org": " ".join(org.group(1).upper().split()) if org else "SEQUENTIAL",
            "modes": [],
            "record": record,
            "record_length": length,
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


# ---------------------------------------------------------------------------- indexed files
#
# Golden cases keep every file as flat fixed-length records (<DD>.dat), so they're readable,
# diffable and easy for the migrated Python to use. INDEXED (VSAM KSDS) files are loaded into
# GnuCOBOL indexed files before the run and unloaded back to flat records, in primary-key order,
# afterwards. The loader for each DD reuses the program's own SELECT and FD text, so keys,
# alternate keys and record layout are exactly what the program declares.

_LOADER_TEMPLATE = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. LLLOAD.
      * Generated by legacylift.cobol_runner: load/unload {dd} for {program}.
      * Usage: <binary> LOAD | UNLOAD   (DD_FLATFILE = flat file, DD_{dd} = indexed file)
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT LL-FLAT-FILE ASSIGN TO FLATFILE
               ORGANIZATION IS SEQUENTIAL
               FILE STATUS IS LL-FLAT-STATUS.
{select}
       DATA DIVISION.
       FILE SECTION.
       FD  LL-FLAT-FILE.
       01  LL-FLAT-REC             PIC X({length}).
{fd}
       WORKING-STORAGE SECTION.
       01  LL-MODE                 PIC X(10).
       01  LL-FLAT-STATUS          PIC XX.
       01  LL-IDX-STATUS           PIC XX.
       01  LL-EOF                  PIC X VALUE 'N'.
       01  LL-COUNT                PIC 9(9) VALUE 0.
       PROCEDURE DIVISION.
           ACCEPT LL-MODE FROM COMMAND-LINE
           EVALUATE LL-MODE
             WHEN 'LOAD'
               OPEN INPUT LL-FLAT-FILE
               OPEN OUTPUT {select_name}
               PERFORM LL-CHECK-OPEN
               PERFORM UNTIL LL-EOF = 'Y'
                 READ LL-FLAT-FILE
                   AT END MOVE 'Y' TO LL-EOF
                   NOT AT END
                     MOVE LL-FLAT-REC TO {record}
                     WRITE {record}
                     IF LL-IDX-STATUS NOT = '00'
                       DISPLAY 'LOAD {dd}: WRITE STATUS '
                               LL-IDX-STATUS
                               ' AT RECORD ' LL-COUNT
                               UPON SYSERR
                       MOVE 12 TO RETURN-CODE
                       STOP RUN
                     END-IF
                     ADD 1 TO LL-COUNT
                 END-READ
               END-PERFORM
             WHEN 'UNLOAD'
               OPEN INPUT {select_name}
               OPEN OUTPUT LL-FLAT-FILE
               PERFORM LL-CHECK-OPEN
               PERFORM UNTIL LL-EOF = 'Y'
                 READ {select_name} NEXT RECORD
                   AT END MOVE 'Y' TO LL-EOF
                   NOT AT END
                     MOVE {record} TO LL-FLAT-REC
                     WRITE LL-FLAT-REC
                     ADD 1 TO LL-COUNT
                 END-READ
               END-PERFORM
             WHEN OTHER
               DISPLAY 'USAGE: LOAD | UNLOAD' UPON SYSERR
               MOVE 8 TO RETURN-CODE
               STOP RUN
           END-EVALUATE
           CLOSE LL-FLAT-FILE
           CLOSE {select_name}
           DISPLAY LL-MODE ' {dd}: ' LL-COUNT ' RECORDS'
           STOP RUN.
       LL-CHECK-OPEN.
           IF LL-FLAT-STATUS NOT = '00' OR LL-IDX-STATUS NOT = '00'
               DISPLAY 'OPEN {dd}: FLAT ' LL-FLAT-STATUS ' INDEXED '
                       LL-IDX-STATUS UPON SYSERR
               MOVE 12 TO RETURN-CODE
               STOP RUN
           END-IF.
"""


def _fixed(text: str, width: int = 61) -> str:
    """Re-flow program text into fixed-format lines within column 72.

    FD/SD and 01-level entries start in area A (column 8), everything else in area B (12).
    """
    out = []
    for line in text.splitlines():
        words, cur = line.split(), ""
        if not words:
            continue
        indent = 7 if words[0].upper() in ("FD", "SD", "01") else 11
        for w in words:
            if cur and len(cur) + 1 + len(w) > width:
                out.append(" " * indent + cur)
                cur, indent = w, 11
            else:
                cur = f"{cur} {w}" if cur else w
        if cur:
            out.append(" " * indent + cur)
    return "\n".join(out)


def _check_fixed(src: str, name: str) -> str:
    for i, line in enumerate(src.splitlines(), 1):
        if len(line) > 72 and not (len(line) > 6 and line[6] == "*"):
            raise ValueError(f"generated {name} line {i} passes column 72: {line!r}")
    return src


def loader_source(program: str, src_text: str, dd: str, info: dict) -> str:
    code = code_text(src_text)
    for sel, assign, rest in _SELECT_RE.findall(code):
        if assign.upper() == dd:
            break
    else:
        raise ValueError(f"{program} has no SELECT for {dd}")
    rest = re.sub(r"\bACCESS\s+(?:MODE\s+)?(?:IS\s+)?[A-Z]+", "ACCESS MODE IS DYNAMIC", rest,
                  flags=re.IGNORECASE)
    rest = re.sub(r"\bFILE\s+STATUS\s+(?:IS\s+)?[A-Z0-9-]+", "", rest, flags=re.IGNORECASE)
    select = f"SELECT {sel} ASSIGN TO {assign}\n{rest}\nFILE STATUS IS LL-IDX-STATUS."
    return _check_fixed(_LOADER_TEMPLATE.format(
        dd=dd, program=program, select=_fixed(select), select_name=sel.upper(),
        fd=_fixed(fd_block(code, sel)), record=info["record"], length=info["record_length"],
    ), f"loader for {dd}")


def build_loaders(program: str, src_text: str, dds: dict[str, dict]) -> dict[str, str]:
    """Compile a load/unload program for each INDEXED DD. Returns {DD: binary path}."""
    out = {}
    for dd, info in dds.items():
        if info["org"] != "INDEXED":
            continue
        src = BUILD_DIR / "loaders" / f"{program}_{dd}_LOAD.cbl"
        src.parent.mkdir(parents=True, exist_ok=True)
        src.write_text(loader_source(program, src_text, dd, info))
        binary = src.with_suffix("")
        subprocess.run(["cobc", *COBC_FLAGS, "-o", str(binary), str(src)], check=True)
        out[dd] = str(binary)
    return out


def run_loader(binary: str, mode: str, flat: Path, indexed: Path, dd: str) -> None:
    env = {**os.environ, "DD_FLATFILE": str(flat), f"DD_{dd}": str(indexed)}
    proc = subprocess.run([binary, mode], env=env, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"{mode} {dd} failed (rc={proc.returncode}): {proc.stderr.strip()}")


# ---------------------------------------------------------------------------- compile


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
    """Compile one batch program (plus PARM driver, stubs and indexed-file loaders)."""
    program = program.upper()
    BUILD_DIR.mkdir(exist_ok=True)
    cmd, info = compile_command(program)
    print(" ".join(f'"{c}"' if " " in c else c for c in cmd))
    subprocess.run(cmd, check=True)
    info["loaders"] = build_loaders(program, find_source(program).read_text(errors="replace"), info["dds"])
    (BUILD_DIR / f"{program}.build.json").write_text(json.dumps(info, indent=2))
    print(f"built {BUILD_DIR / program}" + (f" + loaders for {sorted(info['loaders'])}" if info["loaders"] else ""))


# ---------------------------------------------------------------------------- golden cases


def load_build_info(program: str) -> dict:
    p = BUILD_DIR / f"{program.upper()}.build.json"
    if not (BUILD_DIR / program.upper()).exists() or not p.exists():
        raise typer.BadParameter(f"{program} not built. Run: python -m legacylift.cobol_runner compile {program}")
    return json.loads(p.read_text())


@app.command("import-text")
def import_text(program: str, case: str, mapping: list[str]) -> None:
    """Write case inputs from text files, one record per line: DD=path [DD=path ...].

    Lines (LF or CRLF) are padded with spaces to the DD's record length, as on z/OS, where
    trailing FILLER spaces were trimmed from the exported text. Longer lines are an error.
    """
    program = program.upper()
    dds = load_build_info(program)["dds"]
    inputs = GOLDEN_DIR / program / case / "inputs"
    inputs.mkdir(parents=True, exist_ok=True)
    for item in mapping:
        dd, _, path = item.partition("=")
        dd = dd.upper()
        if dd not in dds or not path:
            raise typer.BadParameter(f"expected DD=path with DD in {sorted(dds)}; got {item!r}")
        n = dds[dd]["record_length"]
        lines = Path(path).read_bytes().split(b"\n")
        records = []
        for i, line in enumerate(lines, 1):
            line = line.removesuffix(b"\r")
            if not line and i == len(lines):
                continue  # trailing newline
            if len(line) > n:
                raise typer.BadParameter(f"{path}:{i} is {len(line)} bytes; {dd} records are {n}")
            records.append(line.ljust(n, b" "))
        (inputs / f"{dd}.dat").write_bytes(b"".join(records))
        print(f"{dd}: {len(records)} records of {n} bytes from {path}")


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


def _runtime_path(dd: str, info: dict, work: Path) -> Path:
    """Where the COBOL program sees a DD: indexed files live next to their flat form."""
    return work / (f"{dd}.idx" if info["org"] == "INDEXED" else f"{dd}.dat")


def run_env(dds: dict[str, dict], work: Path, run_datetime: str) -> dict[str, str]:
    env = os.environ.copy()
    env["TZ"] = "UTC"
    env["COB_CURRENT_DATE"] = cob_current_date(run_datetime)
    for dd, info in dds.items():  # every file the program SELECTs, inputs and outputs alike
        env[f"DD_{dd}"] = str(_runtime_path(dd, info, work))
    return env


@app.command()
def capture(program: str, case: str = "case_001") -> None:
    """Run the compiled program on a case's inputs; write expected/ and meta.json."""
    program = program.upper()
    binary = BUILD_DIR / program
    build_info = load_build_info(program)
    dds: dict[str, dict] = build_info["dds"]
    loaders: dict[str, str] = build_info.get("loaders", {})

    case_dir = GOLDEN_DIR / program / case
    inputs, expected = case_dir / "inputs", case_dir / "expected"
    if not inputs.is_dir():
        raise typer.BadParameter(f"{inputs} does not exist")
    unknown = sorted(f.name for f in inputs.iterdir() if f.stem.upper() not in dds or f.suffix != ".dat")
    if unknown:
        raise typer.BadParameter(f"inputs must be named <DD>.dat for DDs {sorted(dds)}; got {unknown}")
    for f in inputs.iterdir():
        n = dds[f.stem.upper()]["record_length"]
        if n and f.stat().st_size % n:
            raise typer.BadParameter(f"{f.name} is {f.stat().st_size} bytes, not a multiple of {n}-byte records")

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

    for dd, info in dds.items():
        flat = work / f"{dd}.dat"
        if info["org"] == "INDEXED" and flat.exists():
            run_loader(loaders[dd], "LOAD", flat, _runtime_path(dd, info, work), dd)

    proc = subprocess.run(
        [str(binary), *([parm] if parm else [])],
        cwd=work, env=run_env(dds, work, run_datetime), capture_output=True, check=False,
    )

    written = []
    for dd in output_dds(dds):
        info, flat = dds[dd], expected / f"{dd}.dat"
        runtime = _runtime_path(dd, info, work)
        if not runtime.exists():
            continue
        if info["org"] == "INDEXED":
            run_loader(loaders[dd], "UNLOAD", flat, runtime, dd)  # flat records in key order
        else:
            shutil.copy2(runtime, flat)
        written.append(dd)
    (expected / SYSOUT_NAME).write_bytes(proc.stdout)

    (case_dir / "meta.json").write_text(json.dumps({
        "program": program,
        "returncode": proc.returncode,
        "parm": parm,
        "run_datetime": run_datetime,
        "dds": dds,
        "outputs_written": written,
        "stderr": proc.stderr.decode("utf-8", errors="backslashreplace"),
        "build": {k: v for k, v in build_info.items() if k not in ("dds", "loaders")},
        "captured_at": datetime.now(UTC).isoformat(),
    }, indent=2))
    print(f"{program} {case}: rc={proc.returncode}, outputs {written} → {expected}")


if __name__ == "__main__":
    app()
