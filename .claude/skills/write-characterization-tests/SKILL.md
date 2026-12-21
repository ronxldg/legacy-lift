---
name: write-characterization-tests
description: Capture the exact current behavior of a batch COBOL program as golden-master test cases by compiling and running it under GnuCOBOL. Use before migrating a program.
---

# Write characterization tests

## Inputs
- Program ID (e.g. `CBACT04C`)
- `artifacts/map/graph.json`

## Steps
1. Look up the program's files and copybooks in `graph.json`.
2. Compile: `python -m legacylift.cobol_runner compile <PROGRAM>`. It finds copybooks, links the stubs and called programs the source needs, and adds a JCL PARM driver when the program has `PROCEDURE DIVISION USING`. `build/<PROGRAM>.build.json` lists the program's DDs and their OPEN modes. If it fails:
   - "calls X, which is neither a CardDemo program nor a stub" → write `src/legacylift/stubs/X.cbl` (see `CEE3ABD.cbl`); capture records the stubs used in `meta.json` automatically
   - Any other compile error → report it; don't edit the COBOL source (it's read-only)
3. Build input cases in `tests/golden/<PROGRAM>/case_NNN/`:
   - `inputs/<DD>.dat`: one file per input DD, named exactly by the DD (ASSIGN) name, e.g. `TCATBALF.dat`
     - Every file is flat fixed-length records with no newlines, INDEXED ones included: capture loads them into GnuCOBOL indexed files before the run and unloads indexed outputs back to flat records in key order. Indexed inputs must be in key order with no duplicate keys.
     - From text data (one record per line, like `app/data/ASCII/*.txt`): `python -m legacylift.cobol_runner import-text <PROGRAM> case_NNN DD=path ...` pads each line to the record length.
     - Signed numbers use IBM overpunch (`{`/`A`-`I` positive, `}`/`J`-`R` negative); build them with `legacylift.copybook.set_field`, never by hand.
   - `params.json`: `{"parm": "<JCL PARM text>", "run_datetime": "YYYY/MM/DD HH:MM:SS"}`. Take the PARM from the program's JCL (`EXEC PGM=...,PARM='...'`); the run is clock-pinned to `run_datetime` (UTC)
   - `case_001`: the CardDemo sample data (`third_party/carddemo/app/data/ASCII/`)
   - `case_002`+: edge cases derived from the copybook layouts: zero balances, negative amounts, max field widths, empty files, boundary dates, a missing key on lookup
   - Aim for 5–10 cases. Every branch in the PROCEDURE DIVISION should be hit by at least one.
4. Run: `python -m legacylift.cobol_runner capture <PROGRAM> --case case_NNN`. This writes `expected/<DD>.dat` for every OUTPUT / I-O / EXTEND file, `expected/_SYSOUT.txt` (DISPLAY output), and `meta.json`. Re-run it once and check `expected/` is byte-identical, then decode the outputs with `legacylift.copybook.parse_record`: a case whose outputs are all zeros or unchanged tests little. Record surprising source behavior in `FINDINGS.md`.
5. Write `tests/golden/<PROGRAM>/COVERAGE.md`: which paragraphs and branches each case exercises, and which ones aren't covered yet.

## Rules
- Never edit the expected outputs by hand. They come only from running the COBOL.
- If the COBOL crashes on an input, keep the case and record the crash (return code + message) as its expected behavior.
