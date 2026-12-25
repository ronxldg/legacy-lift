# CBTRN02C migration notes

## What it does
Daily transaction posting. Each DALYTRAN record is validated: the card must be in XREFFILE (reason 100),
its account in ACCTFILE (101), the cycle balance plus the amount must not exceed the credit limit (102),
and the account must not have expired by the transaction date (103). Valid records update the
TCATBALF category balance (creating it if missing), add the amount to the account balances, and are
written to TRANFILE with the run timestamp. Invalid ones are written to DALYREJS with a 4-digit
reason and description appended. Return code is 4 if any record was rejected, 16 on I/O abend.

**Quirks preserved:** 103 overwrites 102 when both apply; TRAN-RECORD's FILLER is NUL bytes (never
initialised); the TCATBAL FILLER carries over from the last successful read; the account REWRITE
INVALID KEY branch (reason 109) is unreachable in effect and ignored.

## Paragraph -> Python
| COBOL | Python |
|---|---|
| main line, 0000-0500 opens, 9000-9500 closes | `_run` (closes implicit) |
| 1000-DALYTRAN-GET-NEXT | loop over `read_records` in `_run` |
| 1500-VALIDATE-TRAN, 1500-A, 1500-B | `_validate` |
| 2000-POST-TRANSACTION, 2900-WRITE-TRANSACTION-FILE | `_transaction_record` + write in `_run` |
| 2500-WRITE-REJECT-REC | `_write_reject` |
| 2700 / 2700-A / 2700-B | `_update_tcatbal` |
| 2800-UPDATE-ACCOUNT-REC | `_update_account` |
| Z-GET-DB2-FORMAT-TIMESTAMP | `_db2_timestamp` |
| 9910-DISPLAY-IO-STATUS, 9999-ABEND-PROGRAM | `_display_io_status`, `_fail` / `_Abend` |

## Numeric fields
| Field | PIC | Python |
|---|---|---|
| DALYTRAN-CAT-CD, TRAN-CAT-CD, TRANCAT-CD | 9(04) | Decimal |
| DALYTRAN-AMT, TRAN-AMT | S9(09)V99 | Decimal |
| DALYTRAN-MERCHANT-ID, TRAN-MERCHANT-ID | 9(09) | Decimal |
| TRANCAT-ACCT-ID, ACCT-ID, XREF-ACCT-ID | 9(11) | Decimal |
| XREF-CUST-ID | 9(09) | Decimal |
| TRAN-CAT-BAL, WS-TEMP-BAL | S9(09)V99 | Decimal; `pic(9, 2)` on store |
| ACCT-CURR-BAL, -CREDIT-LIMIT, -CASH-CREDIT-LIMIT, -CURR-CYC-CREDIT, -CURR-CYC-DEBIT | S9(10)V99 | Decimal; `pic(10, 2)` on store |
| WS-TRANSACTION-COUNT, WS-REJECT-COUNT | 9(09) | int (formatted `:09d`) |
| WS-VALIDATION-FAIL-REASON | 9(04) | int (formatted `:04d`) |

## Fixes
1. TRANFILE FILLER mismatch: the COBOL leaves TRAN-RECORD's FILLER as NULs, not spaces. Now `bytes(20)`.
2. TCATBALF FILLER on a record created before any category read (case_007): the work area's FILLER starts as NULs, not spaces. Work area is now built with `_raw=bytes(50)`.
