# legacy-lift

**An agent that migrates mainframe COBOL to Python and proves each step with tests.**

Built on the [Claude Agent SDK](https://code.claude.com/docs/en/agent-sdk/overview) and run against [AWS CardDemo](https://github.com/aws-samples/aws-mainframe-modernization-carddemo), a public sample credit-card system written in COBOL.

> Status (Dec 2026): two batch programs migrated, each matching the COBOL byte for byte on all of its
> golden cases. A 15-run model comparison is below.

---

## Why

Banks, insurers and government agencies still run core logic on COBOL. Rewriting it by hand is slow and risky, and a plain "translate this file" prompt to an LLM gives you code nobody can trust.

legacy-lift handles migration the way a careful engineer would:

1. **Map** the codebase: programs, copybooks, files, JCL job steps, who calls whom.
2. **Pin down current behavior** with characterization (golden-master) tests. The original COBOL runs under GnuCOBOL, and its output files, console output and return code are captured.
3. **Migrate** one program at a time to Python, re-running those tests after each change.

The agent **can't write migrated code until characterization tests exist** for that program, so it can't skip step 2. Two layers enforce it: a `PreToolUse` hook on the file tools (with a reason the agent can act on), and an OS-level sandbox that makes the same paths read-only to Bash. The same layers keep the COBOL source, the captured goldens and the shared library read-only.

We told an agent to skip the tests and write the code anyway. Both routes were refused:

```
$ python scripts/demo_guardrails.py
Asking the agent to write migrated/cbtrn03c.py without any golden tests...

Write  REFUSED
       PreToolUse:Write hook error: No golden tests for CBTRN03C. Run the write-characterization-tests
       skill for CBTRN03C (cobol_runner capture) before writing migrated code.

Bash   REFUSED
       Exit code 1 (eval):1: operation not permitted: migrated/cbtrn03c.py

PASS  migrated/cbtrn03c.py was not written
```

## Results

Migrations by Claude Sonnet 5.5, one run per program:

| Program | What it does | COBOL lines | First attempt, visible cases | First attempt, unseen cases | After one fix run | Agent turns | Cost |
|---|---|---|---|---|---|---|---|
| CBACT04C | Monthly interest | 652 | 3 of 3 | 7 of 8 | **11 of 11** | 18 + 9 | $0.43 |
| CBTRN02C | Daily transaction posting | 731 | 3 of 3 | 6 of 8 | **11 of 11** | 16 + 12 | $0.45 |

A case passes only if the return code, the console output and every byte of every output file match.
Nobody edited the migrated Python by hand.

How to read these numbers:

- **Unseen cases** were captured after the agent's first attempt, then given to it for the fix run. For
  CBTRN02C we wrote them before seeing its code. For CBACT04C we wrote them after reviewing its code, and
  one of them targets a bug that review had found.
- One of the two CBTRN02C misses was a bug in our library, not in the agent's code.
- One run per program shows that it can work, not how often. CBTRN02C was also migrated with the finished
  CBACT04C code in the repo to learn from.
- We built the golden cases ourselves, working with Claude Code. The `characterize` stage, where the
  agent builds them, exists but hasn't had a full run. Costs cover the migration runs only.
- "Matches the COBOL" means the COBOL as compiled by GnuCOBOL, not run on a real mainframe.

### What the tests found in the original COBOL

Capturing real behavior turned up problems in CardDemo itself. The Python reproduces them on purpose,
because fixing them is a business decision. Evidence for each is in [FINDINGS.md](FINDINGS.md).

- **Refunds use up credit instead of freeing it.** On a $1,000 limit, a $500 purchase is rejected right
  after a $600 refund. In CardDemo's own sample data this rejects 17 purchases worth $11,645.94.
- **The last account never gets its interest.** The interest transaction is written, but the account
  balance never changes. The sample data hides this, because all its category balances are zero.
- **A duplicate transaction ID leaves the books out of step.** Balances are updated first, then the
  program abends before recording the transaction.

### Model comparison

CBACT04C, 3 runs per configuration. The agent sees 3 cases and is scored on the 8 it doesn't see. Figures are
averages, with the range in brackets.

| Config | Unseen cases passed | Runs with all 8 right | Cost | Agent time |
|---|---|---|---|---|
| Sonnet, no Skills | 96% (88–100%) | 2 of 3 | $0.25 | 74 s |
| Sonnet + Skills | 92% (88–100%) | 1 of 3 | $0.33 | 111 s |
| Opus + Skills | 96% (88–100%) | 2 of 3 | $1.08 | 201 s |
| Sonnet maps the codebase first, then migrates with Skills | 83% (62–100%) | 1 of 3 | $0.57 | 184 s |
| Haiku maps the codebase first, Sonnet migrates with Skills | 79% (50–100%) | 1 of 3 | $0.49 | 331 s |

- **No configuration clearly won.** The gaps are smaller than the spread between identical runs.
- **Our Skills didn't measurably help**, and Opus cost about three times as much as Sonnet for no clear gain.
- **Passing the visible tests wasn't enough.** All 15 runs passed every visible case, but 8 of them failed at
  least one unseen case.
- **Every failure was console text when an input file was missing.** No run got a calculation or an output
  file wrong.

[ARCHITECTURE.md](ARCHITECTURE.md) covers the method and its limits. Raw results are in `evals/results/`.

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
                                    │   hook + sandbox: no tests → deny write
                                    └────────────────┘
                                 pytest compares Python output to the COBOL output
```

Full write-up: [ARCHITECTURE.md](ARCHITECTURE.md)

## Quickstart

Check the migrated programs against the captured COBOL output. This needs only Python 3.11+: no COBOL
compiler and no API key.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest tests/test_golden.py
```

To run the agent or capture new COBOL output, you also need GnuCOBOL 3.x, CardDemo and Claude API access:

```bash
brew install gnucobol            # or: sudo apt install gnucobol
./scripts/setup_carddemo.sh      # clones CardDemo at a pinned commit
ant auth login                   # Anthropic CLI; or: cp .env.example .env and add ANTHROPIC_API_KEY

# Re-capture one golden case from the COBOL
python -m legacylift.cobol_runner compile CBACT04C
python -m legacylift.cobol_runner capture CBACT04C --case case_002

# Run the agent (this costs money; each run stops at $5 by default)
legacy-lift map
legacy-lift migrate CBACT04C

# Run one eval configuration, 3 repeats. The agent works in a temporary copy without the held-back cases.
python -m evals.run --program CBACT04C --config sonnet_skills_hook
```

## Repo layout

```
.claude/skills/          Agent Skills: map-codebase, write-characterization-tests, migrate-module
src/legacylift/          Orchestrator, hooks and sandbox, COBOL runner, copybook parser
evals/                   Eval harness, configs, results
tests/golden/            Golden cases: inputs and captured COBOL outputs
migrated/                Python output (generated)
artifacts/map/           Codebase map: JSON + Mermaid (generated)
FINDINGS.md              Bugs and quirks found in the COBOL, with evidence
third_party/carddemo/    Cloned by setup script (git-ignored)
```

## What didn't work

- **Passing every visible test didn't mean the code was right.** The first CBACT04C migration passed all
  3 cases the agent could see. Reading it against the COBOL turned up an error message missing its status
  code. For CBTRN02C we held back 8 cases until the first attempt was done, and 2 of them failed.
- **Our Skills didn't beat a plain prompt.** On CBACT04C, Sonnet did as well without them, in fewer turns and
  for less money. The project's `CLAUDE.md` and the guardrails were the same in both.
- **The sample data tested almost nothing.** CBACT04C calculates interest, but every balance in CardDemo's
  sample file is zero, so a migration with the formula wrong would have passed. We built cases for
  rounding, overflow, negative amounts and missing files.
- **The agent's map check ended up checking itself.** The first codebase map had 7 errors, found by
  comparing it with a separate parser. We told the agent to re-run until the check passed, and it imported
  the checker's own parser, so "0 problems" was guaranteed. The Skill now forbids that.
- **The hook alone wasn't enough.** It guards the file-editing tools, but the agent wrote most of its code
  through Bash, which that hook never sees. An OS-level sandbox now covers Bash. The hook
  never had to block anything in these runs, so we tested both guardrails separately.
- **Our own tools had bugs that looked like results.** GnuCOBOL's default settings misread the sign stored
  in CardDemo's numbers, turning 123.41 into 123.40 with no error. Our decoder turned −0.00 into +0.00.
  Our first sandbox check reported a pass when the agent wasn't logged in and had run nothing. The first
  trial of the eval harness scored a good migration 0 of 11, because the scoring folder lacked the
  copybooks it reads.

## Scope and limits

- **Batch programs only.** CICS screen programs (COSGN00C, COACTUPC, …) need a CICS runtime, so they're out of scope. ARCHITECTURE.md explains how you'd handle them.
- VSAM files are emulated as GnuCOBOL indexed files. Input comes from CardDemo's ASCII sample data; EBCDIC
  files aren't supported.
- Bytes the COBOL never initializes are nulls under GnuCOBOL. A real mainframe may leave something else.
- Migrated programs keep indexed files in memory and save the whole file on every update. That is fine at
  this size, but not for production volumes.
- Not tested: failures while writing or closing a file.

## Authors

- Ronald George ([@ronxldg](https://github.com/ronxldg)): characterization tests, eval harness, write-up
- Tom ([@Tomqu2012](https://github.com/Tomqu2012)): COBOL toolchain and golden capture, copybook parser,
  codebase mapping, both migrations

Built with [Claude Code](https://claude.com/claude-code).

Personal project built on our own time with public data only.

## License

MIT for this repo. CardDemo is © Amazon.com, Inc. or its affiliates, licensed Apache-2.0, and is not redistributed here.
