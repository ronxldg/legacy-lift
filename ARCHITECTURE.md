# Architecture

Written for an engineering lead deciding whether to trust this approach on their own COBOL. It covers how
the pipeline works, why it is built this way, what happened when we ran it, and what it doesn't prove.

## 1. Problem

Companies with COBOL systems want to leave the mainframe without changing how the business runs.
Translating the syntax is the easy part. The hard part is **proving that the new code does what the old
code did**, including the edge cases nobody wrote down.

## 2. Approach

| Stage | Skill | Input | Output |
|---|---|---|---|
| Map | `map-codebase` | `third_party/carddemo/app/` | `artifacts/map/graph.json`, `graph.mmd`, `SUMMARY.md` |
| Characterize | `write-characterization-tests` | One program and its input files | `tests/golden/<PROGRAM>/` |
| Migrate | `migrate-module` | Program, map and golden cases | `migrated/<program>.py`, notes |

`src/legacylift/agent.py` runs one Agent SDK session per stage, so each starts with a clean context. Each
session has a turn limit and a cost limit ($5 by default), and its turns, cost and time are logged.

The agent has run the map and migrate stages for real. We built the golden cases ourselves, with Claude
Code, using the same `cobol_runner` commands the `characterize` Skill describes. That stage has not had a
full agent run.

### Running the COBOL off the mainframe

The golden cases are only as good as the COBOL run behind them. `cobol_runner.py` handles what the
mainframe normally provides:

| Mainframe feature | What we do |
|---|---|
| JCL `PARM` | Generate a small driver program that passes it in |
| Indexed (VSAM) files | Generate a load/unload program from the COBOL's own file definitions. Cases stay flat files |
| Signs stored in the last digit | Compile with `-fsign=EBCDIC`. GnuCOBOL's default misreads them with no error |
| System clock | Pin the date, time and time zone, so repeat captures are byte-identical |
| `CEE3ABD` (abend) | A stub that reports the abend code and exits with return code 16 |

## 3. Key design decisions

1. **The original program is the specification.** We run the COBOL and record what it does. The
   alternative was unit tests written from reading the code, but those would encode our understanding of
   it, mistakes included.

2. **Bugs are preserved, then reported.** The migrated code reproduces the original's bugs, and
   [FINDINGS.md](FINDINGS.md) lists them. If the agent fixed them quietly, nobody could tell a fix from a
   migration error. Changing behavior should be a separate decision by whoever owns the business rule.

3. **Rules are enforced outside the prompt.** The agent can ignore an instruction. Two layers don't rely
   on it: a `PreToolUse` hook on the file tools, which explains each refusal, and an OS-level sandbox on
   Bash. We started with the hook alone. The sandbox proved necessary, because the agent wrote most of its
   code through Bash, where that hook never runs.

   | | COBOL source | Golden outputs | Shared library | Migrated code |
   |---|---|---|---|---|
   | Hook on file tools | Blocked | Blocked | Blocked, except new COBOL stubs | Blocked until the program has golden cases |
   | Sandbox, map stage | Blocked | Blocked | Blocked | Blocked |
   | Sandbox, characterize stage | Blocked | Writable, because capture writes them | Python files blocked | Blocked |
   | Sandbox, migrate stage | Blocked | Blocked | Blocked | Blocked if the program has no golden cases |

4. **COBOL arithmetic lives in one shared library.** `decimal_compat.py` handles truncation, rounding,
   overflow and the sign of zero, and `copybook.py` handles record layouts. The alternative was letting
   each session work out these rules again. The cost is that one library bug can affect every program,
   and we hit one (section 6).

5. **One program per session.** Context stays small, cost is known per program, and a failure points at
   one program. The cost is that sessions share only what is in the repo.

6. **Compare bytes, not values.** This catches wrong padding, signs and record order, which comparing
   parsed numbers would hide. The cost is that harmless differences also fail, and someone has to decide
   whether they matter.

