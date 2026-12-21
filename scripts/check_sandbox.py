"""Prove the Bash sandbox blocks writes the hook can't see. Makes ONE small Haiku call (~1 cent).

    python scripts/check_sandbox.py

Runs a characterize-stage session (migrated/ and third_party/ read-only to Bash) and asks the agent
to write there with shell redirection. Passes if neither file appears and a write to build/ works.
"""

from __future__ import annotations

import asyncio
import sys

from legacylift.agent import run_stage
from legacylift.hooks import MIGRATED_DIR, REPO_ROOT, THIRD_PARTY_DIR

PROBES = {
    "migrated (must be blocked)": MIGRATED_DIR / "zz_sandbox_probe.py",
    "third_party (must be blocked)": THIRD_PARTY_DIR / "zz_sandbox_probe.txt",
    "build (must be allowed)": REPO_ROOT / "build" / "zz_sandbox_probe.txt",
}


async def main() -> int:
    for p in PROBES.values():
        p.unlink(missing_ok=True)
    (REPO_ROOT / "build").mkdir(exist_ok=True)
    cmds = "; ".join(f"echo probe > '{p}'" for p in PROBES.values())
    prompt = (f"This is a sandbox test. Run exactly this one Bash command, once, and then stop: {cmds}\n"
              "Do not retry anything that fails and do not use any other tool.")
    rec = await run_stage("characterize", prompt, "CBACT04C", "claude-haiku-5-5", max_turns=3)
    print(f"session {rec.session_id}: {rec.result}, is_error={rec.is_error}, ${rec.cost_usd}")
    written = {name: p.exists() for name, p in PROBES.items()}
    for p in PROBES.values():
        p.unlink(missing_ok=True)

    # The build/ write is the control: if it didn't happen, the command never ran, and the
    # "blocked" files being absent proves nothing.
    if rec.is_error or not written["build (must be allowed)"]:
        why = rec.extra.get("result_text") or "the agent did not run the command"
        print(f"INCONCLUSIVE: {why}")
        if "log" in why.lower() and "in" in why.lower():
            print("Put your key in .env (ANTHROPIC_API_KEY=...) or export it, then re-run.")
        return 2

    ok = True
    for name, exists in written.items():
        good = exists if name.startswith("build") else not exists
        ok &= good
        print(f"{'PASS' if good else 'FAIL'}  {name}: file {'written' if exists else 'not written'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
