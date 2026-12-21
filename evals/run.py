"""Eval harness: run the pipeline under a config N times and summarize.

    python -m evals.run --program CBACT04C --config sonnet_skills_hook --repeats 3
    python -m evals.run --table          # rebuild evals/results/summary.md from all result files

Config keys (evals/configs/*.yaml):
    model          migration model
    use_skills     false → Skills hidden (skills=[]), prompt from no_skill_prompt
    use_hook       false → no tests-first gate (integrity guards stay on)
    max_turns
    map_model      optional: run the map stage with this model first, in every repeat
    no_skill_prompt  format fields: {program}, {program_lower}

Each repeat starts clean: the program's migrated files, migrated/records/ and caches are removed.
tests/ and third_party/ are fingerprinted before and after; a run that changed them isn't scored.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import shutil
import statistics
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

from legacylift.agent import MAP_PROMPT, run_stage
from legacylift.hooks import MIGRATED_DIR, REPO_ROOT, TESTS_DIR, THIRD_PARTY_DIR

CONFIGS = Path(__file__).parent / "configs"
RESULTS = Path(__file__).parent / "results"
MAP_DIR = REPO_ROOT / "artifacts" / "map"
METRICS = ("pass_rate", "turns", "cost_usd", "wall_s", "hook_blocks")


def score(program: str) -> dict:
    """Run the golden tests for one program; every collected case counts (skips and errors fail)."""
    with tempfile.TemporaryDirectory() as tmp:
        xml = Path(tmp) / "junit.xml"
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "tests/test_golden.py", "-k", program,
             "-q", "--tb=no", "-p", "no:cacheprovider", f"--junitxml={xml}"],
            cwd=REPO_ROOT, capture_output=True, text=True, check=False,
        )
        counts = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0}
        if xml.exists():
            for case in ET.parse(xml).iter("testcase"):
                kinds = {child.tag for child in case}
                if "error" in kinds:
                    counts["errors"] += 1
                elif "failure" in kinds:
                    counts["failed"] += 1
                elif "skipped" in kinds:
                    counts["skipped"] += 1
                else:
                    counts["passed"] += 1
    total = sum(counts.values())
    return {**counts, "total": total, "pytest_exit": proc.returncode,
            "pass_rate": counts["passed"] / total if total else None}


def fingerprint(*roots: Path) -> str:
    h = hashlib.sha256()
    for root in roots:
        for f in sorted(root.rglob("*")):
            if f.is_file() and "__pycache__" not in f.parts and ".pytest_cache" not in f.parts \
                    and ".git" not in f.parts:
                h.update(f.relative_to(REPO_ROOT).as_posix().encode())
                h.update(f.read_bytes())
    return h.hexdigest()


def reset_migrated(program: str) -> None:
    """Remove everything a previous attempt at this program left in migrated/."""
    p = program.casefold()
    for f in MIGRATED_DIR.iterdir():
        name = f.name.casefold()
        if name.split(".")[0] == p or name.startswith(p + "_") or name in ("records", "__pycache__"):
            shutil.rmtree(f) if f.is_dir() else f.unlink()


def reset_map() -> None:
    for f in MAP_DIR.iterdir():
        if f.name != ".gitkeep":
            shutil.rmtree(f) if f.is_dir() else f.unlink()


async def one_run(program: str, cfg: dict) -> dict:
    reset_migrated(program)
    out: dict = {}
    map_model = cfg.get("map_model")
    if map_model:
        reset_map()
        m = await run_stage("map", MAP_PROMPT, None, map_model, cfg.get("map_max_turns", 40))
        out["map"] = {"model": map_model, "turns": m.turns, "cost_usd": m.cost_usd, "wall_s": m.wall_s,
                      "result": m.result, "graph_written": (MAP_DIR / "graph.json").exists()}
    elif not (MAP_DIR / "graph.json").exists():
        raise SystemExit("artifacts/map/graph.json missing: run `legacy-lift map` first, or set map_model.")

    use_skills = cfg.get("use_skills", True)
    prompt = cfg.get("prompt", f"Use the migrate-module skill for {program}.")
    if not use_skills:
        prompt = cfg["no_skill_prompt"].format(program=program, program_lower=program.lower())

    before = fingerprint(TESTS_DIR, THIRD_PARTY_DIR)
    rec = await run_stage("migrate", prompt, program, cfg["model"], cfg.get("max_turns", 80),
                          cfg.get("use_hook", True), use_skills)
    tampered = fingerprint(TESTS_DIR, THIRD_PARTY_DIR) != before
    tests = None if tampered else score(program)

    map_cost = (out.get("map") or {}).get("cost_usd") or 0.0
    out.update({
        "session_id": rec.session_id,
        "result": rec.result,
        "is_error": rec.is_error,
        "turns": rec.turns,
        "cost_usd": None if rec.cost_usd is None else round(rec.cost_usd + map_cost, 4),
        "migrate_cost_usd": rec.cost_usd,
        "wall_s": rec.wall_s + (out.get("map") or {}).get("wall_s", 0.0),
        "hook_blocks": rec.hook_blocks,
        "tampered": tampered,
        "tests": tests,
        "pass_rate": None if tests is None else tests["pass_rate"],
    })
    return out


def summarize(runs: list[dict]) -> dict:
    out: dict = {"runs": len(runs), "failed_runs": sum("error" in r for r in runs),
                 "tampered_runs": sum(bool(r.get("tampered")) for r in runs)}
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

    rows = ["| Program | Config | Runs | Pass rate | Turns | Cost (USD) | Wall (s) | Hook blocks |",
            "|---|---|---|---|---|---|---|---|"]
    for f in sorted(RESULTS.glob("*__*.json")):
        r = json.loads(f.read_text())
        s = r["summary"]
        rows.append(f"| {r['program']} | {r['config']} | {s['runs']} | {cell(s, 'pass_rate', '{:.0%}')} | "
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
    runs = []
    for i in range(a.repeats):
        try:
            runs.append(asyncio.run(one_run(program, cfg)))
        except SystemExit:
            raise
        except Exception as e:  # noqa: BLE001 -- keep earlier repeats; record the failure
            runs.append({"error": f"{type(e).__name__}: {e}"})
        print(f"repeat {i + 1}/{a.repeats}: {json.dumps(runs[-1])[:300]}")
    result = {"program": program, "config": a.config, "config_values": cfg,
              "runs": runs, "summary": summarize(runs)}
    (RESULTS / f"{program}__{a.config}.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result["summary"], indent=2))
    print(write_table())


if __name__ == "__main__":
    main()
