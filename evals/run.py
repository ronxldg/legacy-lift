"""Eval harness: run the pipeline under a config N times and summarize.

python -m evals.run --program CBACT04C --config sonnet_skills_hook --repeats 3
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import statistics
import subprocess
from pathlib import Path

import yaml

from legacylift.agent import run_stage
from legacylift.hooks import REPO_ROOT

CONFIGS = Path(__file__).parent / "configs"
RESULTS = Path(__file__).parent / "results"


def pass_rate(program: str) -> float:
    """Run pytest for one program and return the fraction of golden cases passed."""
    out = subprocess.run(
        ["pytest", "tests/test_golden.py", "-k", program, "-q", "--tb=no", "-rA"],
        cwd=REPO_ROOT, capture_output=True, text=True,
    ).stdout
    passed = out.count(" PASSED")
    failed = out.count(" FAILED")
    total = passed + failed
    return passed / total if total else 0.0


async def one_run(program: str, cfg: dict) -> dict:
    migrated = REPO_ROOT / "migrated" / f"{program.lower()}.py"
    if migrated.exists():
        migrated.unlink()  # fresh attempt each run
    prompt = cfg.get("prompt", f"Use the migrate-module skill for {program}.")
    if not cfg.get("use_skills", True):
        prompt = cfg["no_skill_prompt"].format(program=program)
    rec = await run_stage("migrate", prompt, program, cfg["model"], cfg.get("max_turns", 80), cfg.get("use_hook", True))
    return {"turns": rec.turns, "cost_usd": rec.cost_usd, "wall_s": rec.wall_s, "pass_rate": pass_rate(program)}


def summarize(runs: list[dict]) -> dict:
    out = {}
    for k in ("pass_rate", "turns", "cost_usd", "wall_s"):
        vals = [r[k] for r in runs if r[k] is not None]
        if vals:
            out[k] = {"mean": round(statistics.mean(vals), 3), "min": min(vals), "max": max(vals)}
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--program", required=True)
    ap.add_argument("--config", required=True)
    ap.add_argument("--repeats", type=int, default=3)
    a = ap.parse_args()

    cfg = yaml.safe_load((CONFIGS / f"{a.config}.yaml").read_text())
    runs = [asyncio.run(one_run(a.program.upper(), cfg)) for _ in range(a.repeats)]
    result = {"program": a.program.upper(), "config": a.config, "runs": runs, "summary": summarize(runs)}
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"{a.program.upper()}__{a.config}.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
