"""Eval harness: run the migrate stage under a config N times and score it on cases the agent never saw.

    python -m evals.run --program CBACT04C --config sonnet_skills_hook --repeats 3
    python -m evals.run --program CBACT04C --config sonnet_skills_hook --resume   # only the missing runs
    python -m evals.run --table          # rebuild evals/results/summary.md from all result files

Config keys (evals/configs/*.yaml):
    model          migration model
    use_skills     false → Skills hidden and left out of the workspace, prompt from no_skill_prompt
    use_hook       false → no tests-first gate (integrity guards stay on)
    max_turns, max_budget_usd
    map_model      optional: run the map stage with this model first, in every repeat
    no_skill_prompt  format fields: {program}, {program_lower}

How a repeat works (your checkout is never changed, apart from evals/results/):
    1. Build a temporary workspace with only what the agent may see: the COBOL, the library, the map and
       the program's visible cases (evals/visible_cases.yaml). Held-back cases, FINDINGS.md, finished
       migrations, case generators and git history are left out, and the agent can't read this checkout.
    2. Run the agent there.
    3. Copy only its migrated/ folder into a second, clean workspace that has every case, and score it
       there. Changes the agent made to tests or the library can't affect the score.

A run cut off by an API error (no credit, outage) says nothing about the agent, so it is recorded but left
out of the averages. A run that hits its own turn or cost limit does count.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

from legacylift.agent import MAP_PROMPT, RUNS_LOG  # importing it also loads .env
from legacylift.hooks import HIDDEN_ROOT_ENV, REPO_ROOT

CONFIGS = Path(__file__).parent / "configs"
RESULTS = Path(__file__).parent / "results"
VISIBLE_CASES = Path(__file__).parent / "visible_cases.yaml"
METRICS = ("unseen_pass_rate", "visible_pass_rate", "turns", "cost_usd", "wall_s", "hook_blocks")
IGNORE = shutil.ignore_patterns("__pycache__", ".git", ".DS_Store", ".cc-writes")


def visible_cases(program: str) -> set[str]:
    """The program's visible cases. An error if none exist, or if none are left to score on."""
    names = set((yaml.safe_load(VISIBLE_CASES.read_text()) or {}).get(program) or [])
    have = {d.name for d in (REPO_ROOT / "tests" / "golden" / program).glob("case_*")}
    if not names or names - have:
        raise SystemExit(f"{VISIBLE_CASES.name}: {program} needs a list of existing cases (have {sorted(have)})")
    if not have - names:
        raise SystemExit(f"{program}: every case is visible, so there is nothing unseen to score on")
    return names


def copy_in(rel: str, ws: Path) -> None:
    src, dst = REPO_ROOT / rel, ws / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, dst, ignore=IGNORE)
    elif src.exists():
        shutil.copy2(src, dst)


def build_workspace(ws: Path, program: str, cases: set[str] | None, *, for_agent: bool,
                    use_skills: bool = True, with_map: bool = True) -> None:
    """Fill ``ws`` from an explicit list, so a new file in the repo stays hidden until it is added here.

    ``cases``: golden cases to include; None means all of them.
    """
    # The COBOL source is there for scoring too: migrated code may read copybook layouts at run time.
    for rel in ("pyproject.toml", "src/legacylift", "tests/test_golden.py", "third_party/carddemo/app"):
        copy_in(rel, ws)
    for d in sorted((REPO_ROOT / "tests" / "golden" / program).glob("case_*")):
        if cases is None or d.name in cases:
            copy_in(f"tests/golden/{program}/{d.name}", ws)
    (ws / "migrated").mkdir()
    (ws / "migrated" / "__init__.py").touch()
    if for_agent:
        for rel in ("CLAUDE.md", "scripts/check_map.py", "third_party/CARDDEMO_COMMIT"):
            copy_in(rel, ws)
        if use_skills:
            copy_in(".claude/skills", ws)
        (ws / "artifacts" / "map").mkdir(parents=True)
        if with_map:
            for name in ("graph.json", "graph.mmd", "SUMMARY.md"):
                copy_in(f"artifacts/map/{name}", ws)


def workspace_env(ws: Path) -> dict[str, str]:
    """Environment in which python, pytest and ``import legacylift`` all use the workspace's code."""
    return {**os.environ, "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ.get('PATH', '')}",
            "PYTHONPATH": f"{ws / 'src'}{os.pathsep}{ws}", "PYTHONDONTWRITEBYTECODE": "1"}


