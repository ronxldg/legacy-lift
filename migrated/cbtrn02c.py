"""CBTRN02C: daily transaction posting (batch). Migrated from app/cbl/CBTRN02C.cbl.

Each DALYTRAN record is validated (card in XREFFILE, account in ACCTFILE, credit limit, expiry).
Valid ones update the TCATBALF category balance and the account balances and are written to
TRANFILE; invalid ones go to DALYREJS with a 4-digit reason and description. Return code 4 if
anything was rejected.

Faithful quirks: when a transaction is over limit *and* expired, reason 103 overwrites 102; the
FILLER of the category-balance record keeps whatever the last READ left in it.
"""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

from legacylift.decimal_compat import pic
from legacylift.files import IndexedFile, SequentialWriter, read_records
from migrated.records import cvact01y, cvact03y, cvtra01y, cvtra05y, cvtra06y

ABEND_RC = 16  # what the CEE3ABD stub returns

store_temp_bal = pic(9, 2)  # WS-TEMP-BAL / TRAN-CAT-BAL  PIC S9(09)V99
store_acct_amt = pic(10, 2)  # ACCT-CURR-BAL etc.         PIC S9(10)V99
TRAILER_LENGTH = 80


class _Abend(Exception):
    """9999-ABEND-PROGRAM."""


def _display(text: str) -> None:
    sys.stdout.buffer.write(text.encode("latin-1") + b"\n")


def _display_io_status(status: str) -> None:
    """9910-DISPLAY-IO-STATUS."""
    s1, s2 = status[0], status[1]
    if not status.isdigit() or s1 == "9":
        digit = s1 if s1.isdigit() else "0"
        _display(f"FILE STATUS IS: NNNN{digit}{ord(s2):03d}")
    else:
        _display(f"FILE STATUS IS: NNNN00{status}")


def _fail(message: str, status: str) -> _Abend:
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


def _check_open(f: IndexedFile, message: str) -> None:
    if f.status != "00":
        raise _fail(message, f.status)


def _validate(
    tran: cvtra06y.Cvtra06y, xref: IndexedFile, accounts: IndexedFile
) -> tuple[int, str, cvact01y.Cvact01y | None, int]:
    """1500-VALIDATE-TRAN. Returns (reason, description, account record, xref account id)."""
    _status, xref_raw = xref.read(tran.dalytran_card_num.encode("latin-1"))
    if xref_raw is None:
        return 100, "INVALID CARD NUMBER FOUND", None, 0
    acct_id = int(cvact03y.Cvact03y.from_bytes(xref_raw).xref_acct_id)

    _status, acct_raw = accounts.read(f"{acct_id:011d}".encode("latin-1"))
    if acct_raw is None:
        return 101, "ACCOUNT RECORD NOT FOUND", None, acct_id
    acct = cvact01y.Cvact01y.from_bytes(acct_raw)

    reason, desc = 0, ""
    temp_bal = store_temp_bal(acct.acct_curr_cyc_credit - acct.acct_curr_cyc_debit + tran.dalytran_amt)
    if not acct.acct_credit_limit >= temp_bal:
        reason, desc = 102, "OVERLIMIT TRANSACTION"
    if not acct.acct_expiraion_date >= tran.dalytran_orig_ts[:10]:
        reason, desc = 103, "TRANSACTION RECEIVED AFTER ACCT EXPIRATION"
    return reason, desc, acct, acct_id


def _write_reject(rejects: SequentialWriter, raw: bytes, reason: int, desc: str) -> None:
    """2500-WRITE-REJECT-REC."""
    trailer = f"{reason:04d}{desc:<76}".encode("latin-1")
    assert len(trailer) == TRAILER_LENGTH
    if rejects.write(raw + trailer) != "00":
        raise _fail("ERROR WRITING TO REJECTS FILE", "30")


