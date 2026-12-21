"""Parse COBOL copybooks into record layouts and generate Python dataclasses.

Owner: friend. Day 2. Start simple: level numbers, PIC X/9/S9/V, COMP-3, OCCURS (fixed), FILLER.
Consider an existing parser before writing your own; note the choice in ARCHITECTURE.md.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Field:
    name: str
    offset: int
    length: int
    kind: str  # "alnum" | "zoned" | "comp3" | "binary"
    int_digits: int = 0
    dec_digits: int = 0
    signed: bool = False


def parse_copybook(text: str) -> list[Field]:
    raise NotImplementedError  # TODO


def parse_record(raw: bytes, layout: list[Field]) -> dict:
    raise NotImplementedError  # TODO


def ebcdic_to_ascii_file(src: str, dst: str, layout: list[Field], record_length: int) -> None:
    """Convert alnum fields with cp037 and keep packed fields' values intact (re-encode as zoned or keep binary, matching the GnuCOBOL build)."""
    raise NotImplementedError  # TODO