def run_agent(ws: Path, **stage_args: object) -> dict:
    """Run one stage inside the workspace, with this checkout hidden. Returns the RunRecord as a dict."""
    with tempfile.TemporaryDirectory() as tmp:
        spec, out = Path(tmp) / "spec.json", Path(tmp) / "record.json"
        spec.write_text(json.dumps(stage_args))
        proc = subprocess.run(
            [sys.executable, "-m", "legacylift.agent", "run-json", str(spec), str(out)], cwd=ws,
            env={**workspace_env(ws), HIDDEN_ROOT_ENV: str(REPO_ROOT)},
            capture_output=True, text=True, check=False)
        if not out.exists():
            raise RuntimeError(f"stage failed (exit {proc.returncode}): {proc.stderr[-800:]}")
        rec = json.loads(out.read_text())
    RUNS_LOG.parent.mkdir(parents=True, exist_ok=True)
    with RUNS_LOG.open("a") as f:
        f.write(json.dumps({**rec, "extra": {**rec["extra"], "eval": True}}) + "\n")
    if rec["is_error"] and not rec["cost_usd"]:  # e.g. not logged in: a failed run, not a score of 0
        raise RuntimeError(f"the agent did not run: {rec['extra'].get('result_text') or rec['result']}")
    return rec


def score(program: str, migrated: Path, visible: set[str]) -> dict:
    """Score a migrated/ folder in a clean workspace. Every case counts: skips and errors are failures."""
    with tempfile.TemporaryDirectory() as tmp:
        ws, xml = Path(tmp).resolve() / "score", Path(tmp).resolve() / "junit.xml"
        build_workspace(ws, program, None, for_agent=False)
        shutil.copytree(migrated, ws / "migrated", ignore=IGNORE, dirs_exist_ok=True)
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "tests/test_golden.py", "-k", program,
             "-q", "--tb=no", "-p", "no:cacheprovider", f"--junitxml={xml}"],
            cwd=ws, env=workspace_env(ws), capture_output=True, text=True, check=False)
        cases = {}
        for case in ET.parse(xml).iter("testcase") if xml.exists() else ():
            name = str(case.get("name")).split("[")[-1].rstrip("]").removeprefix(f"{program}-")
            kinds = {child.tag for child in case}
            cases[name] = next((k for k in ("error", "failure", "skipped") if k in kinds), "passed")

    def rate(names: set[str]) -> float:  # a case missing from the report counts as failed
        return sum(cases.get(n) == "passed" for n in names) / len(names)

    unseen = {d.name for d in (REPO_ROOT / "tests" / "golden" / program).glob("case_*")} - visible

    return {"cases": cases, "pytest_exit": proc.returncode,
            "visible_pass_rate": rate(visible), "unseen_pass_rate": rate(unseen)}


def one_run(program: str, cfg: dict, keep_code: Path | None = None) -> dict:
    visible = visible_cases(program)
    use_skills, map_model = cfg.get("use_skills", True), cfg.get("map_model")
    if not map_model and not (REPO_ROOT / "artifacts" / "map" / "graph.json").exists():
        raise SystemExit("artifacts/map/graph.json missing: run `legacy-lift map` first, or set map_model.")
    prompt = cfg.get("prompt", f"Use the migrate-module skill for {program}.")
    if not use_skills:
        prompt = cfg["no_skill_prompt"].format(program=program, program_lower=program.lower())
    budget = cfg.get("max_budget_usd", 5.0)

    out: dict = {}
    with tempfile.TemporaryDirectory(prefix="legacylift-eval-") as tmp:
        ws = Path(tmp).resolve() / "repo"
        build_workspace(ws, program, visible, for_agent=True, use_skills=use_skills, with_map=not map_model)
        if map_model:
            m = run_agent(ws, stage="map", prompt=MAP_PROMPT, program=None, model=map_model,
                          max_turns=cfg.get("map_max_turns", 40), max_budget_usd=budget)
            out["map"] = {"model": map_model, **{k: m[k] for k in ("turns", "cost_usd", "wall_s", "result")},
                          "graph_written": (ws / "artifacts" / "map" / "graph.json").exists()}
        rec = run_agent(ws, stage="migrate", prompt=prompt, program=program, model=cfg["model"],
                        max_turns=cfg.get("max_turns", 80), use_hook=cfg.get("use_hook", True),
                        use_skills=use_skills, max_budget_usd=budget)
        tests = score(program, ws / "migrated", visible)
        if keep_code:
            shutil.copytree(ws / "migrated", keep_code, ignore=IGNORE, dirs_exist_ok=True)

    map_out = out.get("map") or {}
    out.update({k: rec[k] for k in ("session_id", "result", "is_error", "turns", "hook_blocks")})
    out.update({
        "migrate_cost_usd": rec["cost_usd"],
        "cost_usd": None if rec["cost_usd"] is None else round(rec["cost_usd"] + (map_out.get("cost_usd") or 0), 4),
        "wall_s": round(rec["wall_s"] + map_out.get("wall_s", 0.0), 1),
        "tests": tests,
        "visible_pass_rate": tests["visible_pass_rate"],
        "unseen_pass_rate": tests["unseen_pass_rate"],
    })
    if rec["extra"]:
        out["extra"] = rec["extra"]
    return out


