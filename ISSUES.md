# Starter issues (paste into GitHub Issues, then delete this file)

## Friend
1. **Setup: CardDemo + GnuCOBOL compile of CBACT04C.** Done when `python -m legacylift.cobol_runner compile CBACT04C` produces a binary. Stub any Assembler routines in `src/legacylift/stubs/`.
2. **EBCDIC → ASCII converter using copybooks.** Done when the CardDemo sample files for CBACT04C convert and the program runs on them without file-status errors.
3. **map-codebase skill output.** `artifacts/map/graph.json` + `graph.mmd` + `SUMMARY.md` for all of `app/`.
4. **migrate-module loop for CBACT04C.** Agent produces `migrated/cbact04c.py`; record turns/cost.
5. **Stretch: CBTRN02C.**

## Ronald
6. **Golden capture.** `cobol_runner capture` writes `expected/` + `meta.json` for case_001.
7. **Edge-case inputs.** 5–10 cases for CBACT04C, plus a COVERAGE.md.
8. **Record-level diff in test_golden.py.** Mismatch report names the field and record number.
9. **Hook proof.** Run once with no golden tests → capture the deny in `hook_blocks.jsonl` + a README screenshot.
10. **Eval runs.** 3 configs × 3 repeats; fill the README tables.
11. **Docs + demo video.**

## Labels
`friend` `ronald` `infra` `agent` `evals` `docs` `blocked`
