---
name: migrate-module
description: Migrate one batch COBOL program to idiomatic Python that passes its golden-master tests. Use only after write-characterization-tests has run for that program.
---

# Migrate a COBOL program to Python

## Inputs
- Program ID
- `artifacts/map/graph.json`
- `tests/golden/<PROGRAM>/`

## Steps
1. Read the program and its copybooks. Write `migrated/<program>_NOTES.md` with:
   - What the program does, in 3–5 sentences
   - Paragraph → Python function mapping
   - Every numeric field with its PIC clause and the Python type you'll use
2. Generate record dataclasses from the copybooks (`migrated/records/<copybook>.py`) using `legacylift.copybook`.
3. Write `migrated/<program>.py`:
   - One function per meaningful paragraph group, not one per paragraph
   - File I/O goes through `legacylift.files` (sequential / indexed readers and writers)
   - All arithmetic uses `legacylift.decimal_compat` (it matches COBOL `ROUNDED` and truncation behavior)
   - A `main(dd_paths: dict[str, Path], params: dict) -> int` entry point that returns the COBOL return code:
     - `dd_paths` has every DD the program SELECTs (inputs and outputs) → `<DD>.dat`; write outputs to those paths
     - `params["parm"]` is the JCL PARM text; `params["run_datetime"]` (`YYYY/MM/DD HH:MM:SS`, UTC, hundredths 00) is the clock `FUNCTION CURRENT-DATE` saw
     - Print exactly what the COBOL DISPLAYs: stdout is compared byte for byte with `expected/_SYSOUT.txt`
4. Run `pytest tests/test_golden.py -k <PROGRAM> -x`.
5. On failure, read the diff report, fix **one** cause, and re-run. Log each fix in `<program>_NOTES.md` under "Fixes".
6. Stop when every case passes, or after 8 fix cycles. In that case, write up the remaining mismatches.

## Rules
- Never change files under `tests/golden/` to make a test pass.
- `src/legacylift/` is read-only. If you think it has a bug, describe it in `<program>_NOTES.md`.
- Never use `float`.
- Prefer clear Python over line-by-line transliteration, as long as the tests pass.
