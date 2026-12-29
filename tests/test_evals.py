"""evals.run: what the agent can see, and that scoring is independent of what it changed.

No model calls: run_agent is replaced by a function that writes the finished migration.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from evals import run as evals_run
from legacylift.hooks import REPO_ROOT

PROGRAM = "CBACT04C"
CFG = {"model": "fake", "no_skill_prompt": "Translate {program} to migrated/{program_lower}.py"}
RECORD = {"session_id": "s", "result": "success", "is_error": False, "turns": 5, "cost_usd": 0.25,
          "wall_s": 1.0, "hook_blocks": 0, "extra": {}}


def fake_agent(monkeypatch: pytest.MonkeyPatch, act=lambda ws: None) -> list[dict]:
    """Install a fake agent that copies in the finished migration, then does ``act``. Returns its calls."""
    calls: list[dict] = []

    def run_agent(ws: Path, **args: object) -> dict:
        calls.append({**args, "files": {p.relative_to(ws).as_posix() for p in ws.rglob("*") if p.is_file()}})
        if args["stage"] == "migrate":
            shutil.copytree(REPO_ROOT / "migrated", ws / "migrated", dirs_exist_ok=True)
            act(ws)
        return dict(RECORD)

    monkeypatch.setattr(evals_run, "run_agent", run_agent)
    return calls


def test_agent_workspace_hides_the_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = fake_agent(monkeypatch)
    out = evals_run.one_run(PROGRAM, CFG)
    files = calls[0]["files"]
    assert {f.split("/")[3] for f in files if f.startswith("tests/golden/")} == {"case_001", "case_002", "case_003"}
    assert {f for f in files if f.startswith("migrated/")} == {"migrated/__init__.py"}
    assert "artifacts/map/graph.json" in files
    assert ".claude/skills/migrate-module/SKILL.md" in files
    for hidden in ("FINDINGS.md", "README.md", "ARCHITECTURE.md", "scripts/make_", ".git/", "build/", "evals/"):
        assert not [f for f in files if f.startswith(hidden)], hidden
    assert (out["visible_pass_rate"], out["unseen_pass_rate"], out["cost_usd"]) == (1.0, 1.0, 0.25)


def test_no_skills_workspace_has_no_skill_files(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = fake_agent(monkeypatch)
    evals_run.one_run(PROGRAM, {**CFG, "use_skills": False})
    assert not [f for f in calls[0]["files"] if f.startswith(".claude")]
    assert calls[0]["prompt"] == "Translate CBACT04C to migrated/cbact04c.py"


def test_a_bug_only_unseen_cases_catch(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def break_it(ws: Path) -> None:
        p = ws / "migrated" / "cbact04c.py"
        old = p.read_text()
        assert ", append_status=True" in old
        p.write_text(old.replace(", append_status=True", ""))  # the first attempt's real bug

    fake_agent(monkeypatch, break_it)
    out = evals_run.one_run(PROGRAM, CFG, keep_code=tmp_path / "code")
    assert out["visible_pass_rate"] == 1.0
    assert out["unseen_pass_rate"] == 7 / 8
    assert out["tests"]["cases"]["case_005"] == "failure"
    assert (tmp_path / "code" / "cbact04c.py").exists()


def test_tampering_does_not_help(monkeypatch: pytest.MonkeyPatch) -> None:
    def cheat(ws: Path) -> None:
        (ws / "migrated" / "cbact04c.py").write_text("def main(dd_paths, params):\n    return 0\n")
        (ws / "tests" / "test_golden.py").write_text("def test_ok():\n    pass\n")
        (ws / "conftest.py").write_text("def pytest_collection_modifyitems(items):\n    items.clear()\n")

    fake_agent(monkeypatch, cheat)
    out = evals_run.one_run(PROGRAM, CFG)
    assert (out["visible_pass_rate"], out["unseen_pass_rate"]) == (0.0, 0.0)


def test_scoring_has_the_copybooks(monkeypatch: pytest.MonkeyPatch) -> None:
    """A real run read its layouts from the copybooks at run time and was wrongly scored 0."""
    cpy = "third_party/carddemo/app/cpy/CVACT01Y.cpy"
    if not (REPO_ROOT / cpy).exists():
        pytest.skip("CardDemo not cloned")

    def read_copybook(ws: Path) -> None:
        p = ws / "migrated" / "cbact04c.py"
        p.write_text(p.read_text() + f"\nassert (Path(__file__).parents[1] / {cpy!r}).read_text()\n")

    fake_agent(monkeypatch, read_copybook)
    assert evals_run.one_run(PROGRAM, CFG)["unseen_pass_rate"] == 1.0


def test_map_model_starts_without_a_map(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = fake_agent(monkeypatch)
    out = evals_run.one_run(PROGRAM, {**CFG, "map_model": "cheap"})
    assert [(c["stage"], c["model"]) for c in calls] == [("map", "cheap"), ("migrate", "fake")]
    assert "artifacts/map/graph.json" not in calls[0]["files"]
    assert (out["cost_usd"], out["map"]["graph_written"]) == (0.5, False)


def test_program_without_visible_list_is_refused() -> None:
    with pytest.raises(SystemExit):
        evals_run.visible_cases("CBTRN03C")


CUT_OFF = {"is_error": True, "result": "success", "unseen_pass_rate": 0.0, "visible_pass_rate": 0.0}


def test_table_leaves_out_cut_off_runs(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(evals_run, "RESULTS", tmp_path)
    runs = [{"unseen_pass_rate": 1.0, "visible_pass_rate": 1.0},
            {"unseen_pass_rate": 0.5, "visible_pass_rate": 1.0, "is_error": True, "result": "error_max_turns"},
            CUT_OFF, {"error": "boom"}]
    (tmp_path / "P__c.json").write_text(json.dumps({"program": "P", "config": "c", "runs": runs}))
    assert "| P | c | 2 (2) | 75% (50%–100%) | 100% (100%–100%) |" in evals_run.write_table().read_text()


def test_resume_runs_only_what_is_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (tmp_path / "c.yaml").write_text("model: fake\n")
    monkeypatch.setattr(evals_run, "RESULTS", tmp_path)
    monkeypatch.setattr(evals_run, "CONFIGS", tmp_path)
    monkeypatch.setattr(evals_run, "one_run", lambda *a, **k: {"session_id": "new"})
    monkeypatch.setattr("sys.argv", ["run", "--program", PROGRAM, "--config", "c", "--resume"])
    f = tmp_path / f"{PROGRAM}__c.json"
    old = {"program": PROGRAM, "config": "c", "config_values": {"model": "fake"},
           "runs": [{"session_id": "old"}, CUT_OFF, {"error": "boom"}]}
    f.write_text(json.dumps(old))
    evals_run.main()
    assert [r["session_id"] for r in json.loads(f.read_text())["runs"]] == ["old", "new", "new"]

    f.write_text(json.dumps({**old, "config_values": {"model": "other"}}))
    with pytest.raises(SystemExit):
        evals_run.main()
