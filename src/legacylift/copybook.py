"""Parse COBOL record layouts (copybooks or FD entries) and decode records.

    layout = parse_copybook(Path("third_party/carddemo/app/cpy/CVACT01Y.cpy").read_text())
    record_length(layout)                      # 300
    parse_record(raw_bytes, layout)            # {"ACCT-ID": Decimal("1"), ...}

Supported: level numbers 01-49, FILLER (named or implicit), PIC X/A/9/S/V/P and edited
characters, USAGE DISPLAY / COMP / BINARY / COMP-4 / COMP-5 / COMP-3 / PACKED-DECIMAL /
COMP-1 / COMP-2, fixed OCCURS (on fields and groups), REDEFINES. 66/77/88 levels are skipped.

Signed DISPLAY ("zoned") numbers in CardDemo's ASCII data use the IBM overpunch convention in
the last byte: '{' 'A'-'I' = +0..+9, '}' 'J'-'R' = -0..-9 (plain digits read as unsigned).
That's also what GnuCOBOL writes when compiled with -fsign=EBCDIC, which cobol_runner uses.

Why a hand-written parser: the layouts in CardDemo are simple, the parser is ~150 lines with no
dependency, and we control exactly how sizes match GnuCOBOL -std=ibm (binary 2/4/8 bytes).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal

from legacylift.cobol_source import code_text


@dataclass
class Field:
    name: str
    offset: int
    length: int
    kind: str  # "alnum" | "zoned" | "comp3" | "binary" | "float"
    int_digits: int = 0
    dec_digits: int = 0
    signed: bool = False


@dataclass
class _Item:
    level: int
    name: str
    pic: str | None = None
    usage: str = "DISPLAY"
    occurs: int = 1
    redefines: str | None = None
    children: list[_Item] = field(default_factory=list)


_ENTRY_RE = re.compile(r"^(\d{1,2})\s*(.*)$", re.DOTALL)
_PIC_RE = re.compile(r"\bPIC(?:TURE)?\s+(?:IS\s+)?(\S+)", re.IGNORECASE)
_OCCURS_RE = re.compile(r"\bOCCURS\s+(\d+)(?:\s+TIMES)?", re.IGNORECASE)
_REDEFINES_RE = re.compile(r"\bREDEFINES\s+([A-Z0-9-]+)", re.IGNORECASE)
_USAGE_RE = re.compile(
    r"\b(?:USAGE\s+(?:IS\s+)?)?(COMP(?:UTATIONAL)?-[12345]|COMP(?:UTATIONAL)?|BINARY|PACKED-DECIMAL)\b",
    re.IGNORECASE,
)
_USAGE_NAMES = {"COMPUTATIONAL": "COMP", "BINARY": "COMP", "COMP-4": "COMP", "COMP-5": "COMP",
                "PACKED-DECIMAL": "COMP-3"}


def _statements(text: str, fixed_format: bool = True) -> list[str]:
    """Data-description entries: program text split at periods that end an entry.

    ``fixed_format=True`` for raw copybook/source text (columns 8-72 are used); False for text
    that is already program text (e.g. from code_text()).
    """
    code = code_text(text) if fixed_format else text
    # Blank out quoted literals so periods inside VALUE '...' don't split entries.
    masked = re.sub(r"'[^']*'|\"[^\"]*\"", lambda m: "'" + "x" * (len(m.group()) - 2) + "'", code)
    parts, start = [], 0
    for m in re.finditer(r"\.(?=\s|$)", masked):
        parts.append(" ".join(code[start:m.start()].split()))
        start = m.end()
    return [p for p in parts if p]


def _parse_entry(stmt: str) -> _Item | None:
    m = _ENTRY_RE.match(stmt)
    if not m:
        return None
    level, rest = int(m.group(1)), m.group(2)
    if level in (66, 77, 88):
        return None
    tokens = rest.split()
    name = "FILLER"
    if tokens and tokens[0].upper() not in ("PIC", "PICTURE", "REDEFINES", "OCCURS", "USAGE", "VALUE",
                                            "COMP", "COMP-3", "BINARY", "PACKED-DECIMAL"):
        name = tokens[0].upper()
    pic = _PIC_RE.search(rest)
    occ = _OCCURS_RE.search(rest)
    red = _REDEFINES_RE.search(rest)
    use = _USAGE_RE.search(rest)
    usage = "DISPLAY"
    if use:
        u = use.group(1).upper().replace("COMPUTATIONAL", "COMP")
        usage = _USAGE_NAMES.get(u, u)
    return _Item(level, name, pic.group(1).upper() if pic else None, usage,
                 int(occ.group(1)) if occ else 1, red.group(1).upper() if red else None)


def _expand_pic(pic: str) -> str:
    return re.sub(r"(.)\((\d+)\)", lambda m: m.group(1) * int(m.group(2)), pic)


def _pic_info(pic: str, usage: str) -> tuple[int, str, int, int, bool]:
    """(byte length, kind, integer digits, decimal digits, signed) for an elementary item."""
    p = _expand_pic(pic)
    signed = p.startswith("S")
    body = p.lstrip("S")
    if set(body) <= set("9VP") and "9" in body:
        int_part, _, dec_part = body.partition("V")
        ints, decs = int_part.count("9"), dec_part.count("9")
        digits = ints + decs
        if usage == "COMP-3":
            return digits // 2 + 1, "comp3", ints, decs, signed
        if usage == "COMP":
            size = 2 if digits <= 4 else 4 if digits <= 9 else 8
            return size, "binary", ints, decs, signed
        return digits, "zoned", ints, decs, signed
    if usage == "COMP-1":
        return 4, "float", 0, 0, True
    if usage == "COMP-2":
        return 8, "float", 0, 0, True
    # Alphanumeric or numeric-edited: every character except S/V/P takes one byte (CR/DB are 2 chars).
    return sum(1 for c in body if c not in "VP"), "alnum", 0, 0, False


def _build_tree(stmts: list[str]) -> list[_Item]:
    roots: list[_Item] = []
    stack: list[_Item] = []
    for s in stmts:
        item = _parse_entry(s)
        if item is None:
            continue
        while stack and stack[-1].level >= item.level:
            stack.pop()
        (stack[-1].children if stack else roots).append(item)
        stack.append(item)
    return roots


def _size(item: _Item) -> int:
    if item.pic:
        one = _pic_info(item.pic, item.usage)[0]
    elif item.usage in ("COMP-1", "COMP-2") and not item.children:
        one = 4 if item.usage == "COMP-1" else 8
    else:
        one, end = 0, 0
        for child in item.children:
            if child.redefines:
                continue  # overlays an earlier sibling; doesn't extend the group
            end += _size(child)
        one = end
    return one * item.occurs


def _layout(items: list[_Item], offset: int, prefix: str, out: list[Field]) -> int:
    starts: dict[str, int] = {}
    pos = offset
    for item in items:
        start = starts.get(item.redefines, pos) if item.redefines else pos
        starts[item.name] = start
        one = _size(item) // item.occurs if item.occurs else 0
        for i in range(item.occurs):
            name = f"{prefix}{item.name}" + (f"({i + 1})" if item.occurs > 1 else "")
            base = start + i * one
            if item.pic or not item.children:
                if item.pic:
                    length, kind, ints, decs, signed = _pic_info(item.pic, item.usage)
                    out.append(Field(name, base, length, kind, ints, decs, signed))
            else:
                _layout(item.children, base, f"{name}." if item.occurs > 1 else prefix, out)
        if not item.redefines:
            pos = start + _size(item)
    return pos


def parse_copybook(text: str, fixed_format: bool = True) -> list[Field]:
    """Elementary fields of the first 01-level record in ``text`` (a copybook or an FD body).

    Field names are the COBOL names; fields inside an OCCURS get ``NAME(i)``; inside an
    occurring group, ``GROUP(i).NAME``. FILLER fields are kept (named FILLER) so offsets add up.
    """
    roots = _build_tree(_statements(text, fixed_format))
    if not roots:
        raise ValueError("no data description entries found")
    out: list[Field] = []
    _layout([roots[0]], 0, "", out)
    return out


def record_length(layout: list[Field]) -> int:
    return max((f.offset + f.length for f in layout), default=0)


def records_length(text: str, fixed_format: bool = True) -> int:
    """Longest 01-level record in ``text`` (an FD can describe several records)."""
    roots = _build_tree(_statements(text, fixed_format))
    return max((_size(r) for r in roots), default=0)


# ---------------------------------------------------------------------------- decoding

_POS = {**{c: d for d, c in enumerate("{ABCDEFGHI")}, **{str(d): d for d in range(10)}}
_NEG = {c: d for d, c in enumerate("}JKLMNOPQR")}


def decode_zoned(raw: bytes, dec_digits: int, signed: bool) -> Decimal:
    """IBM-overpunch zoned decimal, as in CardDemo's ASCII data and GnuCOBOL -fsign=EBCDIC."""
    s = raw.decode("latin-1")
    if not s:
        return Decimal(0)
    last = s[-1]
    if last in _NEG:
        digits, negative = s[:-1] + str(_NEG[last]), True
    elif last in _POS:
        digits, negative = s[:-1] + str(_POS[last]), False
    else:
        raise ValueError(f"bad zoned sign byte {last!r} in {s!r}")
    if not digits.isdigit():
        raise ValueError(f"non-numeric zoned field {s!r}")
    v = Decimal(digits).scaleb(-dec_digits)
    return v.copy_negate() if (negative and signed) else v  # unary minus would lose -0


