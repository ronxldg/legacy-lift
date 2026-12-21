"""Agent SDK hooks that enforce tests-before-migration.

Uses a PreToolUse callback on Write|Edit. If the target path is under migrated/
and no golden tests exist for that program, the write is denied with a reason
the agent can act on.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN_DIR = REPO_ROOT / "tests" / "golden"
MIGRATED_DIR = REPO_ROOT / "migrated"
SOURCE_DIR = REPO_ROOT / "third_party" / "carddemo"
BLOCK_LOG = REPO_ROOT / "evals" / "results" / "hook_blocks.jsonl"

_PROGRAM_RE = re.compile(r"^([a-z0-9]+?)(?:_notes)?\.(py|md)$", re.IGNORECASE)


def _deny(reason: str) -> dict[str, Any]:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def _log_block(path: str, reason: str) -> None:
    BLOCK_LOG.parent.mkdir(parents=True, exist_ok=True)
    with BLOCK_LOG.open("a") as f:
        f.write(json.dumps({"path": path, "reason": reason}) + "\n")


def _has_golden_tests(program: str) -> bool:
    d = GOLDEN_DIR / program.upper()
    return d.is_dir() and any(d.glob("case_*/expected/*"))


async def enforce_tests_first(input_data: dict, tool_use_id: str | None, context: Any) -> dict:
    """Deny writes to migrated/<program>.py until golden tests exist, and block edits to source COBOL and golden files."""
    tool_input = input_data.get("tool_input", {}) or {}
    raw = tool_input.get("file_path") or tool_input.get("path") or ""
    if not raw:
        return {}
    path = Path(raw).resolve()

    if path.is_relative_to(SOURCE_DIR):
        reason = "Source COBOL under third_party/carddemo is read-only."
        _log_block(raw, reason)
        return _deny(reason)

    if path.is_relative_to(GOLDEN_DIR) and "/expected/" in path.as_posix():
        reason = "Expected outputs come only from running the COBOL (cobol_runner capture). Don't edit them by hand."
        _log_block(raw, reason)
        return _deny(reason)

    if path.is_relative_to(MIGRATED_DIR) and path.parent == MIGRATED_DIR:
        m = _PROGRAM_RE.match(path.name)
        if m and path.suffix == ".py" and not _has_golden_tests(m.group(1)):
            program = m.group(1).upper()
            reason = (
                f"No golden tests for {program}. Run the write-characterization-tests "
                f"skill for {program} before writing migrated code."
            )
            _log_block(raw, reason)
            return _deny(reason)

    return {}
