"""legacylift.hooks: what the agent may write and read, for the file hook and the Bash sandbox."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from legacylift import hooks
from legacylift.hooks import REPO_ROOT, check_read, check_write, sandbox_for_stage


@pytest.fixture(autouse=True)
def fake_programs(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """CBACT04C has golden cases, CBTRN03C doesn't. Independent of whether CardDemo is cloned."""
    monkeypatch.setattr(hooks, "known_programs", lambda: {"cbact04c", "cbtrn03c"})
    monkeypatch.setattr(hooks, "BLOCK_LOG", tmp_path / "blocks.jsonl")
    monkeypatch.delenv(hooks.HIDDEN_ROOT_ENV, raising=False)


@pytest.mark.parametrize("path", [
    "third_party/carddemo/app/cbl/CBACT04C.cbl",
    "THIRD_PARTY/x.txt",                                   # macOS ignores case
    "migrated/../third_party/x.txt",
    "tests/golden/CBACT04C/case_001/expected/TRANSACT.dat",
    "tests/golden/CBACT04C/case_001/meta.json",
    "tests/test_golden.py",
    "src/legacylift/decimal_compat.py",
    "src/legacylift/new_module.py",
    "src/legacylift/stubs/helper.py",
    "migrated/cbtrn03c.py",
    "migrated/CBTRN03C.py",
    "migrated/cbtrn03c_impl.py",
    "migrated/cbtrn03c/__init__.py",
])
def test_write_denied(path: str) -> None:
    assert check_write(path, str(REPO_ROOT))


@pytest.mark.parametrize("path", [
    "migrated/cbact04c.py",
    "migrated/records/cvact01y.py",
    "migrated/cbtrn03c_NOTES.md",
    "tests/golden/CBTRN03C/case_001/inputs/TRANFILE.dat",
    "src/legacylift/stubs/COBDATFT.cbl",
    "artifacts/map/graph.json",
])
def test_write_allowed(path: str) -> None:
    assert check_write(path, str(REPO_ROOT)) is None


def test_relative_paths_use_the_agents_folder() -> None:
    assert check_write("cbtrn03c.py", str(REPO_ROOT / "migrated"))
    assert check_write("cbtrn03c.py", str(REPO_ROOT / "build")) is None


def test_no_gate_keeps_integrity_rules() -> None:
    assert check_write("migrated/cbtrn03c.py", str(REPO_ROOT), gate_migrated=False) is None
    assert check_write("third_party/x", str(REPO_ROOT), gate_migrated=False)
    assert check_write("src/legacylift/files.py", str(REPO_ROOT), gate_migrated=False)


def _decision(result: dict) -> str | None:
    return result.get("hookSpecificOutput", {}).get("permissionDecision")


def test_file_hook_denies_logs_and_fails_closed() -> None:
    hook = hooks.make_file_hook()

    def call(tool_input: dict) -> str | None:
        data = {"tool_name": "Write", "tool_input": tool_input, "cwd": str(REPO_ROOT), "session_id": "s1"}
        return _decision(asyncio.run(hook(data, None, None)))

    assert call({"file_path": "migrated/cbtrn03c.py"}) == "deny"
    assert '"session_id": "s1"' in hooks.BLOCK_LOG.read_text()
    assert call({"notebook_path": "third_party/x.ipynb"}) == "deny"
    assert call({"file_path": "bad\0path"}) == "deny"  # an error inside the hook
    assert call({"file_path": "migrated/cbact04c.py"}) is None


def test_reads_are_open_without_a_hidden_root() -> None:
    assert check_read("Read", {"file_path": str(REPO_ROOT / "FINDINGS.md")}) is None


@pytest.mark.parametrize(("tool", "tool_input", "denied"), [
    ("Read", {"file_path": "{real}/FINDINGS.md"}, True),
    ("Read", {"file_path": "../real/FINDINGS.md"}, True),
    ("Grep", {"pattern": "refund", "path": "{real}/tests"}, True),
    ("Grep", {"pattern": "refund", "path": "{real}/.."}, True),   # would descend into the hidden repo
    ("Glob", {"pattern": "{real}/tests/golden/**"}, True),
    ("Glob", {"pattern": "../**/case_*"}, True),
    ("Read", {"file_path": "{real}/.venv/lib/x.py"}, False),
    ("Read", {"file_path": "CLAUDE.md"}, False),
    ("Grep", {"pattern": "/abs/looking/regex"}, False),
    ("Glob", {"pattern": "tests/**"}, False),
])
def test_hidden_root(tool: str, tool_input: dict, denied: bool, tmp_path: Path,
                     monkeypatch: pytest.MonkeyPatch) -> None:
    real, ws = tmp_path / "real", tmp_path / "ws"
    real.mkdir()
    ws.mkdir()
    monkeypatch.setenv(hooks.HIDDEN_ROOT_ENV, str(real))
    filled = {k: v.replace("{real}", str(real)) for k, v in tool_input.items()}
    assert bool(check_read(tool, filled, str(ws))) is denied
    data = {"tool_name": tool, "tool_input": filled, "cwd": str(ws)}
    assert _decision(asyncio.run(hooks.enforce_hidden_root(data, None, None))) == ("deny" if denied else None)


def _denied_writes(stage: str, program: str | None) -> set[str]:
    fs = sandbox_for_stage(stage, program)["filesystem"]
    return {Path(p).relative_to(REPO_ROOT).as_posix() for p in fs["denyWrite"]}


def test_sandbox_by_stage() -> None:
    for stage in ("map", "characterize", "migrate"):
        assert {"third_party", "tests/test_golden.py", "src/legacylift/files.py"} <= _denied_writes(stage, "CBACT04C")
    assert {"migrated", "tests", "src/legacylift"} <= _denied_writes("map", None)
    characterize = _denied_writes("characterize", "CBACT04C")
    assert "migrated" in characterize
    assert not {"tests", "src/legacylift"} & characterize  # it captures goldens and may add stubs
    migrate = _denied_writes("migrate", "CBACT04C")
    assert {"tests", "src/legacylift", "migrated/cbtrn03c.py"} <= migrate
    assert not {"migrated", "migrated/cbact04c.py"} & migrate
    assert "migrated" in _denied_writes("migrate", "CBTRN03C")


def test_sandbox_is_strict_and_hides_the_real_repo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(hooks.HIDDEN_ROOT_ENV, str(tmp_path))
    box = sandbox_for_stage("migrate", "CBACT04C")
    assert box["enabled"] and box["failIfUnavailable"] and not box["allowUnsandboxedCommands"]
    root = str(tmp_path.resolve())
    assert box["filesystem"]["denyRead"] == [root]
    assert box["filesystem"]["allowRead"] == [f"{root}/.venv"]
    assert root in box["filesystem"]["denyWrite"]
