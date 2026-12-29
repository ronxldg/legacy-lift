"""legacylift.copybook: zoned and packed numbers survive a decode/encode round trip."""

from decimal import Decimal

import pytest

from legacylift.copybook import decode_comp3, decode_zoned, encode_zoned


@pytest.mark.parametrize(("raw", "value"), [
    (b"1234{", "123.40"), (b"1234A", "123.41"), (b"1234}", "-123.40"), (b"1234J", "-123.41"),
    (b"0000{", "0.00"), (b"0000}", "-0.00"),
])
def test_zoned_round_trip(raw: bytes, value: str) -> None:
    v = decode_zoned(raw, 2, signed=True)
    assert str(v) == value  # str, because Decimal("-0.00") == Decimal("0.00")
    assert encode_zoned(v, 3, 2, signed=True) == raw


def test_comp3_keeps_sign() -> None:
    assert [str(decode_comp3(b, 2)) for b in (b"\x12\x3c", b"\x12\x3d", b"\x00\x0d")] == [
        str(Decimal(x)) for x in ("1.23", "-1.23", "-0.00")]
