"""Generate migrated/records/<copybook>.py dataclasses from COBOL copybooks.

Usage: python scripts/gen_records.py CVACT01Y CVACT03Y ...
"""

from __future__ import annotations

import sys
from pathlib import Path

from legacylift.copybook import Field, parse_copybook, record_length

ROOT = Path(__file__).resolve().parent.parent
CPY = ROOT / "third_party/carddemo/app/cpy"
OUT = ROOT / "migrated/records"


def attr(name: str) -> str:
    return name.lower().replace("-", "_")


def render(copybook: str, layout: list[Field]) -> str:
    cls = "".join(p.capitalize() for p in copybook.lower().split("_"))
    named = [f for f in layout if f.name != "FILLER"]
    lines = [
        f'"""Record layout generated from {copybook}.cpy by scripts/gen_records.py. Do not edit."""',
        "",
        "from __future__ import annotations",
        "",
        "from dataclasses import dataclass, field",
        "from decimal import Decimal",
        "",
        "from legacylift.copybook import decode_zoned, encode_zoned",
        "",
        f"RECORD_LENGTH = {record_length(layout)}",
        "",
        "",
        "@dataclass",
        f"class {cls}:",
    ]
    for f in named:
        if f.kind == "alnum":
            lines.append(f"    {attr(f.name)}: str = {' ' * 0}{' ' * f.length!r}")
        else:
            lines.append(f"    {attr(f.name)}: Decimal = Decimal(0)")
    lines += [
        '    _raw: bytes = field(default=b" " * RECORD_LENGTH, repr=False)',
        "",
        "    @classmethod",
        f"    def from_bytes(cls, raw: bytes) -> {cls}:",
        "        return cls(",
    ]
    for f in named:
        sl = f"raw[{f.offset}:{f.offset + f.length}]"
        if f.kind == "alnum":
            lines.append(f'            {attr(f.name)}={sl}.decode("latin-1"),')
        else:
            lines.append(f"            {attr(f.name)}=decode_zoned({sl}, {f.dec_digits}, {f.signed}),")
    lines += [
        "            _raw=bytes(raw),",
        "        )",
        "",
        "    def to_bytes(self) -> bytes:",
        "        buf = bytearray(self._raw)  # FILLER bytes keep what was read",
    ]
    for f in named:
        if f.kind == "alnum":
            enc = f'self.{attr(f.name)}.encode("latin-1")[:{f.length}].ljust({f.length})'
        else:
            enc = f"encode_zoned(self.{attr(f.name)}, {f.int_digits}, {f.dec_digits}, {f.signed})"
        lines.append(f"        buf[{f.offset}:{f.offset + f.length}] = {enc}")
    lines += ["        return bytes(buf)", ""]
    return "\n".join(lines)


def main(names: list[str]) -> None:
    for n in names:
        layout = parse_copybook((CPY / f"{n}.cpy").read_text())
        (OUT / f"{n.lower()}.py").write_text(render(n, layout))


if __name__ == "__main__":
    main(sys.argv[1:])