7. **Sonnet for both stages, for now.** In our small comparison (section 6), Opus cost about three times as
   much with no clear gain. Haiku made cheaper maps, but took longer and hit its turn limit in one of three
   runs. The results are too close to rule either out.

## 4. Golden test format

```
tests/golden/CBACT04C/
  case_002/
    inputs/            # flat fixed-length records, one file per DD name, no newlines
      TCATBALF.dat
      XREFFILE.dat
      ...
    params.json        # {"parm": "2022071800", "run_datetime": "2022/07/18 01:02:03"}
    expected/          # captured from the COBOL: every file it opened for output or update
      TRANSACT.dat
      ACCTFILE.dat
      _SYSOUT.txt      # console output, byte for byte
    meta.json          # return code, PARM, clock, files and how they were opened, compiler flags, stderr
    README.md          # what the case covers
```

Each migrated program exposes `main(dd_paths, params) -> int`. `dd_paths` maps every DD name to
`<work>/<DD>.dat`, and `params` carries `parm` and `run_datetime`.

A case passes when all of these hold:

- the return code matches
- the console output matches byte for byte
- every expected file matches byte for byte
- input files the COBOL left alone are unchanged

A failure reports the first differing byte with the text around it. Naming the record and field would be
more useful, and isn't built yet.

## 5. Eval design

`evals/run.py` runs one configuration several times (3 by default) and reports the mean and range. Each
repeat has three steps:

1. **Build a temporary workspace** holding only what the agent may see: the COBOL, the library, the map and
   3 of the program's cases (`evals/visible_cases.yaml`). It leaves out the other 8 cases, `FINDINGS.md`,
   finished migrations, the scripts that generate cases, and git history.
2. **Run the agent there.** A hook on the read tools and the Bash sandbox stop it reading the real repo.
3. **Score in a second, clean workspace.** Only the agent's `migrated/` folder is copied over, so nothing it
   did to the tests or the library can change the score.

| Metric | Definition |
|---|---|
| `unseen_pass_rate` | Held-back cases passed / all held-back cases. **The main metric** |
| `visible_pass_rate` | The same for the cases the agent could see |
| `turns` | Agent turns in the migrate stage |
| `cost_usd` | Reported by the SDK, including the map stage if the configuration runs it |
| `wall_s` | Time for the agent stages |
| `hook_blocks` | Reads and writes the hooks refused. Sandbox refusals are not counted |

Skipped cases, errors and missing cases count as failures. The no-Skills baseline keeps every guardrail, so
it differs from the main configuration only in the Skills and the prompt.

A run cut off by an API error is recorded but left out of the averages. A run that hits its own turn or cost
limit counts.

Limits to report with the results:

- **Three repeats show rough spread, not significance.** With 8 unseen cases, one case is 12.5 points.
- **We know the unseen cases.** The agent can't see them, but we wrote the Skills and some of the cases after
  studying these programs. A program nobody here has worked on would be a fairer test.
- **Only the real repo is hidden.** The agent could still read other folders on the machine, such as logs of
  earlier sessions. Run evals on a clean machine or in a container to rule that out.

## 6. Results and failure analysis

One run per program, Claude Sonnet 5.5. "Unseen" cases were captured after the first attempt.

| Program | First attempt, visible | First attempt, unseen | After one fix run | Cost |
|---|---|---|---|---|
| CBACT04C | 3 of 3 | 7 of 8 | 11 of 11 | $0.35 + $0.08 |
| CBTRN02C | 3 of 3 | 6 of 8 | 11 of 11 | $0.35 + $0.10 |

The README explains how far these numbers can be trusted.

### Comparing configurations

CBACT04C, 3 runs each, scored on 8 unseen cases per run. All 15 runs passed every visible case.

