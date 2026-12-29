"""Refresh the per-program facts in artifacts/map/graph.json from source (COPY, CALL, files, modes).

Written by the map agent on its second run. It shares its parser with check_map.py, so that check
passing afterwards proves nothing new; the independent comparison was the first run (7 differences,
all errors in the map).
"""

from __future__ import annotations

import json
import re

from legacylift.cobol_runner import APP_DIR, called_programs, file_dds
from legacylift.cobol_source import code_text
from legacylift.hooks import REPO_ROOT

GRAPH = REPO_ROOT / "artifacts" / "map" / "graph.json"
COPY_RE = re.compile(r"\bCOPY\s+['\"]?([A-Z0-9@#$-]+)", re.IGNORECASE)


def main() -> None:
    graph = json.loads(GRAPH.read_text())
    srcs = {p.stem.upper(): p for p in (APP_DIR / "cbl").iterdir() if p.suffix.lower() == ".cbl"}
    for prog in graph["programs"]:
        src = srcs.get(prog["id"].upper())
        if not src:
            continue
        text = src.read_text(errors="replace")
        code = code_text(text)
        prog["copybooks"] = sorted({c.upper() for c in COPY_RE.findall(code)})
        prog["calls"] = sorted(called_programs(text))
        if prog["kind"] == "batch":
            prog["files"] = [
                {"dd": dd, "org": d["org"], "access": next(iter(re.findall(
                    r"ACCESS\s+(?:MODE\s+)?(?:IS\s+)?(\w+)", code_select(code, d["select"]), re.IGNORECASE)), None),
                 "mode": d["modes"] or None}
                for dd, d in file_dds(text).items()
            ]
    GRAPH.write_text(json.dumps(graph, indent=2) + "\n")


def code_select(code: str, select: str) -> str:
    m = re.search(rf"SELECT\s+{re.escape(select)}\b.*?\.\s", code, re.IGNORECASE | re.DOTALL)
    return m.group(0) if m else ""


if __name__ == "__main__":
    main()