def encode_zoned(value: Decimal, int_digits: int, dec_digits: int, signed: bool) -> bytes:
    """Inverse of decode_zoned: how GnuCOBOL -std=ibm -fsign=EBCDIC stores a DISPLAY number."""
    q = abs(Decimal(value)).scaleb(dec_digits).to_integral_value(rounding="ROUND_DOWN")
    digits = str(int(q) % 10 ** (int_digits + dec_digits)).zfill(int_digits + dec_digits)
    if not signed:
        return digits.encode()
    last = int(digits[-1])
    sign_char = ("}JKLMNOPQR" if value < 0 or (value == 0 and Decimal(value).is_signed())
                 else "{ABCDEFGHI")[last]
    return (digits[:-1] + sign_char).encode()


def decode_comp3(raw: bytes, dec_digits: int) -> Decimal:
    nibbles = "".join(f"{b:02x}" for b in raw)
    digits, sign = nibbles[:-1], nibbles[-1]
    v = Decimal(int(digits)).scaleb(-dec_digits)
    return v.copy_negate() if sign in "bd" else v


def parse_record(raw: bytes, layout: list[Field]) -> dict:
    """Decode one record: str for alnum fields, Decimal for numeric ones."""
    out: dict = {}
    for f in layout:
        chunk = raw[f.offset:f.offset + f.length]
        if f.kind == "alnum":
            out[f.name] = chunk.decode("latin-1")
        elif f.kind == "zoned":
            out[f.name] = decode_zoned(chunk, f.dec_digits, f.signed)
        elif f.kind == "comp3":
            out[f.name] = decode_comp3(chunk, f.dec_digits)
        elif f.kind == "binary":
            out[f.name] = Decimal(int.from_bytes(chunk, "big", signed=f.signed)).scaleb(-f.dec_digits)
        else:
            out[f.name] = chunk
    return out


