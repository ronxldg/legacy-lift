# Build plan: Dec 21 – Dec 28, 2026

Goal: apply to Anthropic Applied AI Associate with a finished v1 by **Dec 30** (deadline Jan 3).

## Definition of done (v1)

- [ ] CBACT04C migrated, characterization tests ≥ 95% pass (100% is the target)
- [ ] At least one more batch program attempted (CBTRN02C), with results reported honestly even if partial
- [ ] Eval harness runs 3+ configs and writes `evals/results/*.json` + a markdown table
- [ ] Hook demonstrably blocks a write (screenshot/log in README)
- [ ] README results tables filled, "What didn't work" has 3+ real entries
- [ ] ARCHITECTURE.md complete
- [ ] 3-minute demo video linked

## Owners

| Area | Owner |
|---|---|
| `setup_carddemo.sh`, GnuCOBOL build, data conversion (EBCDIC → ASCII) | Friend |
| `map-codebase` Skill + `artifacts/map/` | Friend |
| `migrate-module` Skill + orchestrator loop | Friend |
| `write-characterization-tests` Skill + `cobol_runner.py` golden capture | Ronald |
| Hooks (`hooks.py`) | Ronald |
| Eval harness, configs, results tables | Ronald |
| README, ARCHITECTURE.md, demo video | Ronald (friend reviews) |

**Shared contract (agree on day 1):** the golden-test format in `tests/golden/<PROGRAM>/` (see ARCHITECTURE.md → "Golden test format"). Both halves depend on it.

## Day by day

| Day | Date | Friend | Ronald |
|---|---|---|---|
| 1 | Sun Dec 21 | Clone CardDemo, install GnuCOBOL, get CBACT04C compiling | Repo setup, agree on golden format, stub agent.py + hooks.py |
| 2 | Mon Dec 22 | EBCDIC → ASCII converter using copybooks; run CBACT04C end to end | cobol_runner.py: run program, capture outputs to golden files |
| 3 | Tue Dec 23 | map-codebase Skill → JSON + Mermaid map | write-characterization-tests Skill; pytest comparator |
| 4 | Wed Dec 24 | migrate-module Skill + loop; first migration attempt | Wire PreToolUse hook; eval harness v0 |
| 5 | Thu Dec 25 | (light day) fix COMP-3 / rounding mismatches | (light day) log failures for "What didn't work" |
| 6 | Fri Dec 26 | Attempt CBTRN02C | Run all eval configs; fill tables |
| 7 | Sat Dec 27 | Code cleanup, review docs | ARCHITECTURE.md, README polish |
| 8 | Sun Dec 28 | Review video | Record demo, final push |

**Buffer:** Dec 29 – 30. Apply Dec 30.

## Risks

| Risk | Mitigation |
|---|---|
| CBACT04C won't compile under GnuCOBOL (dialect, Assembler calls) | Stub the Assembler date routines (e.g. COBDATFT) with a small COBOL/C shim; document it |
| EBCDIC + packed-decimal conversion eats days | Timebox to 1 day; if stuck, hand-build a small ASCII input set from the copybooks |
| Agent burns budget looping | Set `max_turns` and a per-run cost cap; log every run |
| Second program not done | Ship with one program done well. Depth beats breadth |

## Before going public

- [ ] Each of us checked our employer's outside-work / IP policy
- [ ] Built on personal machines and personal accounts only
- [ ] No API keys in history (`git log -p | grep -i sk-ant` comes back empty)
