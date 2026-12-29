"""Record layout generated from CVTRA01Y.cpy by scripts/gen_records.py. Do not edit."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from legacylift.copybook import decode_zoned, encode_zoned

RECORD_LENGTH = 50


@dataclass
class Cvtra01y:
    trancat_acct_id: Decimal = Decimal(0)
    trancat_type_cd: str = "  "
    trancat_cd: Decimal = Decimal(0)
    tran_cat_bal: Decimal = Decimal(0)
    _raw: bytes = field(default=b" " * RECORD_LENGTH, repr=False)

    @classmethod
    def from_bytes(cls, raw: bytes) -> Cvtra01y:
        return cls(
            trancat_acct_id=decode_zoned(raw[0:11], 0, False),
            trancat_type_cd=raw[11:13].decode("latin-1"),
            trancat_cd=decode_zoned(raw[13:17], 0, False),
            tran_cat_bal=decode_zoned(raw[17:28], 2, True),
            _raw=bytes(raw),
        )

    def to_bytes(self) -> bytes:
        buf = bytearray(self._raw)  # FILLER bytes keep what was read
        buf[0:11] = encode_zoned(self.trancat_acct_id, 11, 0, False)
        buf[11:13] = self.trancat_type_cd.encode("latin-1")[:2].ljust(2)
        buf[13:17] = encode_zoned(self.trancat_cd, 4, 0, False)
        buf[17:28] = encode_zoned(self.tran_cat_bal, 9, 2, True)
        return bytes(buf)
