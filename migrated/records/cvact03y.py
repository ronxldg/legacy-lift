"""Record layout generated from CVACT03Y.cpy by scripts/gen_records.py. Do not edit."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from legacylift.copybook import decode_zoned, encode_zoned

RECORD_LENGTH = 50


@dataclass
class Cvact03y:
    xref_card_num: str = "                "
    xref_cust_id: Decimal = Decimal(0)
    xref_acct_id: Decimal = Decimal(0)
    _raw: bytes = field(default=b" " * RECORD_LENGTH, repr=False)

    @classmethod
    def from_bytes(cls, raw: bytes) -> Cvact03y:
        return cls(
            xref_card_num=raw[0:16].decode("latin-1"),
            xref_cust_id=decode_zoned(raw[16:25], 0, False),
            xref_acct_id=decode_zoned(raw[25:36], 0, False),
            _raw=bytes(raw),
        )

    def to_bytes(self) -> bytes:
        buf = bytearray(self._raw)  # FILLER bytes keep what was read
        buf[0:16] = self.xref_card_num.encode("latin-1")[:16].ljust(16)
        buf[16:25] = encode_zoned(self.xref_cust_id, 9, 0, False)
        buf[25:36] = encode_zoned(self.xref_acct_id, 11, 0, False)
        return bytes(buf)
