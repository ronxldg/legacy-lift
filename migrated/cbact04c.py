"""CBACT04C: monthly interest calculator (batch). Migrated from app/cbl/CBACT04C.cbl.

For each transaction-category balance (TCATBALF, key order) it looks up the account's
disclosure-group interest rate, writes one interest transaction (TRANSACT) per non-zero rate and
rolls the account's total interest into ACCTFILE when the account changes.

Faithful quirk: the account that is current when TCATBALF hits end of file is never rewritten
(the COBOL loop ends before 1050-UPDATE-ACCOUNT is reached for it).
"""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

from legacylift.decimal_compat import pic
from legacylift.files import IndexedFile, SequentialWriter
from migrated.records import cvact01y, cvact03y, cvtra01y, cvtra02y, cvtra05y

PROGRAM = "CBACT04C"
ABEND_RC = 16  # what the CEE3ABD stub returns

store_monthly_int = pic(9, 2)  # WS-MONTHLY-INT / WS-TOTAL-INT  PIC S9(09)V99
store_acct_bal = pic(10, 2)  # ACCT-CURR-BAL                   PIC S9(10)V99


class _Abend(Exception):
    """9999-ABEND-PROGRAM."""


def _display(text: str) -> None:
    sys.stdout.buffer.write(text.encode("latin-1") + b"\n")


def _display_io_status(status: str) -> None:
    """9910-DISPLAY-IO-STATUS. The non-numeric / '9x' branch is not covered by any golden case."""
    s1, s2 = status[0], status[1]
    if not status.isdigit() or s1 == "9":
        digit = s1 if s1.isdigit() else "0"
        _display(f"FILE STATUS IS: NNNN{digit}{ord(s2):03d}")
    else:
        _display(f"FILE STATUS IS: NNNN00{status}")


def _fail(message: str, status: str) -> _Abend:
    """Report an I/O error the way every paragraph does, then abend."""
    _display(message)
    _display_io_status(status)
    _display("ABENDING PROGRAM")
    return _Abend()


def _db2_timestamp(run_datetime: str) -> str:
    """Z-GET-DB2-FORMAT-TIMESTAMP: YYYY-MM-DD-HH.MM.SS.hh0000 from FUNCTION CURRENT-DATE."""
    date, time = run_datetime.split(" ")
    yyyy, mm, dd = date.split("/")
    hh, mi, ss = time.split(":")
    return f"{yyyy}-{mm}-{dd}-{hh}.{mi}.{ss}.000000"


def _open_input(f: IndexedFile, message: str, append_status: bool = False) -> None:
    if f.status != "00":
        raise _fail(message + (f.status if append_status else ""), f.status)


def _lookup_rate(discgrp: IndexedFile, group_id: str, type_cd: str, cat_cd: str) -> cvtra02y.Cvtra02y:
    """1200-GET-INTEREST-RATE: exact group first, then the DEFAULT group."""
    key = f"{group_id:<10}{type_cd}{cat_cd}".encode("latin-1")
    status, raw = discgrp.read(key)
    if status == "23":
        _display("DISCLOSURE GROUP RECORD MISSING")
        _display("TRY WITH DEFAULT GROUP CODE")
        status, raw = discgrp.read(f"{'DEFAULT':<10}{type_cd}{cat_cd}".encode("latin-1"))
        if status != "00":
            raise _fail("ERROR READING DEFAULT DISCLOSURE GROUP", status)
    elif status != "00":
        raise _fail("ERROR READING DISCLOSURE GROUP FILE", status)
    assert raw is not None
    return cvtra02y.Cvtra02y.from_bytes(raw)


def _write_interest_tx(
    out: SequentialWriter, parm_date: str, seq: int, acct_id: str, card_num: str, amount: Decimal, ts: str
) -> None:
    """1300-B-WRITE-TX."""
    tx = cvtra05y.Cvtra05y(
        tran_id=f"{parm_date}{seq:06d}",
        tran_type_cd="01",
        tran_cat_cd=Decimal(5),
        tran_source="System",
        # STRING fills only the leading bytes; the rest of TRAN-DESC is never initialised (NULs).
        tran_desc=f"Int. for a/c {acct_id}".ljust(100, "\x00"),
        tran_amt=amount,
        tran_card_num=card_num,
        tran_orig_ts=ts,
        tran_proc_ts=ts,
        _raw=bytes(cvtra05y.RECORD_LENGTH),  # FILLER X(20) likewise stays NUL
    )
    if out.write(tx.to_bytes()) != "00":
        raise _fail("ERROR WRITING TRANSACTION RECORD", "30")