def _update_tcatbal(
    tcatbal: IndexedFile, rec: cvtra01y.Cvtra01y, acct_id: int, tran: cvtra06y.Cvtra06y
) -> cvtra01y.Cvtra01y:
    """2700-UPDATE-TCATBAL with -A (create) and -B (update).

    Returns the work-area record: a failed READ leaves it untouched, so its FILLER carries over.
    """
    key = f"{acct_id:011d}{tran.dalytran_type_cd}{int(tran.dalytran_cat_cd):04d}"
    status, raw = tcatbal.read(key.encode("latin-1"))
    if raw is None:
        _display(f"TCATBAL record not found for key : {key}.. Creating.")
        rec.trancat_acct_id = Decimal(acct_id)  # INITIALIZE, then the key fields are moved in
        rec.trancat_type_cd = tran.dalytran_type_cd
        rec.trancat_cd = tran.dalytran_cat_cd
        rec.tran_cat_bal = store_temp_bal(tran.dalytran_amt)
        status = tcatbal.write(rec.to_bytes())
        if status != "00":
            raise _fail("ERROR WRITING TRANSACTION BALANCE FILE", status)
    else:
        rec = cvtra01y.Cvtra01y.from_bytes(raw)
        rec.tran_cat_bal = store_temp_bal(rec.tran_cat_bal + tran.dalytran_amt)
        status = tcatbal.rewrite(rec.to_bytes())
        if status != "00":
            raise _fail("ERROR REWRITING TRANSACTION BALANCE FILE", status)
    return rec


def _update_account(accounts: IndexedFile, acct: cvact01y.Cvact01y, amount: Decimal) -> None:
    """2800-UPDATE-ACCOUNT-REC. (The INVALID KEY branch only sets a reason code nobody reads.)"""
    acct.acct_curr_bal = store_acct_amt(acct.acct_curr_bal + amount)
    if amount >= 0:
        acct.acct_curr_cyc_credit = store_acct_amt(acct.acct_curr_cyc_credit + amount)
    else:
        acct.acct_curr_cyc_debit = store_acct_amt(acct.acct_curr_cyc_debit + amount)
    accounts.rewrite(acct.to_bytes())


def _transaction_record(raw: bytes, timestamp: str) -> bytes:
    """2000-POST-TRANSACTION field moves. TRAN-RECORD's FILLER is never initialised: NULs."""
    tx = cvtra05y.Cvtra05y.from_bytes(raw[:330] + bytes(20))
    tx.tran_proc_ts = timestamp
    return tx.to_bytes()


def _run(dd_paths: dict[str, Path], params: dict) -> int:
    timestamp = _db2_timestamp(params["run_datetime"])
    _display("START OF EXECUTION OF PROGRAM CBTRN02C")

    daly_path = dd_paths["DALYTRAN"]
    if not daly_path.exists():
        raise _fail("ERROR OPENING DALYTRAN", "35")
    daly = read_records(daly_path, cvtra06y.RECORD_LENGTH)
    transact = IndexedFile(dd_paths["TRANFILE"], cvtra05y.RECORD_LENGTH, (0, 16), create=True)
    _check_open(transact, "ERROR OPENING TRANSACTION FILE")
    xref = IndexedFile(dd_paths["XREFFILE"], cvact03y.RECORD_LENGTH, (0, 16))
    _check_open(xref, "ERROR OPENING CROSS REF FILE")
    rejects = SequentialWriter(dd_paths["DALYREJS"], cvtra06y.RECORD_LENGTH + TRAILER_LENGTH)
    try:
        accounts = IndexedFile(dd_paths["ACCTFILE"], cvact01y.RECORD_LENGTH, (0, 11))
        _check_open(accounts, "ERROR OPENING ACCOUNT MASTER FILE")
        tcatbal = IndexedFile(dd_paths["TCATBALF"], cvtra01y.RECORD_LENGTH, (0, 17))
        _check_open(tcatbal, "ERROR OPENING TRANSACTION BALANCE FILE")

        tcat_rec = cvtra01y.Cvtra01y(_raw=bytes(cvtra01y.RECORD_LENGTH))  # FILLER starts as NULs
        processed = rejected = 0
        for raw in daly:
            processed += 1
            tran = cvtra06y.Cvtra06y.from_bytes(raw)
            reason, desc, acct, acct_id = _validate(tran, xref, accounts)
            if reason:
                rejected += 1
                _write_reject(rejects, raw, reason, desc)
                continue
            assert acct is not None
            tcat_rec = _update_tcatbal(tcatbal, tcat_rec, acct_id, tran)
            _update_account(accounts, acct, tran.dalytran_amt)
            if transact.write(_transaction_record(raw, timestamp)) != "00":
                raise _fail("ERROR WRITING TO TRANSACTION FILE", "22")
    finally:
        rejects.close()

    _display(f"TRANSACTIONS PROCESSED :{processed:09d}")
    _display(f"TRANSACTIONS REJECTED  :{rejected:09d}")
    _display("END OF EXECUTION OF PROGRAM CBTRN02C")
    return 4 if rejected else 0


def main(dd_paths: dict[str, Path], params: dict) -> int:
    try:
        rc = _run(dd_paths, params)
    except _Abend:
        rc = ABEND_RC
    sys.stdout.flush()
    return rc
