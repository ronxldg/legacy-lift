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
2. Compile: `python -m legacylift.cobol_runner compile <PROGRAM>`. If it fails:
   - Missing copybook → add the include path (`-I`)
   - Assembler call (e.g. date routines) → use the stub in `src/legacylift/stubs/` and note it in `meta.json`
3. Build input cases in `tests/golden/<PROGRAM>/case_NNN/inputs/`:
   - `case_001`: the CardDemo sample data, converted to ASCII
   - `case_002`+: edge cases derived from the copybook layouts: zero balances, negative amounts, max field widths, empty files, boundary dates, a missing key on lookup
   - Aim for 5–10 cases. Every branch in the PROCEDURE DIVISION should be hit by at least one.
4. Run: `python -m legacylift.cobol_runner capture <PROGRAM> --case case_NNN`. This writes `expected/` and `meta.json`.
5. Write `tests/golden/<PROGRAM>/COVERAGE.md`: which paragraphs and branches each case exercises, and which ones aren't covered yet.

## Rules
- Never edit the expected outputs by hand. They come only from running the COBOL.
- If the COBOL crashes on an input, keep the case and record the crash (return code + message) as its expected behavior.
