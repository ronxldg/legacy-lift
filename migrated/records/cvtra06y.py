"""Record layout generated from CVTRA06Y.cpy by scripts/gen_records.py. Do not edit."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from legacylift.copybook import decode_zoned, encode_zoned

RECORD_LENGTH = 350


@dataclass
class Cvtra06y:
    dalytran_id: str = '                '
    dalytran_type_cd: str = '  '
    dalytran_cat_cd: Decimal = Decimal(0)
    dalytran_source: str = '          '
    dalytran_desc: str = '                                                                                                    '
    dalytran_amt: Decimal = Decimal(0)
    dalytran_merchant_id: Decimal = Decimal(0)
    dalytran_merchant_name: str = '                                                  '
    dalytran_merchant_city: str = '                                                  '
    dalytran_merchant_zip: str = '          '
    dalytran_card_num: str = '                '
    dalytran_orig_ts: str = '                          '
    dalytran_proc_ts: str = '                          '
    _raw: bytes = field(default=b" " * RECORD_LENGTH, repr=False)

    @classmethod
    def from_bytes(cls, raw: bytes) -> Cvtra06y:
        return cls(
            dalytran_id=raw[0:16].decode("latin-1"),
            dalytran_type_cd=raw[16:18].decode("latin-1"),
            dalytran_cat_cd=decode_zoned(raw[18:22], 0, False),
            dalytran_source=raw[22:32].decode("latin-1"),
            dalytran_desc=raw[32:132].decode("latin-1"),
            dalytran_amt=decode_zoned(raw[132:143], 2, True),
            dalytran_merchant_id=decode_zoned(raw[143:152], 0, False),
            dalytran_merchant_name=raw[152:202].decode("latin-1"),
            dalytran_merchant_city=raw[202:252].decode("latin-1"),
            dalytran_merchant_zip=raw[252:262].decode("latin-1"),
            dalytran_card_num=raw[262:278].decode("latin-1"),
            dalytran_orig_ts=raw[278:304].decode("latin-1"),
            dalytran_proc_ts=raw[304:330].decode("latin-1"),
            _raw=bytes(raw),
        )

    def to_bytes(self) -> bytes:
        buf = bytearray(self._raw)  # FILLER bytes keep what was read
        buf[0:16] = self.dalytran_id.encode("latin-1")[:16].ljust(16)
        buf[16:18] = self.dalytran_type_cd.encode("latin-1")[:2].ljust(2)
        buf[18:22] = encode_zoned(self.dalytran_cat_cd, 4, 0, False)
        buf[22:32] = self.dalytran_source.encode("latin-1")[:10].ljust(10)
        buf[32:132] = self.dalytran_desc.encode("latin-1")[:100].ljust(100)
        buf[132:143] = encode_zoned(self.dalytran_amt, 9, 2, True)
        buf[143:152] = encode_zoned(self.dalytran_merchant_id, 9, 0, False)
        buf[152:202] = self.dalytran_merchant_name.encode("latin-1")[:50].ljust(50)
        buf[202:252] = self.dalytran_merchant_city.encode("latin-1")[:50].ljust(50)
        buf[252:262] = self.dalytran_merchant_zip.encode("latin-1")[:10].ljust(10)
        buf[262:278] = self.dalytran_card_num.encode("latin-1")[:16].ljust(16)
        buf[278:304] = self.dalytran_orig_ts.encode("latin-1")[:26].ljust(26)
        buf[304:330] = self.dalytran_proc_ts.encode("latin-1")[:26].ljust(26)
        return bytes(buf)
