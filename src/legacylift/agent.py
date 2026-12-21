"""Orchestrator: one Agent SDK session per stage (map, characterize, migrate).

Check option names against the current SDK reference before relying on them:
https://code.claude.com/docs/en/agent-sdk/python
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import typer
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    HookMatcher,
    ResultMessage,
)

from legacylift.hooks import REPO_ROOT, enforce_tests_first

app = typer.Typer(help="legacy-lift: COBOL → Python migration agent")

DEFAULT_MODEL = "claude-sonnet-5-5"


@dataclass
class RunRecord:
    stage: str
    program: str | None
    model: str
    turns: int = 0
    cost_usd: float | None = None
    wall_s: float = 0.0
    result: str = ""
    extra: dict = field(default_factory=dict)


def build_options(model: str, max_turns: int, use_hook: bool = True) -> ClaudeAgentOptions:
    hooks = (
        {"PreToolUse": [HookMatcher(matcher="Write|Edit", hooks=[enforce_tests_first])]}
        if use_hook
        else {}
    )
    return ClaudeAgentOptions(
        model=model,
        cwd=str(REPO_ROOT),
        setting_sources=["project"],  # loads CLAUDE.md and .claude/skills/
        allowed_tools=["Skill", "Read", "Write", "Edit", "Glob", "Grep", "Bash"],
        permission_mode="acceptEdits",
        max_turns=max_turns,
        hooks=hooks,
    )


async def run_stage(stage: str, prompt: str, program: str | None, model: str, max_turns: int, use_hook: bool = True) -> RunRecord:
    rec = RunRecord(stage=stage, program=program, model=model)
    start = time.monotonic()
    async with ClaudeSDKClient(options=build_options(model, max_turns, use_hook)) as client:
        await client.query(prompt)
        async for msg in client.receive_response():
            if isinstance(msg, AssistantMessage):
                rec.turns += 1
            elif isinstance(msg, ResultMessage):
                rec.cost_usd = getattr(msg, "total_cost_usd", None)
                rec.result = getattr(msg, "subtype", "") or ""
    rec.wall_s = round(time.monotonic() - start, 1)
    _save(rec)
    return rec


def _save(rec: RunRecord) -> None:
    out = REPO_ROOT / "evals" / "results" / "runs.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("a") as f:
        f.write(json.dumps(asdict(rec)) + "\n")


@app.command()
def map(model: str = DEFAULT_MODEL, max_turns: int = 40) -> None:
    """Map the CardDemo codebase."""
    prompt = "Use the map-codebase skill on third_party/carddemo/app/."
    print(asyncio.run(run_stage("map", prompt, None, model, max_turns)))


@app.command()
def characterize(program: str, model: str = DEFAULT_MODEL, max_turns: int = 60) -> None:
    """Capture golden-master tests for one batch program."""
    prompt = f"Use the write-characterization-tests skill for {program.upper()}."
    print(asyncio.run(run_stage("characterize", prompt, program.upper(), model, max_turns)))


@app.command()
def migrate(program: str, model: str = DEFAULT_MODEL, max_turns: int = 80, hook: bool = True) -> None:
    """Migrate one program to Python."""
    prompt = f"Use the migrate-module skill for {program.upper()}."
    print(asyncio.run(run_stage("migrate", prompt, program.upper(), model, max_turns, hook)))


if __name__ == "__main__":
    app()
