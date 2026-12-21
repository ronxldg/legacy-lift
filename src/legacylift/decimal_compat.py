"""COBOL-compatible decimal arithmetic.

COBOL truncates on store by default and rounds half away from zero only with ROUNDED.
Every migrated program must use these helpers, never float.

Importing this module sets the current thread's Decimal context to 38 digits with ROUND_DOWN,
so intermediate results are truncated like GnuCOBOL's (e.g. 2 / 3 * 3 stored in S9(3)V99 is
1.99 in COBOL; with Python's default ROUND_HALF_EVEN it would be 2.00).

``pic(...)`` models COMPUTE / arithmetic-statement stores. One known difference from MOVE: a
value that truncates to zero (e.g. -0.001 into V99) is stored as +0 by COMPUTE but as -0 by
MOVE in GnuCOBOL; pic() follows COMPUTE.
"""

from __future__ import annotations

from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal, getcontext

_ctx = getcontext()
_ctx.prec = 38
_ctx.rounding = ROUND_DOWN


def pic(int_digits: int, dec_digits: int, signed: bool = True):
    """Return a function that stores a value into a field of PIC S9(int)V9(dec)."""
    quantum = Decimal(1).scaleb(-dec_digits)
    limit = Decimal(10) ** int_digits

    def store(value: Decimal | int | str, rounded: bool = False) -> Decimal:
        if isinstance(value, float):
            raise TypeError("float is not allowed for COBOL numerics; pass Decimal, int or str")
        v = Decimal(value)
        negative = v < 0
        mode = ROUND_HALF_UP if rounded else ROUND_DOWN
        # High-order truncation first (COBOL drops digits that don't fit, without ON SIZE ERROR),
        # keeping one extra digit's worth so ROUNDED can still carry out of the integer part.
        mag = abs(v) % (limit * 10) if rounded else abs(v) % limit
        mag = mag.quantize(quantum, rounding=mode) % limit
        if not signed:
            return mag
        if mag == 0:
            # GnuCOBOL COMPUTE: zero from losing low-order digits is +0 (-0.001 -> +0.00);
            # zero from losing high-order digits keeps the sign (-1000 -> -0.00 in S9(3)V99).
            lost_high = abs(v).quantize(quantum, rounding=mode) != 0
            return mag.copy_negate() if (negative and lost_high) else mag
        return mag.copy_negate() if negative else mag

    return store


# Example: WS-MONTHLY-INT PIC S9(09)V99
# monthly_int = pic(9, 2)(balance * rate / 1200, rounded=False)

# TODO: unpack_comp3(b: bytes, dec_digits) -> Decimal, and zoned-decimal parsing for display fields