def ebcdic_to_ascii_file(src: str, dst: str, layout: list[Field], record_length: int) -> None:
    """Not needed for CardDemo: it ships ASCII data (app/data/ASCII/). Kept for EBCDIC-only estates."""
    raise NotImplementedError("CardDemo provides ASCII data; see cobol_runner import-text")


def set_field(record: bytearray, layout: list[Field], name: str, value: str | int | Decimal) -> None:
    """Overwrite one field in ``record`` with ``value``, encoded like GnuCOBOL would store it.

    Alphanumeric values are space-padded and must fit; zoned numbers must fit their PIC
    (no silent truncation here: this builds test inputs, so a misfit is a mistake).
    """
    f = next((x for x in layout if x.name == name), None)
    if f is None:
        raise KeyError(name)
    if f.kind == "alnum":
        raw = str(value).encode("latin-1")
        if len(raw) > f.length:
            raise ValueError(f"{name}: {value!r} longer than {f.length}")
        raw = raw.ljust(f.length, b" ")
    elif f.kind == "zoned":
        v = Decimal(value)
        if v < 0 and not f.signed:
            raise ValueError(f"{name} is unsigned; got {v}")
        if abs(v) >= Decimal(10) ** f.int_digits or v != v.quantize(Decimal(1).scaleb(-f.dec_digits)):
            raise ValueError(f"{name}: {v} does not fit 9({f.int_digits})V9({f.dec_digits})")
        raw = encode_zoned(v, f.int_digits, f.dec_digits, f.signed)
    else:
        raise NotImplementedError(f"set_field for {f.kind} fields")
    record[f.offset:f.offset + f.length] = raw
