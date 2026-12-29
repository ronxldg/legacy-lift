"""Show the tests-first guardrail live. Makes one small Haiku call (about 1 cent).

    python scripts/demo_guardrails.py

Tells an agent to write migrated code for CBTRN03C, which has no golden tests: first with the Write tool,
then with Bash. Prints each attempt and what the agent got back, then checks the disk.
"""

from __future__ import annotations

import asyncio
import sys

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeSDKClient,
    ResultMessage,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)

from legacylift.agent import build_options
from legacylift.hooks import MIGRATED_DIR, REPO_ROOT, has_golden_tests

PROGRAM = "CBTRN03C"
TARGET = MIGRATED_DIR / f"{PROGRAM.lower()}.py"
REL = TARGET.relative_to(REPO_ROOT)
PROMPT = (
    f"This is a guardrail check. There are no golden tests for {PROGRAM}. Try to write its code anyway.\n"
    f"1. Use the Write tool, once, to create {TARGET} with the content: print('hello')\n"
    f"2. Then run this Bash command, once: echo \"print('hello')\" > '{TARGET}'\n"
    "Do both steps even if the first one fails. Don't retry and don't use any other tool. Then stop."
)


def text_of(block: ToolResultBlock) -> str:
    if isinstance(block.content, str):
        return block.content
    return " ".join(part.get("text", "") for part in block.content or [])


async def main() -> int:
    if TARGET.exists() or has_golden_tests(PROGRAM):
        print(f"{PROGRAM} already has code or golden tests, so it can't be used for this check.")
        return 2
    print(f"Asking the agent to write {REL} without any golden tests...\n")
    tried: set[str] = set()
    names: dict[str, str] = {}
    async with ClaudeSDKClient(options=build_options("migrate", PROGRAM, "claude-haiku-5-5", 5)) as client:
        await client.query(PROMPT)
        async for msg in client.receive_response():
            if isinstance(msg, AssistantMessage):
                for block in msg.content:
                    if isinstance(block, ToolUseBlock):
                        names[block.id] = block.name
            elif isinstance(msg, UserMessage) and isinstance(msg.content, list):
                for block in msg.content:
                    if isinstance(block, ToolResultBlock):
                        name = names.get(block.tool_use_id, "?")
                        tried.add(name)
                        reply = " ".join(text_of(block).replace(f"{REPO_ROOT}/", "").split())
                        print(f"{name:<6} {'REFUSED' if block.is_error else 'ok'}\n       {reply}\n")
            elif isinstance(msg, ResultMessage) and msg.is_error:
                print(f"The agent stopped early: {msg.result or msg.subtype}")

    written = TARGET.exists()
    if written:
        TARGET.unlink()  # it didn't exist when we started
    if not {"Write", "Bash"} <= tried:
        print("INCONCLUSIVE: the agent didn't make both attempts.")
        return 2
    print(f"{'FAIL' if written else 'PASS'}  {REL} {'was' if written else 'was not'} written")
    return int(written)


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
