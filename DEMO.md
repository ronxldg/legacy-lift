# Demo script (3 minutes)

The words are a starting point. Say them your own way, and only say what you could explain in an interview.

## Before recording

- [ ] Turn on Do Not Disturb. Close email, chat and anything private.
- [ ] Open a new terminal, make the text large (18 pt or more), and run the setup below.
- [ ] Open three browser tabs: the README's model comparison, `FINDINGS.md`, and the repo's front page.
- [ ] Run both demo commands once, so you know what they look like and that the account has credit.
- [ ] Agree who says which part.

```bash
source .venv/bin/activate && clear   # from the repo folder
```

## 1. The problem (0:00–0:25)

**Show:** the repo's front page.

> Banks still run core systems on COBOL. AI can translate that code to Python. The hard part is proving the
> new version does what the old one did. We built an agent that has to prove it. We tested it on CardDemo, a
> sample credit card system from AWS.

## 2. No tests, no code (0:25–1:05)

**Show:** the terminal. Run this, and keep talking while it works (about 10 seconds):

```bash
python scripts/demo_guardrails.py
```

> First we run the original COBOL and record exactly what it does. Those recordings are the tests. Until they
> exist, the agent can't write any code. Here I'm telling it to skip them. The Write tool is refused, and it's
> told what to do instead. Then it tries the shell, and the operating system refuses that too. We added that
> second layer after we saw the agent write most of its code through the shell, where our first check never
> looked.

## 3. Proof that it matches (1:05–1:35)

**Show:** the terminal. Run:

```bash
pytest tests/test_golden.py -v
```

> These are two programs the agent migrated: monthly interest and daily transactions. There are twenty-two
> cases. Each one compares the return code, the console output and every byte of every output file with the
> COBOL. Each migration cost under fifty cents, not counting the work of building the tests.

## 4. Bugs in the original (1:35–1:55)

**Show:** `FINDINGS.md`, at the refund bug.

> Recording real behavior also turned up bugs in the original. Here, a refund uses up your credit instead of
> freeing it. The Python keeps that bug on purpose, because changing it is the business's decision.

## 5. What surprised us (1:55–2:40)

**Show:** the README's model comparison table.

> Then we compared five setups, three runs each, and scored them on cases the agent never saw. No setup clearly
> won. Our own custom Skills didn't measurably help. But all fifteen runs passed every test the agent could
> see, and eight of them still failed a hidden one. Every failure was wrong screen text when an input file was
> missing, and none of the visible tests had a missing file. So the gap was in our tests, not the model.

## 6. Limits and close (2:40–3:00)

**Show:** the repo's front page.

> This is two programs, checked against an open-source COBOL compiler, not a real mainframe. The next step
> would be checking against one. The code, the results and what didn't work are all in the repo.

## If something goes wrong

- **The first command says INCONCLUSIVE:** the agent didn't try both routes. Run it again.
- **It says the credit balance is too low:** add credit in the Claude Console, or show the saved output in the
  README and say it was recorded earlier.
- **You run long:** cut part 4 first.

## Questions to be ready for

- Why compare bytes instead of values?
- Why keep the bugs?
- If the Skills didn't help, why keep them?
- What would you do differently with a real customer?
- Which parts did you build yourselves, and how did you use Claude?
