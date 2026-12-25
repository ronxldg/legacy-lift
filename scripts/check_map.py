"""Check artifacts/map/graph.json (written by the agent) against facts parsed from the source.

Compares programs, batch/online kind, COPY members, static CALLs, and batch programs' DD names,
organizations and OPEN modes. Exit 1 if anything differs.
"""

from __future__ import annotations

import json
import re
import sys

from legacylift.cobol_runner import APP_DIR, called_programs, file_dds
from legacylift.cobol_source import code_text
from legacylift.hooks import REPO_ROOT

GRAPH = REPO_ROOT / "artifacts" / "map" / "graph.json"


def norm(items: object) -> set[str]:
    return {str(x).upper() for x in (items or [])}


def main() -> int:
    graph = json.loads(GRAPH.read_text())
    got = {p["id"].upper(): p for p in graph["programs"]}
    want = {}
    for src in sorted(p for p in (APP_DIR / "cbl").iterdir() if p.suffix.lower() == ".cbl"):
        text = src.read_text(errors="replace")
        want[src.stem.upper()] = text
    problems = [f"missing program {p}" for p in sorted(set(want) - set(got))]
    extra = sorted(set(got) - set(want))
    if extra:
        print(f"note: {len(extra)} programs from outside app/cbl, not checked: {extra}")
    for pid in sorted(set(want) & set(got)):
        text, g = want[pid], got[pid]
        code = code_text(text)
        kind = "online" if re.search(r"\bEXEC\s+CICS\b", code, re.IGNORECASE) else "batch"
        if g.get("kind") != kind:
            problems.append(f"{pid}: kind {g.get('kind')} != {kind}")
        copies = {c.upper() for c in re.findall(r"\bCOPY\s+['\"]?([A-Z0-9@#$-]+)", code, re.IGNORECASE)}
        if norm(g.get("copybooks")) != copies:
            problems.append(f"{pid}: copybooks differ {sorted(norm(g.get('copybooks')) ^ copies)}")
        missing = called_programs(text) - norm(
            c.get("target") or c.get("id") or c.get("name") if isinstance(c, dict) else c
            for c in g.get("calls") or [])
        if missing:
            problems.append(f"{pid}: static CALLs missing {sorted(missing)}")
        if kind != "batch":
            continue
        dds = file_dds(text)
        files = {f["dd"].upper(): f for f in g.get("files") or [] if f.get("dd")}
        if set(files) != set(dds):
            problems.append(f"{pid}: DDs differ {sorted(set(files) ^ set(dds))}")
        for dd in sorted(set(files) & set(dds)):
            f, d = files[dd], dds[dd]
            if (f.get("org") or "SEQUENTIAL").upper() != d["org"]:
                problems.append(f"{pid}.{dd}: org {f.get('org')} != {d['org']}")
            mode = f.get("mode")
            modes = norm(mode if isinstance(mode, list) else re.findall(r"I-O|[A-Z]+", (mode or "").upper()))
            if modes != set(d["modes"]):
                problems.append(f"{pid}.{dd}: mode {mode} != {d['modes']}")
    print(f"checked {len(set(want) & set(got))} of {len(want)} programs, {len(graph.get('jobs', []))} jobs, "
          f"{len(graph.get('copybooks', []))} copybooks: {len(problems)} problems")
    print("\n".join(problems))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