def _update_account(acctfile: IndexedFile, acct: cvact01y.Cvact01y, total_int: Decimal) -> None:
    """1050-UPDATE-ACCOUNT."""
    acct.acct_curr_bal = store_acct_bal(acct.acct_curr_bal + total_int)
    acct.acct_curr_cyc_credit = Decimal(0)
    acct.acct_curr_cyc_debit = Decimal(0)
    status = acctfile.rewrite(acct.to_bytes())
    if status != "00":
        raise _fail("ERROR RE-WRITING ACCOUNT FILE", status)


def _run(dd_paths: dict[str, Path], params: dict) -> None:
    parm_date = f"{params.get('parm', ''):<10}"[:10]
    timestamp = _db2_timestamp(params["run_datetime"])

    _display("START OF EXECUTION OF PROGRAM CBACT04C")
    tcatbal = IndexedFile(dd_paths["TCATBALF"], cvtra01y.RECORD_LENGTH, (0, 17))
    _open_input(tcatbal, "ERROR OPENING TRANSACTION CATEGORY BALANCE")
    xref = IndexedFile(dd_paths["XREFFILE"], cvact03y.RECORD_LENGTH, (0, 16), alternate_key=(25, 36))
    _open_input(xref, "ERROR OPENING CROSS REF FILE", append_status=True)
    discgrp = IndexedFile(dd_paths["DISCGRP"], cvtra02y.RECORD_LENGTH, (0, 16))
    _open_input(discgrp, "ERROR OPENING DALY REJECTS FILE")
    acctfile = IndexedFile(dd_paths["ACCTFILE"], cvact01y.RECORD_LENGTH, (0, 11))
    _open_input(acctfile, "ERROR OPENING ACCOUNT MASTER FILE")
    out = SequentialWriter(dd_paths["TRANSACT"], cvtra05y.RECORD_LENGTH)

    try:
        last_acct = " " * 11  # WS-LAST-ACCT-NUM
        first_time = True
        total_int = Decimal(0)
        seq = 0
        acct: cvact01y.Cvact01y | None = None
        card_num = ""

        while True:
            status, raw = tcatbal.read_next()
            if raw is None:
                if status != "10":
                    raise _fail("ERROR READING TRANSACTION CATEGORY FILE", status)
                break  # end of file: the current account is deliberately not rewritten
            _display(raw.decode("latin-1"))
            bal = cvtra01y.Cvtra01y.from_bytes(raw)
            acct_key = raw[0:11].decode("latin-1")

            if acct_key != last_acct:
                if not first_time:
                    assert acct is not None
                    _update_account(acctfile, acct, total_int)
                first_time = False
                total_int = Decimal(0)
                last_acct = acct_key

                status, acct_raw = acctfile.read(acct_key.encode("latin-1"))
                if acct_raw is None:
                    _display(f"ACCOUNT NOT FOUND: {acct_key}")
                    raise _fail("ERROR READING ACCOUNT FILE", status)
                acct = cvact01y.Cvact01y.from_bytes(acct_raw)

                status, xref_raw = xref.read_alternate(acct_key.encode("latin-1"))
                if xref_raw is None:
                    _display(f"ACCOUNT NOT FOUND: {acct_key}")
                    raise _fail("ERROR READING XREF FILE", status)
                card_num = cvact03y.Cvact03y.from_bytes(xref_raw).xref_card_num

            assert acct is not None
            rate = _lookup_rate(
                discgrp, acct.acct_group_id, bal.trancat_type_cd, f"{int(bal.trancat_cd):04d}"
            ).dis_int_rate
            if rate != 0:
                # 1300-COMPUTE-INTEREST (1400-COMPUTE-FEES is an unimplemented stub)
                monthly = store_monthly_int(bal.tran_cat_bal * rate / 1200)
                total_int = store_monthly_int(total_int + monthly)
                seq += 1
                _write_interest_tx(
                    out, parm_date, seq, f"{int(acct.acct_id):011d}", card_num, monthly, timestamp
                )
    finally:
        out.close()
    _display("END OF EXECUTION OF PROGRAM CBACT04C")


def main(dd_paths: dict[str, Path], params: dict) -> int:
    try:
        _run(dd_paths, params)
    except _Abend:
        sys.stdout.flush()
        return ABEND_RC
    sys.stdout.flush()
    return 0
