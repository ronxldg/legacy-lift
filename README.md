# legacy-lift

**An agent that migrates mainframe COBOL to Python and proves each step with tests.**

Built on the [Claude Agent SDK](https://code.claude.com/docs/en/agent-sdk/overview) and run against [AWS CardDemo](https://github.com/aws-samples/aws-mainframe-modernization-carddemo), a public sample credit-card system written in COBOL.

> Status: 🚧 in progress (Dec 2026). The tables below are placeholders until the evals run.

---

## Why

Banks, insurers and government agencies still run core logic on COBOL. Rewriting it by hand is slow and risky, and a plain "translate this file" prompt to an LLM gives you code nobody can trust.

legacy-lift handles migration the way a careful engineer would:

1. **Map** the codebase: programs, copybooks, files, JCL job steps, who calls whom.
2. **Pin down current behavior** with characterization (golden-master) tests. The original COBOL runs under GnuCOBOL on real input data, and every output record is captured.
3. **Migrate** one program at a time to Python, re-running those tests after each change.

The agent **can't write migrated code until characterization tests exist** for that program, so it can't skip step 2. Two layers enforce it: a `PreToolUse` hook on the file tools (with a reason the agent can act on), and an OS-level sandbox that makes the same paths read-only to Bash. The same layers keep the COBOL source and the captured goldens read-only.

## Results

| Program | What it does | COBOL LOC | Test records | Pass rate | Agent turns | Cost | Model |
|---|---|---|---|---|---|---|---|
| CBACT04C | Interest calculation | – | – | –% | – | $– | – |
| CBTRN02C | Daily transaction posting | – | – | –% | – | $– | – |
| CBTRN03C | Transaction report | – | – | –% | – | $– | – |

**Model comparison** (same program, same tests):

| Config | Pass rate | Turns | Cost / program | Wall time |
|---|---|---|---|---|
| Sonnet, no Skills | | | | |
| Sonnet + Skills + hook | | | | |
| Opus + Skills + hook | | | | |
| Sonnet mapping → Sonnet migration (control) | | | | |
| Haiku mapping → Sonnet migration | | | | |

## Demo

▶️ _3-minute walkthrough: link here_

## How it works

```
                 ┌──────────────────────────────────────────┐
                 │        Orchestrator (Agent SDK)          │
                 └──────────────────────────────────────────┘
                     │              │                │
              ┌──────▼─────┐  ┌─────▼──────┐  ┌──────▼──────┐
  Skills  →   │ map-       │  │ write-     │  │ migrate-    │
              │ codebase   │  │ char-tests │  │ module      │
              └──────┬─────┘  └─────┬──────┘  └──────┬──────┘
                     │              │                │
              artifacts/map/  tests/golden/    migrated/<program>.py
                                    ▲                │
                                    │   PreToolUse hook: no tests → deny write
                                    └────────────────┘
                                 pytest compares Python output to the COBOL output
```

Full write-up: [ARCHITECTURE.md](ARCHITECTURE.md)

## Quickstart

```bash
# 1. Prerequisites: Python 3.11+, GnuCOBOL 3.x, an Anthropic API key
brew install gnucobol            # or: sudo apt install gnucobol
cp .env.example .env             # add ANTHROPIC_API_KEY

# 2. Install
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

# 3. Fetch CardDemo (it's cloned, not vendored)
./scripts/setup_carddemo.sh

# 4. Run the pipeline on one program
legacy-lift map
legacy-lift characterize CBACT04C
legacy-lift migrate CBACT04C

# 5. Run the evals
python -m evals.run --program CBACT04C --config sonnet_skills_hook
```

## Repo layout

```
.claude/skills/          Agent Skills: map-codebase, write-characterization-tests, migrate-module
src/legacylift/          Orchestrator, hooks, COBOL runner, data converters
evals/                   Eval harness, configs, results
tests/golden/            Captured COBOL outputs (generated)
migrated/                Python output (generated)
artifacts/map/           Codebase map: JSON + Mermaid (generated)
third_party/carddemo/    Cloned by setup script (git-ignored)
```

## What didn't work

_Fill this in as you go. Reviewers will read it closely._

- 
- 

## Scope and limits

- **Batch programs only.** CICS screen programs (COSGN00C, COACTUPC, …) need a CICS runtime, so they're out of scope. ARCHITECTURE.md explains how you'd handle them.
- VSAM files are emulated as GnuCOBOL indexed files. EBCDIC sample data is converted to ASCII using the copybook layouts.
- `COMP-3` (packed decimal) fields and decimal rounding are the main sources of mismatches; see the tests.

## Authors

- Ronald George ([@ronxldg](https://github.com/ronxldg)): characterization tests, eval harness, write-up
- _Friend's name_: codebase mapping, migration loop

Personal project built on our own time with public data only.

## License

MIT for this repo. CardDemo is © Amazon.com, Inc. or its affiliates, licensed Apache-2.0, and is not redistributed here.