| Configuration | Unseen cases passed, by run | Total | Average cost |
|---|---|---|---|
| Sonnet, no Skills | 7, 8, 8 | 23 of 24 | $0.25 |
| Sonnet + Skills | 7, 7, 8 | 22 of 24 | $0.33 |
| Opus + Skills | 8, 8, 7 | 23 of 24 | $1.08 |
| Sonnet map, then Sonnet + Skills | 8, 7, 5 | 20 of 24 | $0.57 |
| Haiku map, then Sonnet + Skills | 7, 4, 8 | 19 of 24 | $0.49 |

- **The differences are within the noise.** Rows 2 and 4 use the same model and Skills, and differ only in
  whether the map was reused or rebuilt. They are still 2 cases apart.
- **The Skills showed no benefit on this program.** They added turns and cost. They may matter more for
  larger programs, or for people running the process, but we haven't shown that.
- **Every failure was on a missing-file path.** The console text was wrong and the files were right. In 8 of
  the 15 runs the agent dropped the status code from one message. One of those runs also reworded messages
  instead of copying them, and another left out the startup line.
- **The lesson is about tests, not models.** None of the 3 visible cases has a missing file, so nothing told
  the agent it was wrong. Adding one would probably help more than changing the model.

The 15 runs cost $8.16 in total. Our account ran out of credit partway through, so the runs were done in two
batches, with up to five running at once.

### Mismatches in the original migrations

| Cause | Example | Found by | Fix |
|---|---|---|---|
| Uninitialized memory (3) | Unused bytes are nulls in the COBOL output; the agent wrote spaces | Visible cases in both programs, then unseen CBTRN02C `case_007` | By the agent |
| Inconsistent error text (1) | One of CBACT04C's file-open errors also prints the status code; the agent treated them all alike | Reading the code, then `case_005` | By the agent |
| Bug in our library (1) | The number decoder turned −0.00 into +0.00 | Unseen CBTRN02C `case_005` | By us, with a test |

None of them was in the interest formula, the validation rules or the overflow handling. They were in
details that are easy to skip when reading the code, which is where a byte comparison helps most.

The codebase map had 7 errors in its first run, all from parsing: quoted `COPY` and `CALL` names, and an
`OPEN` listing several files. A separate parser caught them.

### Known gaps in the guardrails

- **The Bash gate goes by file name.** While migrating one program, Bash can't write `<other>.py` or an
  `<other>/` folder for a program without golden cases, but a name like `<other>_impl.py` gets through. The
  hook does block that.
- **The sandbox is only tested live.** `tests/test_hooks.py` covers the hooks' rules and the sandbox
  settings. Whether the operating system enforces them is checked by `scripts/check_sandbox.py`, which
  makes two small model calls and isn't part of the test suite.

## 7. What production would need

- **A check against the real mainframe.** Our reference is GnuCOBOL. Compare a sample of cases with real
  mainframe output, especially uninitialized bytes, before relying on them.
- **Real data.** Use masked production extracts, including EBCDIC and packed-decimal files. The parser
  handles packed fields, but neither migrated program uses them.
- **Online programs.** 25 of the 44 programs in CardDemo use CICS screens. Separate the screens from the
  business logic, and capture behavior from recorded sessions.
- **Databases.** CardDemo's optional modules use DB2 and IMS, which this pipeline doesn't run.
- **Volume.** Migrated programs hold indexed files in memory and rewrite the whole file on each update.
  Production needs a database or a real keyed store.
- **Review.** One pull request per program, with the golden results, the agent's notes and the list of
  preserved bugs, signed off by someone who knows the business rules.
- **Scale.** Use the map to order programs by dependency, and run independent ones in parallel.

## 8. Questions to ask a customer first

- How many programs are there, and how many are batch rather than online?
- Can we get representative input data, and does it exercise the logic? CardDemo's sample file has a zero
  balance in every category, so it never tests the interest calculation.
- What counts as a match: identical bytes, or the same business result?
- When we find a bug in the original, who decides whether to keep it?
- Which outputs feed other systems that may depend on odd formatting?
- Who signs off on each migrated program?
