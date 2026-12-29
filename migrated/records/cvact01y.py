"""Record layout generated from CVACT01Y.cpy by scripts/gen_records.py. Do not edit."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from legacylift.copybook import decode_zoned, encode_zoned

RECORD_LENGTH = 300


@dataclass
class Cvact01y:
    acct_id: Decimal = Decimal(0)
    acct_active_status: str = " "
    acct_curr_bal: Decimal = Decimal(0)
    acct_credit_limit: Decimal = Decimal(0)
    acct_cash_credit_limit: Decimal = Decimal(0)
    acct_open_date: str = "          "
    acct_expiraion_date: str = "          "
    acct_reissue_date: str = "          "
    acct_curr_cyc_credit: Decimal = Decimal(0)
    acct_curr_cyc_debit: Decimal = Decimal(0)
    acct_addr_zip: str = "          "
    acct_group_id: str = "          "
    _raw: bytes = field(default=b" " * RECORD_LENGTH, repr=False)

    @classmethod
    def from_bytes(cls, raw: bytes) -> Cvact01y:
        return cls(
            acct_id=decode_zoned(raw[0:11], 0, False),
            acct_active_status=raw[11:12].decode("latin-1"),
            acct_curr_bal=decode_zoned(raw[12:24], 2, True),
            acct_credit_limit=decode_zoned(raw[24:36], 2, True),
            acct_cash_credit_limit=decode_zoned(raw[36:48], 2, True),
            acct_open_date=raw[48:58].decode("latin-1"),
            acct_expiraion_date=raw[58:68].decode("latin-1"),
            acct_reissue_date=raw[68:78].decode("latin-1"),
            acct_curr_cyc_credit=decode_zoned(raw[78:90], 2, True),
            acct_curr_cyc_debit=decode_zoned(raw[90:102], 2, True),
            acct_addr_zip=raw[102:112].decode("latin-1"),
            acct_group_id=raw[112:122].decode("latin-1"),
            _raw=bytes(raw),
        )

    def to_bytes(self) -> bytes:
        buf = bytearray(self._raw)  # FILLER bytes keep what was read
        buf[0:11] = encode_zoned(self.acct_id, 11, 0, False)
        buf[11:12] = self.acct_active_status.encode("latin-1")[:1].ljust(1)
        buf[12:24] = encode_zoned(self.acct_curr_bal, 10, 2, True)
        buf[24:36] = encode_zoned(self.acct_credit_limit, 10, 2, True)
        buf[36:48] = encode_zoned(self.acct_cash_credit_limit, 10, 2, True)
        buf[48:58] = self.acct_open_date.encode("latin-1")[:10].ljust(10)
        buf[58:68] = self.acct_expiraion_date.encode("latin-1")[:10].ljust(10)
        buf[68:78] = self.acct_reissue_date.encode("latin-1")[:10].ljust(10)
        buf[78:90] = encode_zoned(self.acct_curr_cyc_credit, 10, 2, True)
        buf[90:102] = encode_zoned(self.acct_curr_cyc_debit, 10, 2, True)
        buf[102:112] = self.acct_addr_zip.encode("latin-1")[:10].ljust(10)
        buf[112:122] = self.acct_group_id.encode("latin-1")[:10].ljust(10)
        return bytes(buf)
