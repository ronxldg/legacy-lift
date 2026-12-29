"""Record layout generated from CVTRA02Y.cpy by scripts/gen_records.py. Do not edit."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from legacylift.copybook import decode_zoned, encode_zoned

RECORD_LENGTH = 50


@dataclass
class Cvtra02y:
    dis_acct_group_id: str = "          "
    dis_tran_type_cd: str = "  "
    dis_tran_cat_cd: Decimal = Decimal(0)
    dis_int_rate: Decimal = Decimal(0)
    _raw: bytes = field(default=b" " * RECORD_LENGTH, repr=False)

    @classmethod
    def from_bytes(cls, raw: bytes) -> Cvtra02y:
        return cls(
            dis_acct_group_id=raw[0:10].decode("latin-1"),
            dis_tran_type_cd=raw[10:12].decode("latin-1"),
            dis_tran_cat_cd=decode_zoned(raw[12:16], 0, False),
            dis_int_rate=decode_zoned(raw[16:22], 2, True),
            _raw=bytes(raw),
        )

    def to_bytes(self) -> bytes:
        buf = bytearray(self._raw)  # FILLER bytes keep what was read
        buf[0:10] = self.dis_acct_group_id.encode("latin-1")[:10].ljust(10)
        buf[10:12] = self.dis_tran_type_cd.encode("latin-1")[:2].ljust(2)
        buf[12:16] = encode_zoned(self.dis_tran_cat_cd, 4, 0, False)
        buf[16:22] = encode_zoned(self.dis_int_rate, 4, 2, True)
        return bytes(buf)
