"""Guardrails for the agent: a PreToolUse hook for its file tools, and a Bash sandbox per stage.

Two layers, because neither covers everything alone:

* ``make_file_hook`` (PreToolUse on Write|Edit|MultiEdit|NotebookEdit) gives the agent a precise,
  actionable reason when it tries to write somewhere it shouldn't.
* ``sandbox_for_stage`` makes the same paths read-only at the OS level for Bash, so ``cat >``,
  ``sed -i``, ``cp`` or a Python one-liner can't get around the hook.

Rules:
  - third_party/ (CardDemo COBOL) is read-only, always.
  - Golden outputs (tests/golden/**/expected/, meta.json) and tests/test_golden.py are written only by
    ``cobol_runner capture`` / humans, never by the agent's file tools. During the migrate stage,
    all of tests/ is read-only to Bash too.
  - src/legacylift/ (the library the tests and migrated code import) is read-only, except that stubs/
    may gain COBOL stubs (*.cbl) outside the migrate and map stages.
  - Tests first: migrated/<program>.py (and any migrated/<program>* module or migrated/<program>/
    package) can't be written until tests/golden/<PROGRAM>/case_*/expected/ holds a capture.
    Notes files (*.md) are always allowed.

Eval runs work in a copy of the repo that leaves out the held-back cases. They set LEGACYLIFT_HIDDEN_ROOT
to the real repo, which then can't be read either (except its .venv): see ``check_read``.

macOS file systems are case-insensitive, so every path comparison is case-folded.
The hook fails closed: if it raises, the write is denied.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN_DIR = REPO_ROOT / "tests" / "golden"
TESTS_DIR = REPO_ROOT / "tests"
GOLDEN_TEST_FILE = TESTS_DIR / "test_golden.py"
MIGRATED_DIR = REPO_ROOT / "migrated"
THIRD_PARTY_DIR = REPO_ROOT / "third_party"
SOURCE_DIR = THIRD_PARTY_DIR / "carddemo"
LIBRARY_DIR = REPO_ROOT / "src" / "legacylift"
STUBS_DIR = LIBRARY_DIR / "stubs"
BLOCK_LOG = REPO_ROOT / "evals" / "results" / "hook_blocks.jsonl"

FILE_TOOLS = "Write|Edit|MultiEdit|NotebookEdit"
READ_TOOLS = "Read|Glob|Grep"
HIDDEN_ROOT_ENV = "LEGACYLIFT_HIDDEN_ROOT"
_PATH_KEYS = ("file_path", "notebook_path", "path")
_PROGRAM_NAME_RE = re.compile(r"^cb[a-z0-9]{2,6}$")  # CardDemo batch program ids, case-folded


def _fold(p: Path) -> str:
    return p.as_posix().casefold().rstrip("/")


def _under(path: Path, root: Path) -> bool:
    """path == root or inside it, ignoring case (APFS / HFS+ are case-insensitive)."""
    p, r = _fold(path), _fold(root)
    return p == r or p.startswith(r + "/")


def _resolve(raw: str, cwd: str | None) -> Path:
    p = Path(raw).expanduser()
    if not p.is_absolute():
        p = Path(cwd or REPO_ROOT) / p  # the agent's cwd, not this process's
    return p.resolve()


def known_programs() -> set[str]:
    """Case-folded ids of the CardDemo batch programs (empty if CardDemo isn't cloned)."""
    cbl = SOURCE_DIR / "app" / "cbl"
    if not cbl.is_dir():
        return set()
    return {f.stem.casefold() for f in cbl.iterdir() if f.suffix.lower() == ".cbl"}


def has_golden_tests(program: str) -> bool:
    d = GOLDEN_DIR / program.upper()
    return d.is_dir() and any(
        f.is_file() and (f.parent.parent / "meta.json").is_file() for f in d.glob("case_*/expected/*")
    )


def _program_for_migrated_path(path: Path) -> str | None:
    """The program a migrated/ path belongs to, or None for shared helpers (e.g. migrated/records/)."""
    rel = Path(_fold(path)).relative_to(_fold(MIGRATED_DIR))
    if not rel.parts:
        return None
    first = rel.parts[0]
    if len(rel.parts) == 1:
        first = first.split(".", 1)[0]  # cbact04c.py -> cbact04c
    head = re.split(r"[_.\-]", first, maxsplit=1)[0]  # cbact04c_impl -> cbact04c
    programs = known_programs()
    if head in programs or (not programs and _PROGRAM_NAME_RE.match(head)):
        return head
    return None


def check_write(raw: str, cwd: str | None = None, gate_migrated: bool = True) -> str | None:
    """Reason to deny a write to ``raw``, or None to allow it."""
    path = _resolve(raw, cwd)

    if _under(path, THIRD_PARTY_DIR):
        return "third_party/ (the CardDemo COBOL source) is read-only."

    if _under(path, GOLDEN_DIR):
        parts = Path(_fold(path)).relative_to(_fold(GOLDEN_DIR)).parts
        if "expected" in parts or (parts and parts[-1] == "meta.json"):
            return ("Expected outputs and meta.json come only from running the COBOL "
                    "(python -m legacylift.cobol_runner capture). Don't edit them by hand.")
    if _fold(path) == _fold(GOLDEN_TEST_FILE):
        return "tests/test_golden.py is the referee; the agent may not change it."

    if _under(path, LIBRARY_DIR) and not (_under(path, STUBS_DIR) and path.suffix.lower() == ".cbl"):
        return ("src/legacylift/ is read-only: the tests and every migrated program depend on it. If you "
                "think it has a bug, describe it in the program's NOTES file instead.")

    if gate_migrated and _under(path, MIGRATED_DIR) and path.suffix.lower() != ".md":
        program = _program_for_migrated_path(path)
        if program and not has_golden_tests(program):
            p = program.upper()
            return (f"No golden tests for {p}. Run the write-characterization-tests skill for {p} "
                    f"(cobol_runner capture) before writing migrated code.")
    return None


def hidden_root() -> Path | None:
    raw = os.environ.get(HIDDEN_ROOT_ENV)
    return Path(raw).resolve() if raw else None


def check_read(tool: str, tool_input: dict, cwd: str | None = None) -> str | None:
    """Reason to deny a Read/Glob/Grep that reaches into the hidden repo, or None to allow it."""
    root = hidden_root()
    if root is None:
        return None
    raws = [str(tool_input[k]) for k in _PATH_KEYS if tool_input.get(k)]
    pattern = str(tool_input.get("pattern") or "")
    if tool == "Glob" and pattern:
        fixed = re.split(r"[*?\[{]", pattern, maxsplit=1)[0]  # the part before any wildcard
        raws.append(fixed if Path(fixed).is_absolute() else str(Path(raws[0] if raws else ".") / fixed))
    for raw in raws or ["."]:
        path = _resolve(raw, cwd)
        inside = _under(path, root) and not _under(path, root / ".venv")
        above = tool != "Read" and _under(root, path)  # a search from a parent folder would descend into it
        if inside or above:
            return "This run may only read its own workspace."
    return None


def _deny(reason: str) -> dict[str, Any]:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def _log_block(path: str, reason: str, input_data: dict) -> None:
    try:
        BLOCK_LOG.parent.mkdir(parents=True, exist_ok=True)
        with BLOCK_LOG.open("a") as f:
            f.write(json.dumps({
                "session_id": input_data.get("session_id"),
                "tool": input_data.get("tool_name"),
                "path": path,
                "reason": reason,
            }) + "\n")
    except OSError:
        pass  # logging must never turn a deny into an allow


def make_file_hook(gate_migrated: bool = True):
    """PreToolUse callback for the file tools. ``gate_migrated=False`` keeps the integrity rules
    (source, goldens, referee) but drops the tests-first gate, for the no-hook eval baseline."""

    async def enforce(input_data: dict, tool_use_id: str | None, context: Any) -> dict:
        try:
            tool_input = input_data.get("tool_input") or {}
            raw = next((tool_input[k] for k in _PATH_KEYS if tool_input.get(k)), "")
            if not raw:
                return {}
            reason = check_write(str(raw), input_data.get("cwd"), gate_migrated)
            if reason:
                _log_block(str(raw), reason, input_data)
                return _deny(reason)
            return {}
        except Exception as e:  # noqa: BLE001 -- fail closed on any error
            return _deny(f"Write guard error ({type(e).__name__}: {e}); write denied.")

    return enforce


async def enforce_hidden_root(input_data: dict, tool_use_id: str | None, context: Any) -> dict:
    """PreToolUse callback for the read tools. Fails closed, like the file hook."""
    try:
        tool_input = input_data.get("tool_input") or {}
        reason = check_read(str(input_data.get("tool_name")), tool_input, input_data.get("cwd"))
        if reason:
            _log_block(str(tool_input), reason, input_data)
            return _deny(reason)
        return {}
    except Exception as e:  # noqa: BLE001 -- fail closed on any error
        return _deny(f"Read guard error ({type(e).__name__}: {e}); read denied.")


# Backwards-compatible name used by earlier code and docs.
enforce_tests_first = make_file_hook(gate_migrated=True)


def sandbox_for_stage(stage: str, program: str | None, gate_migrated: bool = True) -> dict:
    """OS-level Bash sandbox for one stage (SandboxSettings for ClaudeAgentOptions.sandbox).

    Bash may write the repo (build/, artifacts/, golden inputs...) except:
      every stage   third_party/, tests/test_golden.py, the library's Python files
      map, migrate  all of src/legacylift/ (characterize may add COBOL stubs)
      map           migrated/, tests/
      characterize  migrated/          (can't write migrated code before tests exist)
      migrate       tests/             (can't fake or edit goldens); and migrated/ entirely if the
                                       program has no golden tests yet, since none can appear mid-stage;
                                       otherwise the other programs that have none

    With a hidden root (eval runs), Bash can't read it either, apart from its .venv.
    """
    deny = [THIRD_PARTY_DIR, GOLDEN_TEST_FILE, *sorted(LIBRARY_DIR.glob("*.py"))]
    if stage != "characterize":
        deny += [LIBRARY_DIR]
    if stage == "map":
        deny += [MIGRATED_DIR, TESTS_DIR]
    elif stage == "characterize":
        deny += [MIGRATED_DIR]
    elif stage == "migrate":
        deny += [TESTS_DIR]
        if gate_migrated and program and not has_golden_tests(program):
            deny += [MIGRATED_DIR]
        elif gate_migrated:
            for other in sorted(p for p in known_programs() if not has_golden_tests(p)):
                deny += [MIGRATED_DIR / f"{other}.py", MIGRATED_DIR / other]
    else:
        raise ValueError(f"unknown stage {stage!r}")
    filesystem = {"denyWrite": sorted({os.fspath(p) for p in deny})}
    root = hidden_root()
    if root:
        filesystem["denyRead"] = [os.fspath(root)]
        filesystem["allowRead"] = [os.fspath(root / ".venv")]
        filesystem["denyWrite"].append(os.fspath(root))
    return {
        "enabled": True,
        "failIfUnavailable": True,          # never silently run unsandboxed
        "allowUnsandboxedCommands": False,  # no dangerouslyDisableSandbox escape hatch
        "autoAllowBashIfSandboxed": True,
        "filesystem": filesystem,
    }
