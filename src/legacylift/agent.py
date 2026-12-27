"""Orchestrator: one Agent SDK session per stage (map, characterize, migrate).

Every stage runs with the guardrails in legacylift.hooks: a PreToolUse hook on the file tools and
an OS-level Bash sandbox. ``use_hook=False`` (eval baseline) drops only the tests-first gate; the
integrity rules (read-only COBOL source, goldens, test referee) always stay on so results are valid.

SDK reference: https://code.claude.com/docs/en/agent-sdk/python
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import typer
from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient, HookMatcher, ResultMessage

from legacylift.hooks import (
    BLOCK_LOG,
    FILE_TOOLS,
    READ_TOOLS,
    REPO_ROOT,
    enforce_hidden_root,
    hidden_root,
    make_file_hook,
    sandbox_for_stage,
)

app = typer.Typer(help="legacy-lift: COBOL → Python migration agent")


def load_dotenv(path: Path = REPO_ROOT / ".env") -> None:
    """Load KEY=VALUE lines from .env into the environment (no override, empty values skipped),
    so ANTHROPIC_API_KEY reaches the Claude Code CLI the SDK starts."""
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.removeprefix("export ").split("=", 1)
        key, value = key.strip(), value.strip().strip("'\"")
        if value and key not in os.environ:
            os.environ[key] = value


load_dotenv()

DEFAULT_MODEL = "claude-sonnet-5-5"
DEFAULT_BUDGET_USD = 5.0  # per run; the SDK stops the session once spend passes it
RUNS_LOG = REPO_ROOT / "evals" / "results" / "runs.jsonl"
BASE_TOOLS = ["Read", "Write", "Edit", "Glob", "Grep", "Bash"]


@dataclass
class RunRecord:
    stage: str
    program: str | None
    model: str
    use_hook: bool = True
    use_skills: bool = True
    session_id: str | None = None
    turns: int = 0
    cost_usd: float | None = None
    wall_s: float = 0.0
    result: str = ""  # ResultMessage.subtype, e.g. "success", "error_max_turns"
    is_error: bool = False
    hook_blocks: int = 0
    extra: dict = field(default_factory=dict)


def build_options(stage: str, program: str | None, model: str, max_turns: int,
                  use_hook: bool = True, use_skills: bool = True,
                  max_budget_usd: float | None = DEFAULT_BUDGET_USD) -> ClaudeAgentOptions:
    hook = HookMatcher(
        matcher=FILE_TOOLS,
        hooks=[make_file_hook(gate_migrated=use_hook)],
        on_failure="block",  # if the hook itself errors, deny rather than allow
    )
    pre_tool_use = [hook]
    if hidden_root():
        pre_tool_use.append(HookMatcher(matcher=READ_TOOLS, hooks=[enforce_hidden_root], on_failure="block"))
    return ClaudeAgentOptions(
        model=model,
        cwd=str(REPO_ROOT),
        setting_sources=["project"],           # CLAUDE.md (kept on in every config, by design)
        skills="all" if use_skills else [],    # [] hides every skill: the true no-Skills baseline
        allowed_tools=BASE_TOOLS,
        permission_mode="acceptEdits",
        max_turns=max_turns,
        max_budget_usd=max_budget_usd,
        hooks={"PreToolUse": pre_tool_use},
        sandbox=sandbox_for_stage(stage, program, gate_migrated=use_hook),
    )


def _count_blocks(session_id: str | None) -> int:
    if not session_id or not BLOCK_LOG.exists():
        return 0
    n = 0
    for line in BLOCK_LOG.read_text().splitlines():
        try:
            n += json.loads(line).get("session_id") == session_id
        except json.JSONDecodeError:
            continue
    return n


async def run_stage(stage: str, prompt: str, program: str | None, model: str, max_turns: int,
                    use_hook: bool = True, use_skills: bool = True,
                    max_budget_usd: float | None = DEFAULT_BUDGET_USD) -> RunRecord:
    rec = RunRecord(stage=stage, program=program, model=model, use_hook=use_hook, use_skills=use_skills)
    start = time.monotonic()
    options = build_options(stage, program, model, max_turns, use_hook, use_skills, max_budget_usd)
    async with ClaudeSDKClient(options=options) as client:
        await client.query(prompt)
        async for msg in client.receive_response():
            if isinstance(msg, ResultMessage):
                rec.session_id = msg.session_id
                rec.turns = msg.num_turns
                rec.cost_usd = msg.total_cost_usd
                rec.result = msg.subtype or ""
                rec.is_error = bool(msg.is_error)
                if msg.errors:
                    rec.extra["errors"] = msg.errors
                if msg.is_error and msg.result:
                    rec.extra["result_text"] = msg.result[:500]
    rec.wall_s = round(time.monotonic() - start, 1)
    rec.hook_blocks = _count_blocks(rec.session_id)
    _save(rec)
    return rec


def _save(rec: RunRecord) -> None:
    RUNS_LOG.parent.mkdir(parents=True, exist_ok=True)
    with RUNS_LOG.open("a") as f:
        f.write(json.dumps(asdict(rec)) + "\n")


MAP_PROMPT = "Use the map-codebase skill on third_party/carddemo/app/."


@app.command("map")
def map_cmd(model: str = DEFAULT_MODEL, max_turns: int = 40,
            max_budget_usd: float = DEFAULT_BUDGET_USD) -> None:
    """Map the CardDemo codebase."""
    print(asyncio.run(run_stage("map", MAP_PROMPT, None, model, max_turns,
                                max_budget_usd=max_budget_usd)))


@app.command()
def characterize(program: str, model: str = DEFAULT_MODEL, max_turns: int = 60,
                 max_budget_usd: float = DEFAULT_BUDGET_USD) -> None:
    """Capture golden-master tests for one batch program."""
    prompt = f"Use the write-characterization-tests skill for {program.upper()}."
    print(asyncio.run(run_stage("characterize", prompt, program.upper(), model, max_turns,
                                max_budget_usd=max_budget_usd)))


@app.command()
def migrate(program: str, model: str = DEFAULT_MODEL, max_turns: int = 80, hook: bool = True,
            max_budget_usd: float = DEFAULT_BUDGET_USD) -> None:
    """Migrate one program to Python."""
    prompt = f"Use the migrate-module skill for {program.upper()}."
    print(asyncio.run(run_stage("migrate", prompt, program.upper(), model, max_turns, hook,
                                max_budget_usd=max_budget_usd)))


@app.command("run-json", hidden=True)
def run_json(spec: Path, out: Path) -> None:
    """Run one stage from a JSON file of run_stage() arguments and write its RunRecord as JSON.

    evals/run.py uses this to run the agent inside an isolated copy of the repo.
    """
    rec = asyncio.run(run_stage(**json.loads(spec.read_text())))
    out.write_text(json.dumps(asdict(rec)))


if __name__ == "__main__":
    app()
