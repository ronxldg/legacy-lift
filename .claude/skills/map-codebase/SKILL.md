---
name: map-codebase
description: Build a dependency map of a COBOL codebase (programs, copybooks, files, JCL steps, CALL graph). Use before characterizing or migrating any program.
---

# Map a COBOL codebase

## Inputs
- Root directory of COBOL sources (default `third_party/carddemo/app/`)

## Steps
1. List every source file by type: `.cbl` (programs), `.cpy` (copybooks), `.jcl` (jobs), `.bms` (screens).
2. For each program, extract:
   - `PROGRAM-ID`
   - `COPY` statements → copybooks used
   - `SELECT ... ASSIGN TO` → logical file / DD names, with `ORGANIZATION` and `ACCESS`
   - `CALL` targets (static and dynamic)
   - `EXEC CICS` presence → mark as `online`, otherwise `batch`
   - Names can be bare, single-quoted or double-quoted: `COPY X`, `COPY 'X'`, `CALL 'X'`, `CALL "X"`
   - One `OPEN` can list several files and modes (`OPEN INPUT A B OUTPUT C`); record the mode of each file, as a list if it is opened in more than one
   - Use only columns 8-72 of non-comment lines
3. For each JCL member, map `EXEC PGM=` steps to their `DD` statements and dataset names.
4. Join them: program → DD name → dataset → copybook (record layout).
5. Write:
   - `artifacts/map/graph.json` (schema below)
   - `artifacts/map/graph.mmd` (Mermaid flowchart of batch programs and their files)
   - `artifacts/map/SUMMARY.md` (counts, batch vs. online, the 3 simplest batch programs to migrate first, with reasons)
6. Run `python scripts/check_map.py`. It compares the graph with facts parsed from the source. Write your own parser: don't import `file_dds`, `called_programs` or anything else `check_map.py` uses, or the check only compares it with itself. Fix your parser, not the JSON, until it reports 0 problems. Report any you can't resolve in SUMMARY.md.

## graph.json schema
```json
{
  "programs": [{"id": "CBACT04C", "kind": "batch", "loc": 0, "copybooks": [], "files": [{"dd": "TCATBALF", "org": "INDEXED", "access": "SEQUENTIAL", "mode": "INPUT"}], "calls": []}],
  "jobs": [{"id": "INTCALC", "steps": [{"pgm": "CBACT04C", "dds": {"TCATBALF": "AWS.M2.CARDDEMO.TCATBALF.VSAM.KSDS"}}]}],
  "copybooks": [{"id": "CVTRA01Y", "record_length": 50}]
}
```

## Rules
- Use regex/grep parsing. Don't guess: if a field can't be resolved, set it to `null` and list it in SUMMARY.md.
- Don't modify any source file.
