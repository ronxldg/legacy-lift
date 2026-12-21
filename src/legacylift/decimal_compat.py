"""COBOL-compatible decimal arithmetic.

COBOL truncates on store by default and rounds half-up only with ROUNDED.
Every migrated program must use these helpers, never float.
"""

from __future__ import annotations

from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal, getcontext

getcontext().prec = 38


def pic(int_digits: int, dec_digits: int, signed: bool = True):
    """Return a function that stores a value into a field of PIC S9(int)V9(dec)."""
    quantum = Decimal(1).scaleb(-dec_digits)
    limit = Decimal(10) ** int_digits

    def store(value: Decimal | int | str, rounded: bool = False) -> Decimal:
        v = Decimal(value).quantize(quantum, rounding=ROUND_HALF_UP if rounded else ROUND_DOWN)
        # High-order truncation (COBOL drops digits that don't fit, without ON SIZE ERROR)
        sign = -1 if v < 0 else 1
        v = abs(v) % limit * sign
        if not signed:
            v = abs(v)
        return v

    return store


# Example: WS-MONTHLY-INT PIC S9(09)V99
# monthly_int = pic(9, 2)(balance * rate / 1200, rounded=False)

# TODO: unpack_comp3(b: bytes, dec_digits) -> Decimal, and zoned-decimal parsing for display fields
