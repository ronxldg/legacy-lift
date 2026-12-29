"""Helpers for reading fixed-format COBOL source text."""

from __future__ import annotations


def code_text(src_text: str) -> str:
    """Program text of a fixed-format source: columns 8-72 of non-comment lines.

    Skips comment (*), page-eject (/) and debugging (D) lines, drops the sequence area
    (1-6) and identification area (73-80), and strips *> floating comments.
    """
    out = []
    for line in src_text.splitlines():
        if len(line) < 7:
            continue
        if line[6] in "*/dD":
            continue
        area = line[7:72]
        out.append(area.split("*>", 1)[0])
    return "\n".join(out)