def completed(run: dict) -> bool:
    """False if the harness or the API failed. The SDK reports an API error as is_error with result
    "success"; the agent's own limits have results such as "error_max_turns"."""
    return "error" not in run and not (run.get("is_error") and run.get("result") == "success")


def summarize(all_runs: list[dict]) -> dict:
    runs = [r for r in all_runs if completed(r)]
    out: dict = {"runs": len(runs), "cut_off_runs": len(all_runs) - len(runs)}
    for k in METRICS:
        vals = [r[k] for r in runs if r.get(k) is not None]
        if vals:
            out[k] = {"mean": round(statistics.mean(vals), 3), "min": min(vals), "max": max(vals)}
    return out


def write_table() -> Path:
    """evals/results/summary.md: one row per program × config, mean (min–max)."""
    def cell(s: dict, k: str, fmt: str) -> str:
        if k not in s:
            return "–"
        m = s[k]
        return f"{fmt.format(m['mean'])} ({fmt.format(m['min'])}–{fmt.format(m['max'])})"

    header = ("Program", "Config", "Runs (cut off)", "Unseen cases", "Visible cases", "Turns", "Cost (USD)",
              "Wall (s)", "Hook blocks")
    rows = ["| " + " | ".join(header) + " |",
            "|---|---|---|---|---|---|---|---|---|"]
    for f in sorted(RESULTS.glob("*__*.json")):
        r = json.loads(f.read_text())
        s = summarize(r["runs"])
        rows.append(f"| {r['program']} | {r['config']} | {s['runs']} ({s['cut_off_runs']}) | "
                    f"{cell(s, 'unseen_pass_rate', '{:.0%}')} | {cell(s, 'visible_pass_rate', '{:.0%}')} | "
                    f"{cell(s, 'turns', '{:.0f}')} | {cell(s, 'cost_usd', '{:.2f}')} | "
                    f"{cell(s, 'wall_s', '{:.0f}')} | {cell(s, 'hook_blocks', '{:.0f}')} |")
    out = RESULTS / "summary.md"
    out.write_text("\n".join(rows) + "\n")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--program")
    ap.add_argument("--config")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--resume", action="store_true",
                    help="keep completed runs from the last result file and run only the missing ones")
    ap.add_argument("--table", action="store_true", help="only rebuild summary.md")
    a = ap.parse_args()
    RESULTS.mkdir(exist_ok=True)
    if a.table:
        print(write_table())
        return
    if not (a.program and a.config):
        ap.error("--program and --config are required (or use --table)")

    program = a.program.upper()
    cfg = yaml.safe_load((CONFIGS / f"{a.config}.yaml").read_text())
    visible_cases(program)  # fail before spending anything
    result_file = RESULTS / f"{program}__{a.config}.json"
    code = RESULTS / "code" / f"{program}__{a.config}"  # each attempt's code, git-ignored
    runs = []
    if a.resume and result_file.exists():
        old = json.loads(result_file.read_text())
        if old["config_values"] != cfg:
            raise SystemExit(f"{a.config} has changed since its last run, so old and new runs can't be mixed")
        runs = [r for r in old["runs"] if completed(r)]
    else:
        shutil.rmtree(code, ignore_errors=True)
    for i in range(len(runs), a.repeats):
        try:
            keep = code / f"run_{i + 1}"
            shutil.rmtree(keep, ignore_errors=True)  # left by a cut-off run
            runs.append(one_run(program, cfg, keep_code=keep))
        except SystemExit:
            raise
        except Exception as e:  # noqa: BLE001 -- keep earlier repeats; record the failure
            runs.append({"error": f"{type(e).__name__}: {e}"})
        print(f"repeat {i + 1}/{a.repeats}: {json.dumps(runs[-1])[:300]}")
    result = {"program": program, "config": a.config, "config_values": cfg,
              "runs": runs, "summary": summarize(runs)}
    result_file.write_text(json.dumps(result, indent=2))
    print(json.dumps(result["summary"], indent=2))
    print(write_table())


if __name__ == "__main__":
    main()
