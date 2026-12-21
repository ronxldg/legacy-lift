# Architecture

_Skeleton: fill each section as you build. Write it for a customer's engineering lead who has to decide whether to trust this approach._

## 1. Problem

Shops with COBOL estates want to move off the mainframe without changing business behavior. The hard part isn't translating syntax. It's **proving the new code does exactly what the old code did**, including edge cases nobody documented.

## 2. Approach

Three stages, each packaged as an Agent Skill:

| Stage | Skill | Input | Output |
|---|---|---|---|
| Map | `map-codebase` | `third_party/carddemo/app/` | `artifacts/map/graph.json`, `graph.mmd` |
| Characterize | `write-characterization-tests` | One program + its input files | `tests/golden/<PROGRAM>/` |
| Migrate | `migrate-module` | Program + map + golden tests | `migrated/<program>.py` |

The orchestrator (`src/legacylift/agent.py`) runs one Agent SDK session per stage, so each stage starts with a clean context.

## 3. Key design decisions

_For each one, give the decision, the alternative you rejected, and why._

1. **Tests before translation, enforced by a hook rather than the prompt.** A prompt instruction can be ignored, but a `PreToolUse` hook that denies `Write`/`Edit` to `migrated/` can't be.
2. **Golden master instead of hand-written unit tests.** The COBOL is the spec. We run it and capture what it does, rather than guessing what it should do.
3. **Decimal handling lives in a shared helper, not in each prompt.** `COMP-3` and `ROUNDED` semantics go into `legacylift/decimal_compat.py`, which the migrated code imports.
4. **One program per session.** _Why: context size, cost, easier failure analysis._
5. **Model routing.** _Fill in after the evals, e.g. "Haiku for mapping was N% as accurate at a tenth of the cost."_

## 4. Golden test format (shared contract)

```
tests/golden/CBACT04C/
  case_001/
    inputs/            # ASCII-converted input files, named by DD name
      TCATBALF.dat
      XREFFILE.dat
      ...
    params.json        # PARM / run date / any JCL parameters
    expected/          # outputs captured from the COBOL run, named by DD name
      TRANSACT.dat
      ACCTFILE.dat
    meta.json          # cobol program, compile flags, record layouts used, capture timestamp
```

Comparison rules (`tests/test_golden.py`):
- Record-by-record, parsed with copybook layouts (not raw bytes)
- Numeric fields compared as `Decimal`
- A diff report names the field and record number for every mismatch

## 5. Eval design

Each run of `evals/run.py` records:

| Metric | Definition |
|---|---|
| `pass_rate` | Golden records matched / total |
| `turns` | Agent turns to finish |
| `cost_usd` | From the SDK's usage reporting |
| `wall_s` | End-to-end time |
| `hook_blocks` | How many times the hook denied a write |
| `human_fixes` | Lines changed by hand after the agent finished (aim for 0) |

Configs live in `evals/configs/*.yaml`. Each config runs 3 times; report the mean and the spread.

## 6. Results and failure analysis

_Copy the tables from evals/results. Then list each failure category, an example, and the fix._

## 7. What production would need

- CICS screen programs: separate the presentation layer (BMS maps → API + UI) from business logic, and characterize them with recorded 3270 sessions
- Real VSAM/DB2 data: run characterization against masked production extracts
- Human review gates: a PR per program, with the diff report attached
- Scale: run programs in parallel, ordered by the call graph from the map stage

## 8. Customer discovery questions this answers

_The same questions you'd ask on a discovery call:_
- How many programs and lines of code? How much is batch vs. online?
- Do you have representative input data? Can it be masked?
- What's the acceptance bar: byte-for-byte output, or business-equivalent?
- Who signs off on each migrated program?
