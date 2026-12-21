# legacy-lift: notes for Claude

- Source COBOL lives in `third_party/carddemo/app/` and is **read-only**. Never edit it.
- Migrated Python goes in `migrated/`. Writes there are blocked until `tests/golden/<PROGRAM>/` exists.
- Use `legacylift.decimal_compat` for every numeric field. Never use `float` for money.
- Run `pytest tests/test_golden.py -k <PROGRAM>` after every change to migrated code.
- Scope is batch programs only (CB*). Skip CICS online programs (CO*).
- Code style: Python 3.11, type hints, `ruff` clean.
